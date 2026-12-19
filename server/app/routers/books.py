"""Library endpoints: the registered PDFs, their covers, reading progress, highlights."""

from pathlib import Path

from fastapi import APIRouter, HTTPException, Response
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field, field_validator

from .. import library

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
    quote: str
    thought: str = ""

    @field_validator("quote")
    @classmethod
    def quote_has_text(cls, value: str) -> str:
        value = value.strip()
        if not value:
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
def book_cover(book_id: str) -> FileResponse:
    _require(book_id)
    cover = library.cover_path(book_id)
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
            body.quote, body.thought.strip(),
        )
    except OSError as exc:
        raise HTTPException(500, f"The note could not be written beside the PDF: {exc}") from exc


@router.delete("/{book_id}/highlights/{highlight_id}", status_code=204)
def remove_highlight(book_id: str, highlight_id: str) -> None:
    if not library.remove_highlight(book_id, highlight_id):
        raise HTTPException(404, f"Unknown highlight: {highlight_id}")
