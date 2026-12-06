"""PDF inspection with PyMuPDF: metadata, page count and the page-1 cover image."""

from pathlib import Path

import pymupdf

# Cards show covers at roughly half this height, so they stay sharp on hi-dpi screens.
COVER_HEIGHT = 440


def inspect(path: Path) -> dict | None:
    """Title, author and page count of a readable PDF; None for anything else.

    Title and author are whitespace-normalised and may be empty: the caller decides
    what to show then (the library falls back to the file name).
    """
    try:
        with pymupdf.open(path) as doc:
            if doc.needs_pass or doc.page_count == 0:
                return None
            meta = doc.metadata or {}
            return {
                "title": " ".join((meta.get("title") or "").split()),
                "author": " ".join((meta.get("author") or "").split()),
                "page_count": doc.page_count,
            }
    except (RuntimeError, OSError, ValueError):  # PyMuPDF's own errors are RuntimeErrors
        return None


def write_cover(path: Path, dest: Path, height: int = COVER_HEIGHT) -> bool:
    """Render page 1 of the PDF to `dest` as a PNG `height` pixels tall.

    False when the page cannot be rendered; the library then simply has no cover
    for that book.
    """
    try:
        with pymupdf.open(path) as doc:
            zoom = height / doc[0].rect.height
            doc[0].get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), alpha=False).save(dest)
    except (RuntimeError, OSError, ValueError):
        return False
    return True
