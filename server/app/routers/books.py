"""Library endpoints: the registered PDFs, their covers, reading progress, highlights
and the exported notes file."""

import asyncio
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, HTTPException, Request, Response
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field, field_validator

from .. import library, pdfs, transcribe
from ..secrets import KeychainUnavailable
from . import providers

router = APIRouter(prefix="/api/books")

# one box on the page: x, y, width, height in PDF points from the top-left corner
Quad = tuple[float, float, float, float]


class PathIn(BaseModel):
    path: str


class ProgressIn(BaseModel):
    page: int = Field(ge=1)

class ThoughtIn(BaseModel):
    thought: str = Field(max_length=4000)


class HighlightIn(BaseModel):
    page: int = Field(ge=1)
    quads: list[Quad] = Field(min_length=1)
    figure: bool = False  # the note captures a figure, and the quote is the text inside it
    math: bool = False  # the note captures an equation, as the LaTeX transcribed from it
    latex: str | None = None  # read after `math`: the equation's LaTeX, when one was made
    latex_by: Literal["layer", "agent"] = "layer"  # who made it: the text layer, or the agent correcting it
    quote: str  # read after `figure` and `math`: those may hold no text layer to quote
    thought: str = ""

    @field_validator("latex_by")
    @classmethod
    def latex_by_needs_latex(cls, value: str, info) -> str:
        if info.data.get("latex") is None:
            raise ValueError("only a note with LaTeX says who made it")
        return value

    @field_validator("quads")
    @classmethod
    def quads_are_boxes(cls, value: list[Quad]) -> list[Quad]:
        if any(w <= 0 or h <= 0 for _, _, w, h in value):
            raise ValueError("a box has no size")
        return value

    @field_validator("quote")
    @classmethod
    def quote_has_text(cls, value: str, info) -> str:
        value = pdfs.printable(value).strip()
        if not value and not (info.data.get("figure") or info.data.get("math")):
            raise ValueError("the quote is empty")
        return value

    @field_validator("latex")
    @classmethod
    def latex_is_math_only(cls, value: str | None, info) -> str | None:
        if value is not None and not info.data.get("math"):
            raise ValueError("only an equation's note carries LaTeX")
        return value.strip() or None if value is not None else None


def _require(book_id: str) -> dict:
    book = library.get_book(book_id)
    if book is None:
        raise HTTPException(404, f"Unknown book: {book_id}")
    return book


@router.get("")
def list_books() -> list[dict]:
    return library.list_books()


@router.get("/current")
def current_book() -> dict:
    """The book to resume on open; null when nothing has been read yet."""
    return {"book": library.current_book()}


@router.post("/import", status_code=201)
def import_folder(body: PathIn) -> dict:
    """Register every PDF directly inside a folder."""
    folder = Path(body.path).expanduser()
    if not folder.is_dir():
        raise HTTPException(400, f"Not a folder: {body.path}")
    try:
        added, unreadable = library.import_folder(folder)
    except PermissionError as exc:
        raise HTTPException(403, f"That folder cannot be read: {exc}") from exc
    return {"added": added, "unreadable": unreadable}


@router.post("")
def add_book(body: PathIn, response: Response) -> dict:
    """Register one PDF ("Open…"): 201 when it was added, 200 when it already was."""
    path = Path(body.path).expanduser().resolve()
    if book := library.book_by_path(path):
        return book
    book = library.add_book(path)
    if book is None:
        raise HTTPException(400, f"Not a readable PDF: {body.path}")
    response.status_code = 201
    return book


@router.get("/{book_id}")
def get_book(book_id: str) -> dict:
    return _require(book_id)


@router.get("/{book_id}/file")
def book_file(book_id: str) -> FileResponse:
    book = _require(book_id)
    if book["missing"]:
        raise HTTPException(410, "The file has moved or been deleted.")
    return FileResponse(book["path"], media_type="application/pdf")


@router.get("/{book_id}/cover")
def book_cover(book_id: str, style: str = "page1") -> FileResponse:
    """A book's cover: page 1, or with `style=art` a typographic cover (page 1 whenever
    one cannot be made for this book)."""
    book = _require(book_id)
    cover = library.cover_path(book_id)
    if style == "art" and not book["missing"]:
        art = library.cover_path(book_id, "art")
        if not art.is_file():
            art.parent.mkdir(parents=True, exist_ok=True)
            pdfs.write_art_cover(Path(book["path"]), art, book["title"], book["author"])
        if art.is_file():
            cover = art
    if not cover.is_file():
        raise HTTPException(404, "This book has no cover image.")
    return FileResponse(
        cover, media_type="image/png", headers={"Cache-Control": "max-age=31536000, immutable"}
    )


@router.put("/{book_id}/progress", status_code=204)
def set_progress(book_id: str, body: ProgressIn) -> None:
    if not library.set_progress(book_id, body.page):
        raise HTTPException(404, f"Unknown book: {book_id}")


@router.delete("/{book_id}", status_code=204)
def remove_book(book_id: str) -> None:
    if not library.remove_book(book_id):
        raise HTTPException(404, f"Unknown book: {book_id}")


@router.get("/{book_id}/highlights")
def list_highlights(book_id: str) -> list[dict]:
    return library.list_highlights(_require(book_id))


@router.post("/{book_id}/highlights", status_code=201)
def add_highlight(book_id: str, body: HighlightIn) -> dict:
    """Save a captured passage: a note card beside the PDF and its anchor on the page."""
    book = _require(book_id)
    if body.page > book["page_count"]:
        raise HTTPException(
            422, f"Page {body.page} is beyond the end of this book ({book['page_count']} pages)."
        )
    try:
        return library.add_highlight(
            book, body.page, [list(quad) for quad in body.quads],
            body.quote or (library.EQUATION_QUOTE if body.math else library.FIGURE_QUOTE),
            body.thought.strip(), body.figure, body.math, body.latex, body.latex_by,
        )
    except OSError as exc:
        raise HTTPException(500, f"The note could not be written beside the PDF: {exc}") from exc


@router.get("/{book_id}/highlights/{highlight_id}/crop")
def highlight_crop(book_id: str, highlight_id: str, request: Request) -> Response:
    """The region of its page a note anchors, as the page prints it (PNG, twice the
    page's size): an equation or a figure, which the text layer mangles."""
    book = _require(book_id)
    highlight = library.get_highlight(book, highlight_id)
    if highlight is None:
        raise HTTPException(404, f"Unknown highlight: {highlight_id}")
    try:
        stat = Path(book["path"]).stat()
    except OSError:
        raise HTTPException(410, "The file has moved or been deleted.") from None
    # the crop follows the file: a request carrying the tag it last got is not rendered again
    etag = f'"{highlight_id}-{stat.st_mtime_ns}-{stat.st_size}"'
    if request.headers.get("if-none-match") == etag:
        return Response(status_code=304, headers={"ETag": etag, "Cache-Control": "private, no-cache"})
    png = library.note_crop(highlight)
    if png is None:
        raise HTTPException(404, f"Page {highlight['page']} of this book cannot be read.")
    return Response(
        png,
        media_type="image/png",
        headers={"ETag": etag, "Cache-Control": "private, no-cache"},
    )


@router.get("/{book_id}/answers")
def list_answers(book_id: str) -> list[dict]:
    """The answers the reader kept in this book."""
    return library.list_answers(_require(book_id))


@router.get("/{book_id}/pages/{number}/blocks")
def page_blocks(book_id: str, number: int) -> dict:
    """What a page holds for the reader to hover: its passages, its equations and its
    figures."""
    book = _require(book_id)
    if book["missing"]:
        raise HTTPException(410, "The file has moved or been deleted.")
    blocks = pdfs.cached_page_blocks(Path(book["path"]), number)
    if blocks is None:
        raise HTTPException(404, f"Page {number} of this book cannot be read.")
    return blocks


class BoxesIn(BaseModel):
    quads: list[Quad] = Field(min_length=1)  # boxes of the page as displayed

    @field_validator("quads")
    @classmethod
    def quads_are_boxes(cls, value: list[Quad]) -> list[Quad]:
        if any(w <= 0 or h <= 0 for _, _, w, h in value):
            raise ValueError("a box has no size")
        return value


@router.post("/{book_id}/pages/{number}/text")
def text_in(book_id: str, number: int, body: BoxesIn) -> dict:
    """The text the reader selected on a page: the words inside the boxes, as the
    page's text layer has them (a quote is this text, not an image of it)."""
    book = _require(book_id)
    if book["missing"]:
        raise HTTPException(410, "The file has moved or been deleted.")
    text = pdfs.text_in(Path(book["path"]), number, [tuple(q) for q in body.quads])
    if text == "" and pdfs.cached_page_blocks(Path(book["path"]), number) is None:
        raise HTTPException(404, f"Page {number} of this book cannot be read.")
    return {"text": text}


@router.post("/{book_id}/pages/{number}/equation")
def equation(book_id: str, number: int, body: BoxesIn) -> dict:
    """The equation the reader clicked on a page: its text as the text layer has it,
    and its LaTeX, transcribed from the layer's layout (null when none could be made)."""
    book = _require(book_id)
    if book["missing"]:
        raise HTTPException(410, "The file has moved or been deleted.")
    found = pdfs.equation_latex(Path(book["path"]), number, tuple(body.quads[0]))
    if found is None:
        raise HTTPException(404, f"Page {number} of this book cannot be read.")
    return found


class CheckIn(BaseModel):
    quads: list[Quad] = Field(min_length=1)  # the equation's box on the page as displayed
    latex: str  # the first reading, from the text layer
    text: str = ""  # the equation's text as the layer has it


@router.post("/{book_id}/pages/{number}/equation/check")
async def check_equation(book_id: str, number: int, body: CheckIn) -> dict:
    """Have the connected agent read an equation from its page and correct the LaTeX
    its text layer was transcribed to. `checked` is false, with the reason in
    `detail`, when no agent is connected, when it fails or when its answer is not
    one expression of LaTeX: the first reading is to be kept then."""
    book = _require(book_id)
    if book["missing"]:
        raise HTTPException(410, "The file has moved or been deleted.")
    try:
        connector = await run_in_threadpool(providers.get_active_connector)
    except (KeychainUnavailable, providers.ProviderError) as exc:
        return {"latex": None, "checked": False, "detail": f"The agent is not available: {exc}"}
    if connector is None:
        return {"latex": None, "checked": False, "detail": "No agent is connected."}
    png = await run_in_threadpool(
        pdfs.crop_region, Path(book["path"]), number, library.note_region(body.quads),
        transcribe.CROP_ZOOM,
    )
    if png is None:
        raise HTTPException(404, f"Page {number} of this book cannot be read.")
    try:
        latex, problem = await asyncio.wait_for(
            transcribe.correct_latex(connector, png, body.latex, body.text), transcribe.TIMEOUT
        )
    except TimeoutError:
        return {"latex": None, "checked": False, "detail": f"The agent did not answer in {transcribe.TIMEOUT} s."}
    return {"latex": latex, "checked": latex is not None, "detail": problem}


@router.put("/{book_id}/highlights/{highlight_id}/thought")
def set_highlight_thought(book_id: str, highlight_id: str, body: ThoughtIn) -> dict:
    note = library.set_note_thought(_require(book_id), highlight_id, body.thought.strip())
    if note is None:
        raise HTTPException(404, f"Unknown highlight: {highlight_id}")
    return note


@router.delete("/{book_id}/highlights/{highlight_id}", status_code=204)
def remove_highlight(book_id: str, highlight_id: str) -> None:
    if not library.remove_highlight(book_id, highlight_id):
        raise HTTPException(404, f"Unknown highlight: {highlight_id}")


@router.post("/{book_id}/notes.md")
def export_notes(book_id: str) -> dict:
    """Write every note of the book into `<title>.notes.md` beside its PDF."""
    book = _require(book_id)
    try:
        exported = library.export_notes(book)
    except OSError as exc:
        raise HTTPException(500, f"The notes file could not be written beside the PDF: {exc}") from exc
    if exported is None:
        raise HTTPException(422, "This book has no notes to export yet.")
    return exported


@router.get("/{book_id}/notes.md")
def download_notes(book_id: str) -> FileResponse:
    """The exported notes file, as a download; it has to have been exported first."""
    book = _require(book_id)
    path = library.notes_path(book)
    if not path.is_file():
        raise HTTPException(404, "This book's notes have not been exported.")
    return FileResponse(path, media_type="text/markdown", filename=path.name)
