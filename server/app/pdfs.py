"""PDF inspection with PyMuPDF: metadata, page count, the page-1 cover image and the
typographic cover the library shows in its "art" cover mode."""

import zlib
from pathlib import Path

import pymupdf

# Cards show covers at roughly half this height, so they stay sharp on hi-dpi screens.
COVER_HEIGHT = 440

# the art cover's grounds, picked by title; ink and rules go with all of them

ART_GROUNDS = ("#1f3a5f", "#5a2a2a", "#2a4a3a", "#4a3a5a", "#6b4a1f", "#23343d", "#5c2f4a")
ART_INK = "#f1ead9"
ART_RULE = "#b9a97f"


def _rgb(color: str) -> tuple[float, float, float]:
    """"#rrggbb" as the three 0..1 components PyMuPDF takes."""
    return tuple(int(color[i : i + 2], 16) / 255 for i in (1, 3, 5))  # type: ignore[return-value]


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


def _fit(page: pymupdf.Page, box: pymupdf.Rect, text: str, color: tuple[float, float, float]) -> None:
    """Write `text` into `box` with the largest font size of 34 pt down that fits."""
    for size in range(34, 11, -2):
        if page.insert_textbox(box, text, fontname="tibo", fontsize=size, color=color) >= 0:
            return


def write_art_cover(path: Path, dest: Path, title: str, author: str, height: int = COVER_HEIGHT) -> bool:
    """Render a typographic cover for the PDF to `dest` as a PNG `height` pixels tall:
    the title and author set over a ground picked from the title.

    False when the PDF cannot be opened, or when its title or author use letters the
    built-in fonts do not have (non-Latin scripts); the library then shows page 1.
    """
    try:
        with pymupdf.open(path) as doc:
            ratio = doc[0].rect.width / doc[0].rect.height
            pages = doc.page_count
        (title + author).encode("latin-1")
    except (RuntimeError, OSError, ValueError, UnicodeEncodeError):
        return False
    width = round(height * ratio)
    margin = width * 0.1
    with pymupdf.open() as cover:
        try:
            page = cover.new_page(width=width, height=height)
            page.draw_rect(
                page.rect, color=None, fill=_rgb(ART_GROUNDS[zlib.crc32(title.encode()) % len(ART_GROUNDS)])
            )
            rule = (margin, width - margin)
            page.draw_line((rule[0], height * 0.1), (rule[1], height * 0.1), color=_rgb(ART_RULE), width=0.8)
            if author:
                page.insert_textbox(
                    pymupdf.Rect(margin, height * 0.115, width - margin, height * 0.17),
                    author.upper(), fontname="helv", fontsize=11, color=_rgb(ART_INK),
                )
            _fit(page, pymupdf.Rect(margin, height * 0.3, width - margin, height * 0.74), title, _rgb(ART_INK))
            page.draw_line((rule[0], height * 0.84), (rule[1], height * 0.84), color=_rgb(ART_RULE), width=0.8)
            page.insert_textbox(
                pymupdf.Rect(margin, height * 0.855, width - margin, height * 0.91),
                f"{pages} pages", fontname="helv", fontsize=11, color=_rgb(ART_INK),
            )
            page.get_pixmap(alpha=False).save(dest)
        except (RuntimeError, OSError, ValueError):
            dest.unlink(missing_ok=True)
            return False
    return True
