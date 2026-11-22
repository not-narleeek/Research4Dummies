"""Demo book endpoints."""

import os

from fastapi import APIRouter
from fastapi.responses import FileResponse

from ..config_store import DATA_DIR

router = APIRouter(prefix="/api/books")

ASSETS_DIR = os.path.join(os.path.dirname(os.path.dirname(__file__)), "assets")
DEMO_PDF = os.path.join(ASSETS_DIR, "demo.pdf")


def _demo_pdf() -> str:
    custom = DATA_DIR / "demo.pdf"
    if custom.exists():
        return str(custom)
    return DEMO_PDF


def demo_page_count() -> int:
    from pypdf import PdfReader

    return len(PdfReader(_demo_pdf()).pages)


@router.get("/current")
def current_book() -> dict:
    path = _demo_pdf()
    title = "Machines and Intelligent Thought" if path == DEMO_PDF else path
    return {
        "id": "demo",
        "title": title,
        "page_count": demo_page_count(),
        "file_url": "/api/books/current/file",
    }


@router.get("/current/file")
def current_book_file() -> FileResponse:
    return FileResponse(_demo_pdf(), media_type="application/pdf")
