"""Library service: which PDFs the reader registered, where each one is on disk, and
how far the reader got in it.

That is app state, so it lives in SQLite (PLAN invariant 1). The PDFs themselves
stay where they are and are only referenced by path; cover images are a derived
cache under DATA_DIR/covers.
"""

import sqlite3
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path

from . import config_store, pdfs

SCHEMA = """
CREATE TABLE IF NOT EXISTS books (
    id           TEXT PRIMARY KEY,
    path         TEXT NOT NULL UNIQUE,
    title        TEXT NOT NULL,
    author       TEXT NOT NULL,
    page_count   INTEGER NOT NULL,
    added_at     TEXT NOT NULL,
    last_read_at TEXT,
    last_page    INTEGER
)
"""

# most recently read first; never-read books alphabetically underneath those
LIST_ORDER = "last_read_at IS NULL, last_read_at DESC, title COLLATE NOCASE"


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="microseconds").replace("+00:00", "Z")


@contextmanager
def _db() -> Iterator[sqlite3.Connection]:
    """A connection with the schema in place; commits on success, rolls back on error."""
    config_store.DATA_DIR.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(config_store.DATA_DIR / "library.db", timeout=10)
    con.row_factory = sqlite3.Row
    con.executescript(SCHEMA)
    try:
        with con:
            yield con
    finally:
        con.close()


def cover_path(book_id: str) -> Path:
    return config_store.DATA_DIR / "covers" / f"{book_id}.png"


def _book(row: sqlite3.Row) -> dict:
    return {
        "id": row["id"],
        "path": row["path"],
        "title": row["title"],
        "author": row["author"],
        "page_count": row["page_count"],
        "added_at": row["added_at"],
        "last_read_at": row["last_read_at"],
        "last_page": row["last_page"],
        "file_url": f"/api/books/{row['id']}/file",
        "cover_url": f"/api/books/{row['id']}/cover",
        "missing": not Path(row["path"]).is_file(),
    }


def list_books() -> list[dict]:
    with _db() as con:
        rows = con.execute(f"SELECT * FROM books ORDER BY {LIST_ORDER}").fetchall()
    return [_book(row) for row in rows]


def get_book(book_id: str) -> dict | None:
    with _db() as con:
        row = con.execute("SELECT * FROM books WHERE id = ?", (book_id,)).fetchone()
    return _book(row) if row else None


def book_by_path(path: Path) -> dict | None:
    with _db() as con:
        row = con.execute("SELECT * FROM books WHERE path = ?", (str(path),)).fetchone()
    return _book(row) if row else None


def current_book() -> dict | None:
    """The book the reader was in most recently: the one to resume on open."""
    with _db() as con:
        row = con.execute(
            "SELECT * FROM books WHERE last_read_at IS NOT NULL"
            " ORDER BY last_read_at DESC LIMIT 1"
        ).fetchone()
    return _book(row) if row else None


def add_book(path: Path) -> dict | None:
    """Register the PDF at `path` (it stays where it is); None if it is not a readable PDF."""
    path = path.resolve()
    info = pdfs.inspect(path)
    if info is None:
        return None
    book_id = uuid.uuid4().hex
    with _db() as con:
        con.execute(
            "INSERT INTO books (id, path, title, author, page_count, added_at)"
            " VALUES (?, ?, ?, ?, ?, ?)",
            (book_id, str(path), info["title"] or path.stem, info["author"],
             info["page_count"], _now()),
        )
    cover = cover_path(book_id)
    cover.parent.mkdir(parents=True, exist_ok=True)
    pdfs.write_cover(path, cover)
    return get_book(book_id)


def import_folder(folder: Path) -> tuple[list[dict], list[str]]:
    """Register every PDF directly inside `folder`.

    PDFs already in the library are left alone. Returns the books that were added
    and the names of the files that are not readable PDFs.
    """
    added: list[dict] = []
    unreadable: list[str] = []
    for path in sorted(folder.iterdir(), key=lambda p: p.name.lower()):
        if path.name.startswith(".") or path.suffix.lower() != ".pdf" or not path.is_file():
            continue
        if book_by_path(path) is not None:
            continue
        book = add_book(path)
        if book:
            added.append(book)
        else:
            unreadable.append(path.name)
    return added, unreadable


def set_progress(book_id: str, page: int) -> bool:
    """Remember that the reader is on `page` of a book; False when the book is unknown.

    The page is clamped to the book's length, so a stale tab cannot leave a resume
    position past the end.
    """
    with _db() as con:
        cur = con.execute(
            "UPDATE books SET last_page = MIN(MAX(?, 1), page_count), last_read_at = ?"
            " WHERE id = ?",
            (page, _now(), book_id),
        )
    return cur.rowcount > 0


def remove_book(book_id: str) -> bool:
    """Forget a book and its cover; the PDF on disk is not touched. False when unknown."""
    with _db() as con:
        cur = con.execute("DELETE FROM books WHERE id = ?", (book_id,))
    cover_path(book_id).unlink(missing_ok=True)
    return cur.rowcount > 0
