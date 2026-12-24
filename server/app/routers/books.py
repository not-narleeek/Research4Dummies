"""Library endpoints: the registered PDFs, their covers, reading progress, highlights,
the exported notes file and the PDF annotated with them."""

import asyncio
from pathlib import Path
from typing import Literal
from urllib.parse import quote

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


class BookPatchIn(BaseModel):
    """What the reader may correct about a paper: only what the body names changes."""

    title: str | None = Field(default=None, min_length=1, max_length=400)
    author: str | None = Field(default=None, max_length=600)
    year: int | None = Field(default=None, ge=1000, le=2100)
    pinned: bool | None = None  # kept at the top of the library

    @field_validator("title")
    @classmethod
    def title_is_a_name(cls, value: str | None) -> str | None:
        if value is not None and not (value := " ".join(value.split())):
            raise ValueError("the paper needs a title")
        return value

    @field_validator("author")
    @classmethod
    def author_is_one_line(cls, value: str | None) -> str | None:
        return " ".join(value.split()) if value is not None else None


class ProjectsIn(BaseModel):
    project_ids: list[str]  # the projects a paper is in, several at once or none


class TagsIn(BaseModel):
    tags: list[str]

    @field_validator("tags")
    @classmethod
    def tags_are_short_words(cls, value: list[str]) -> list[str]:
        cleaned = [" ".join(tag.split()) for tag in value]
        if any(len(tag) > library.MAX_TAG_LENGTH for tag in cleaned):
            raise ValueError(f"a tag is at most {library.MAX_TAG_LENGTH} characters")
        return cleaned


class ClipboardIn(BaseModel):
    text: str = Field(max_length=20000)  # one entry to a line
    download_dir: str | None = None  # where links are downloaded into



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


@router.get("/search")
def search_notes(q: str = "") -> dict:
    """The papers whose saved notes hold every word of `q`, whatever their case."""
    return {"ids": library.search_notes(q)}


@router.post("/clipboard")
def import_clipboard(body: ClipboardIn) -> dict:
    """Register what the clipboard holds, one entry to a line: a PDF's path, a folder
    of them, an arXiv id or link, or a link to a PDF."""
    folder = Path(body.download_dir).expanduser() if body.download_dir else None
    if folder is not None and not folder.is_dir():
        raise HTTPException(400, f"Not a folder: {body.download_dir}")
    return library.import_clipboard(body.text, folder)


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


@router.patch("/{book_id}")
def update_book(book_id: str, body: BookPatchIn) -> dict:
    """Change what the library says of a paper: its title, authors, year, or whether
    it is pinned. Only what the body names changes."""
    changes = body.model_dump(exclude_unset=True)
    if "year" in changes:
        changes["year"] = changes["year"] or 0  # none: looked for, and not known
    book = library.update_book(book_id, **changes)
    if book is None:
        raise HTTPException(404, f"Unknown book: {book_id}")
    return book


@router.put("/{book_id}/projects")
def set_projects(book_id: str, body: ProjectsIn) -> dict:
    """Make these the projects a paper is in: several at once, or none (the Inbox)."""
    try:
        book = library.set_book_projects(book_id, body.project_ids)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    if book is None:
        raise HTTPException(404, f"Unknown book: {book_id}")
    return book


@router.put("/{book_id}/tags")
def set_tags(book_id: str, body: TagsIn) -> dict:
    """Make these the paper's tags."""
    book = library.set_book_tags(book_id, body.tags)
    if book is None:
        raise HTTPException(404, f"Unknown book: {book_id}")
    return book


@router.post("/{book_id}/relink")
def relink_book(book_id: str, body: PathIn) -> dict:
    """Point a paper at its file where it now is. Where the reader got to and the
    notes stay."""
    _require(book_id)
    path = Path(body.path).expanduser().resolve()
    if not path.is_file():
        raise HTTPException(404, f"No file at that path: {body.path}")
    info = pdfs.inspect(path)
    if info is None:
        raise HTTPException(422, f"Not a readable PDF: {body.path}")
    if (other := library.book_by_path(path)) is not None and other["id"] != book_id:
        raise HTTPException(409, f"Already in the library as {other['title']!r}")
    book = library.relink_book(book_id, path, info)
    if book is None:
        raise HTTPException(404, f"Unknown book: {book_id}")
    return book


@router.post("/{book_id}/reveal")
def reveal_book(book_id: str) -> dict:
    """Open the desktop's file manager on the paper's file."""
    return _launch(library.show_in_folder, Path(_require(book_id)["path"]))


@router.post("/{book_id}/notes.md/open")
def open_notes(book_id: str) -> dict:
    """Open the paper's exported notes file in whatever the desktop opens markdown with."""
    path = library.notes_path(_require(book_id))
    if not path.is_file():
        raise HTTPException(404, "The notes have not been exported yet")
    return _launch(library.open_externally, path)


def _launch(what, path: Path) -> dict:
    try:
        what(path)
    except RuntimeError as exc:
        raise HTTPException(400, str(exc)) from exc
    return {"ok": True}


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


def _attachment(name: str) -> str:
    """The header that makes a response a download of `name`, as a file response names it."""
    quoted = quote(name)
    if quoted != name:
        return f"attachment; filename*=utf-8''{quoted}"
    return f'attachment; filename="{name}"'


@router.get("/{book_id}/annotated.pdf")
def download_annotated(book_id: str) -> Response:
    """The book's PDF with every note marked on its page, as a download; the reader's
    own file is left as it is."""
    book = _require(book_id)
    if book["missing"]:
        raise HTTPException(410, "The file has moved or been deleted.")
    try:
        pdf = library.annotated_pdf(book)
    except (RuntimeError, OSError, ValueError) as exc:
        raise HTTPException(500, f"The PDF could not be read to carry its notes: {exc}") from exc
    if pdf is None:
        raise HTTPException(422, "This book has no notes to export yet.")
    return Response(
        pdf,
        media_type="application/pdf",
        headers={"Content-Disposition": _attachment(library.notes_path(book).with_suffix(".pdf").name)},
    )
