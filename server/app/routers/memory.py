"""A document's memory: whether it has its AGENTS.md, the job that maps it, and the file."""

from fastapi import APIRouter, HTTPException
from fastapi.concurrency import run_in_threadpool

from .. import agents_md, bootstrap, companion, library
from ..secrets import KeychainUnavailable
from . import providers

router = APIRouter(prefix="/api/books")


def _memory(book: dict) -> dict:
    return {"agents_md": book["memory"], "path": book["agents_md_path"], "job": bootstrap.status(book["id"])}


@router.get("/{book_id}/memory")
def memory(book_id: str) -> dict:
    book = library.get_book(book_id)
    if book is None:
        raise HTTPException(404, f"Unknown book: {book_id}")
    return _memory(book)


@router.post("/{book_id}/memory", status_code=202)
async def map_document(book_id: str) -> dict:
    """Map the document in the background: write its AGENTS.md, then have the agent fill it."""
    book = library.get_book(book_id)
    if book is None:
        raise HTTPException(404, f"Unknown book: {book_id}")
    if book["missing"]:
        raise HTTPException(410, "The file has moved or been deleted.")
    if (job := bootstrap.status(book_id)) and job["status"] == "running":
        raise HTTPException(409, "The document is being mapped already.")
    try:
        connector = await run_in_threadpool(providers.get_active_connector)
        problem = ""
    except (KeychainUnavailable, providers.ProviderError) as exc:
        connector, problem = None, str(exc)
    return _memory(book) | {"job": bootstrap.start(book, connector, problem)}


@router.post("/{book_id}/memory/cancel", status_code=204)
def cancel_mapping(book_id: str) -> None:
    if not bootstrap.cancel(book_id):
        raise HTTPException(404, "This document is not being mapped.")


@router.get("/{book_id}/companion")
def the_companion(book_id: str, page: int) -> dict | None:
    """The companion's one offer for the page the reader rests on, or nothing."""
    book = library.get_book(book_id)
    if book is None:
        raise HTTPException(404, f"Unknown book: {book_id}")
    return companion.suggest(book, page)


@router.get("/{book_id}/agents.md")
def the_agents_md(book_id: str) -> dict:
    """The memory file's text, as it reads now."""
    book = library.get_book(book_id)
    if book is None:
        raise HTTPException(404, f"Unknown book: {book_id}")
    text = agents_md.read(library.agents_md_path(book["path"]))
    if text is None:
        raise HTTPException(404, "This document has no AGENTS.md yet.")
    return {"path": book["agents_md_path"], "text": text}
