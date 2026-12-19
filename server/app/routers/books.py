"""Library endpoints: the registered PDFs, their covers, reading progress, highlights
and the exported notes file."""

from pathlib import Path

from fastapi import APIRouter, HTTPException, Response
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field, field_validator

from .. import library, pdfs

router = APIRouter(prefix="/api/books")

# one box on the page: x, y, width, height in PDF points from the top-left corner
Quad = tuple[float, float, float, float]


class PathIn(BaseModel):
    path: str


class ProgressIn(BaseModel):
    page: int = Field(ge=1)


class HighlightIn(BaseModel):
    page: int = Field(ge=1)
    quads: list[Quad] = Field(min_length=1)
    figure: bool = False  # the note captures a figure, and the quote is the text inside it
    quote: str  # read after `figure`: a figure may hold no text, a passage is its text
    thought: str = ""

    @field_validator("quads")
    @classmethod
    def quads_are_boxes(cls, value: list[Quad]) -> list[Quad]:
        if any(w <= 0 or h <= 0 for _, _, w, h in value):
            raise ValueError("a box has no size")
        return value

    @field_validator("quote")
    @classmethod
    def quote_has_text(cls, value: str, info) -> str:
        value = value.strip()
        if not value and not info.data.get("figure"):
            raise ValueError("the quote is empty")
        return value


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
            body.quote or library.FIGURE_QUOTE, body.thought.strip(), body.figure,
        )
    except OSError as exc:
        raise HTTPException(500, f"The note could not be written beside the PDF: {exc}") from exc


@router.get("/{book_id}/answers")
def list_answers(book_id: str) -> list[dict]:
    """The answers the reader kept in this book."""
    return library.list_answers(_require(book_id))


@router.get("/{book_id}/pages/{number}/blocks")
def page_blocks(book_id: str, number: int) -> dict:
    """What a page holds for the reader to hover: its text blocks and its figures."""
    book = _require(book_id)
    if book["missing"]:
        raise HTTPException(410, "The file has moved or been deleted.")
    blocks = pdfs.cached_page_blocks(Path(book["path"]), number)
    if blocks is None:
        raise HTTPException(404, f"Page {number} of this book cannot be read.")
    return blocks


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
