"""Library service: which PDFs the reader registered, where each one is on disk, how
far the reader got in it, and which passages were captured in it.

That is app state, so it lives in SQLite (PLAN invariant 1): the book list, reading
progress, and for each captured passage its anchor on the page plus a pointer to
its note. The PDFs themselves stay where they are and are only referenced by path.
A captured passage's note is a markdown card beside the PDF (see sidecars.py); cover
images are a derived cache under DATA_DIR/covers.
"""

import json
import sqlite3
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path

from . import config_store, pdfs, sidecars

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
);
CREATE TABLE IF NOT EXISTS highlights (
    id          TEXT PRIMARY KEY,
    book_id     TEXT NOT NULL,
    page        INTEGER NOT NULL,
    quads       TEXT NOT NULL,
    card        TEXT NOT NULL,
    created_at  TEXT NOT NULL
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


def cover_path(book_id: str, style: str = "page1") -> Path:
    """A book's cached page-1 cover, or its art cover (`style="art"`)."""
    return config_store.DATA_DIR / "covers" / f"{book_id}{'' if style == 'page1' else '.art'}.png"


def notes_path(book: dict) -> Path:
    """Where a book's notes are exported to (`<title>.notes.md` beside the PDF)."""
    return sidecars.notes_path(Path(book["path"]), book["title"])


def _with_notes_file(book: dict) -> dict:
    """The book with the name of its exported notes file, when there is one."""
    exported = notes_path(book)
    book["notes_file"] = exported.name if exported.is_file() else None
    return book


def export_notes(book: dict) -> dict | None:
    """Write the book's notes into one notes file beside the PDF, in reading order.

    Returns the file's path and how many notes went into it; None when the book has
    no notes.
    """
    notes = sorted(list_highlights(book), key=lambda note: (note["page"], note["number"]))
    if not notes:
        return None
    path = notes_path(book)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        sidecars.render_notes(book["title"], book["author"], notes, exported=_now()[:10]),
        encoding="utf-8",
    )
    return {"path": str(path), "file": path.name, "notes": len(notes)}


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
    return [_with_notes_file(_book(row)) for row in rows]


def get_book(book_id: str) -> dict | None:
    with _db() as con:
        row = con.execute("SELECT * FROM books WHERE id = ?", (book_id,)).fetchone()
    return _with_notes_file(_book(row)) if row else None


def book_by_path(path: Path) -> dict | None:
    with _db() as con:
        row = con.execute("SELECT * FROM books WHERE path = ?", (str(path),)).fetchone()
    return _with_notes_file(_book(row)) if row else None


def current_book() -> dict | None:
    """The book the reader was in most recently: the one to resume on open."""
    with _db() as con:
        row = con.execute(
            "SELECT * FROM books WHERE last_read_at IS NOT NULL"
            " ORDER BY last_read_at DESC LIMIT 1"
        ).fetchone()
    return _with_notes_file(_book(row)) if row else None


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
    """Forget a book, its cover and where its captured passages sit; False when unknown.

    The note cards beside the PDF stay: they are the reader's notes, not the library's.
    """
    with _db() as con:
        con.execute("DELETE FROM highlights WHERE book_id = ?", (book_id,))
        cur = con.execute("DELETE FROM books WHERE id = ?", (book_id,))
    cover_path(book_id).unlink(missing_ok=True)
    cover_path(book_id, "art").unlink(missing_ok=True)
    return cur.rowcount > 0


def _highlight(row: sqlite3.Row, card: dict) -> dict:
    return {
        "id": row["id"],
        "page": row["page"],
        "quads": json.loads(row["quads"]),
        "card": f"cards/{Path(row['card']).name}",
        "created_at": row["created_at"],
        "number": card["number"],
        "quote": card["quote"],
        "thought": card["thought"],
    }


def list_highlights(book: dict) -> list[dict]:
    """A book's saved highlights, newest first, each carrying the note read from its card."""
    with _db() as con:
        rows = con.execute(
            "SELECT * FROM highlights WHERE book_id = ? ORDER BY created_at DESC",
            (book["id"],),
        ).fetchall()
    highlights = []
    for row in rows:
        card = sidecars.read_card(Path(row["card"]))
        if card is not None:  # a card the reader deleted by hand has nothing left to show
            highlights.append(_highlight(row, card))
    return highlights


def referenced_notes(highlight_ids: list[str]) -> list[dict]:
    """The saved notes with these highlight ids, in the order given, each with its
    book's title under `book_title`.

    Each note is read from its card as it is now; an unknown id, or a card the
    reader deleted by hand, yields nothing for that id.
    """
    ids = list(dict.fromkeys(highlight_ids))
    if not ids:
        return []
    marks = ",".join("?" * len(ids))
    with _db() as con:
        rows = {
            row["id"]: row
            for row in con.execute(
                f"SELECT * FROM highlights WHERE id IN ({marks})", ids
            ).fetchall()
        }
        book_ids = list({row["book_id"] for row in rows.values()})
        marks = ",".join("?" * len(book_ids))
        titles = {
            row["id"]: row["title"]
            for row in con.execute(f"SELECT id, title FROM books WHERE id IN ({marks})", book_ids)
        }
    notes = []
    for highlight_id in ids:
        row = rows.get(highlight_id)
        if row is None:
            continue
        card = sidecars.read_card(Path(row["card"]))
        if card is not None:
            notes.append({**_highlight(row, card), "book_title": titles.get(row["book_id"], "")})
    return notes


def add_highlight(
    book: dict, page: int, quads: list[list[float]], quote: str, thought: str
) -> dict:
    """Save a captured passage: its note as a card beside the PDF, its anchor in SQLite."""
    cards = sidecars.cards_dir(Path(book["path"]))
    cards.mkdir(parents=True, exist_ok=True)
    number = sidecars.next_card_number(cards)
    created = _now()
    card_path = cards / f"{number:04d}-{sidecars.slug(quote)}.md"
    sidecars.write_card(
        card_path, number=number, page=page, quote=quote, thought=thought, created=created
    )
    highlight_id = uuid.uuid4().hex
    with _db() as con:
        con.execute(
            "INSERT INTO highlights (id, book_id, page, quads, card, created_at)"
            " VALUES (?, ?, ?, ?, ?, ?)",
            (highlight_id, book["id"], page, json.dumps(quads), str(card_path), created),
        )
    return {
        "id": highlight_id,
        "page": page,
        "quads": quads,
        "card": f"cards/{card_path.name}",
        "created_at": created,
        "number": number,
        "quote": quote,
        "thought": thought,
    }


def remove_highlight(book_id: str, highlight_id: str) -> bool:
    """Forget a highlight and delete its card; False when it is unknown."""
    with _db() as con:
        row = con.execute(
            "SELECT card FROM highlights WHERE id = ? AND book_id = ?",
            (highlight_id, book_id),
        ).fetchone()
        if row is None:
            return False
        con.execute("DELETE FROM highlights WHERE id = ?", (highlight_id,))
    Path(row["card"]).unlink(missing_ok=True)
    return True
