"""A book's kept connections: items of the research graph saved as cards."""

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from .. import connections, library
from ..reader_state import reader_state

router = APIRouter(prefix="/api/books")


class ConnectionIn(BaseModel):
    note: str | None = None  # the highlight id of the note it was found for
    category: str
    item: dict


def _require(book_id: str) -> dict:
    book = library.get_book(book_id)
    if book is None:
        raise HTTPException(404, f"Unknown book: {book_id}")
    return book


@router.get("/{book_id}/connections")
def list_connections(book_id: str) -> list[dict]:
    return connections.list_connections(_require(book_id))


@router.post("/{book_id}/connections", status_code=201)
def keep_connection(book_id: str, body: ConnectionIn) -> dict:
    """Keep one shown connection as a card beside the PDF, on the page of the note it
    was found for (else the page the reader is on)."""
    book = _require(book_id)
    note = library.get_highlight(book, body.note) if body.note else None
    if body.note and note is None:
        raise HTTPException(404, f"Unknown note: {body.note}")
    try:
        return connections.add_connection(
            book, note, body.category, body.item, reader_state.get().get("page") or 1
        )
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    except OSError as exc:
        raise HTTPException(500, f"The connection could not be written beside the PDF: {exc}") from exc


@router.delete("/{book_id}/connections/{connection_id}", status_code=204)
def remove_connection(book_id: str, connection_id: str) -> None:
    if not connections.remove_connection(connection_id):
        raise HTTPException(404, f"Unknown connection: {connection_id}")
