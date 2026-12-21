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

from . import agents_md, config_store, pdfs, sidecars

SCHEMA = """
CREATE TABLE IF NOT EXISTS books (
    id           TEXT PRIMARY KEY,
    path         TEXT NOT NULL UNIQUE,
    title        TEXT NOT NULL,
    author       TEXT NOT NULL,
    page_count   INTEGER NOT NULL,
    added_at     TEXT NOT NULL,
    last_read_at TEXT,
    last_page    INTEGER,
    sessions     INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS answers (
    id          TEXT PRIMARY KEY,
    book_id     TEXT NOT NULL,
    page        INTEGER NOT NULL,
    card        TEXT NOT NULL,
    created_at  TEXT NOT NULL,
    note_id     TEXT  -- the note the answer hangs on; NULL when it was about none
);
CREATE TABLE IF NOT EXISTS connections (
    id          TEXT PRIMARY KEY,
    book_id     TEXT NOT NULL,
    page        INTEGER NOT NULL,
    card        TEXT NOT NULL,
    created_at  TEXT NOT NULL,
    note_id     TEXT  -- the note the connection was found for; NULL when it was none
);
CREATE TABLE IF NOT EXISTS highlights (
    id          TEXT PRIMARY KEY,
    book_id     TEXT NOT NULL,
    page        INTEGER NOT NULL,
    quads       TEXT NOT NULL,
    card        TEXT NOT NULL,
    created_at  TEXT NOT NULL,
    figure      INTEGER NOT NULL DEFAULT 0
);
"""

# libraries made before notes could capture figures: their notes are all of text
MIGRATIONS = {
    "figure": "ALTER TABLE highlights ADD COLUMN figure INTEGER NOT NULL DEFAULT 0",
    "sessions": "ALTER TABLE books ADD COLUMN sessions INTEGER NOT NULL DEFAULT 0",
}
SESSION_GAP_MINUTES = 30  # a reading resumed later than this is another session

FIGURE_QUOTE = "[Figure]"  # the quote of a figure that holds no text
EQUATION_QUOTE = "[Equation]"  # the quote of an equation whose text layer is empty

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
    tables = {
        table: {row[1] for row in con.execute(f"PRAGMA table_info({table})")}
        for table in ("highlights", "books")
    }
    for column, statement in MIGRATIONS.items():
        table = "books" if column == "sessions" else "highlights"
        if column not in tables[table]:
            con.execute(statement)
            if column == "sessions":  # a book already read has had its first session
                con.execute("UPDATE books SET sessions = 1 WHERE last_read_at IS NOT NULL")
    try:
        with con:
            yield con
    finally:
        con.close()


def cover_path(book_id: str, style: str = "page1") -> Path:
    """A book's cached page-1 cover, or its art cover (`style="art"`)."""
    return config_store.DATA_DIR / "covers" / f"{book_id}{'' if style == 'page1' else '.art'}.png"


def agents_md_path(pdf_path: str | Path) -> Path:
    """Where a book's memory lives: `AGENTS.md` in its sidecar folder."""
    return agents_md.agents_md_path(Path(pdf_path))


def refresh_reading_state(book_id: str) -> None:
    """Write where the reader is into the book's AGENTS.md, when it has one."""
    book = get_book(book_id)
    if book is None:
        return
    path = agents_md_path(book["path"])
    text = agents_md.read(path)
    if text is None:
        return
    from . import connections as kept

    cards = len(list_highlights(book)) + len(list_answers(book)) + len(kept.list_connections(book))
    path.write_text(
        agents_md.replace_section(
            text, "Reading state", agents_md.reading_state(book["last_page"], book["sessions"], cards)
        ),
        encoding="utf-8",
    )


def refresh_cards(book: dict) -> None:
    """Write the book's cards into its AGENTS.md, when it has one."""
    path = agents_md_path(book["path"])
    text = agents_md.read(path)
    if text is None:
        return
    path.write_text(
        agents_md.replace_section(
            text,
            "Companion cards",
            agents_md.cards_table(list_highlights(book), list_answers(book), _connections(book)),
        ),
        encoding="utf-8",
    )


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
    answers = list_answers(book)
    if not notes and not answers:
        return None
    path = notes_path(book)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        sidecars.render_notes(
            book["title"], book["author"], notes, exported=_now()[:10], answers=answers,
            connections=_connections(book),
        ),
        encoding="utf-8",
    )
    return {"path": str(path), "file": path.name, "notes": len(notes), "answers": len(answers)}


def _connections(book: dict) -> list[dict]:
    from . import connections

    return connections.list_connections(book)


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
        "sessions": row["sessions"],
        "memory": agents_md_path(row["path"]).is_file(),
        "agents_md_path": str(agents_md_path(row["path"])),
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
    now = _now()
    with _db() as con:
        cur = con.execute(
            "UPDATE books SET"
            " sessions = sessions + (last_read_at IS NULL"
            " OR (julianday(?1) - julianday(last_read_at)) * 1440 > ?2),"
            " last_page = MIN(MAX(?3, 1), page_count), last_read_at = ?1"
            " WHERE id = ?4",
            (now, SESSION_GAP_MINUTES, page, book_id),
        )
    changed = cur.rowcount > 0
    if changed:
        refresh_reading_state(book_id)
    return changed


def remove_book(book_id: str) -> bool:
    """Forget a book, its cover and where its captured passages sit; False when unknown.

    The note cards beside the PDF stay: they are the reader's notes, not the library's.
    """
    with _db() as con:
        con.execute("DELETE FROM answers WHERE book_id = ?", (book_id,))
        cur = con.execute("DELETE FROM books WHERE id = ?", (book_id,))
    cover_path(book_id).unlink(missing_ok=True)
    cover_path(book_id, "art").unlink(missing_ok=True)
    return cur.rowcount > 0


ELEMENT_SLACK = 0.5  # points two anchors may differ by and still be one element of the page


def same_element(a: list, b: list) -> bool:
    """Whether two anchors lie on one element of a page: as many boxes, each where
    the other's is (to the slack, for the page laid out at another zoom)."""
    return len(a) == len(b) and all(
        abs(x[0] - y[0]) <= ELEMENT_SLACK and abs(x[1] - y[1]) <= ELEMENT_SLACK
        and abs(x[2] - y[2]) <= ELEMENT_SLACK and abs(x[3] - y[3]) <= ELEMENT_SLACK
        for x, y in zip(a, b, strict=True)
    )


NOTE_FIELDS = (  # what a note is made of, as the app hands it out
    "id", "page", "quads", "content_id", "card", "created_at", "number", "quote", "thought",
    "figure", "math", "latex", "latex_by",
)

def content_id(page: int, quads: list) -> str:
    """The stable name of an element of a page: its page and the box around its
    boxes, in whole points."""
    left = min(q[0] for q in quads)
    top = min(q[1] for q in quads)
    return (
        f"p{page}:{left:.0f}:{top:.0f}:{max(q[0] + q[2] for q in quads):.0f}:"
        f"{max(q[1] + q[3] for q in quads):.0f}"
    )


def _highlight(row: sqlite3.Row, card: dict) -> dict:
    return {
        "id": row["id"],
        "page": row["page"],
        "quads": json.loads(row["quads"]),
        "content_id": content_id(row["page"], json.loads(row["quads"])),
        "card": f"cards/{Path(row['card']).name}",
        "created_at": row["created_at"],
        "number": card["number"],
        "quote": card["quote"],
        "thought": card["thought"],
        "figure": bool(row["figure"]),
        "math": card.get("math", False),
        "latex": card.get("latex"),
        "latex_by": card.get("latex_by"),  # "layer": transcribed from the text layer; "agent": corrected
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
        books = {
            row["id"]: (row["title"], row["path"])
            for row in con.execute(f"SELECT id, title, path FROM books WHERE id IN ({marks})", book_ids)
        }
    titles = {book_id: title for book_id, (title, _) in books.items()}
    paths = {book_id: path for book_id, (_, path) in books.items()}
    notes = []
    for highlight_id in ids:
        row = rows.get(highlight_id)
        if row is None:
            continue
        card = sidecars.read_card(Path(row["card"]))
        if card is not None:
            notes.append(
                {
                    **_highlight(row, card),
                    "book_title": titles.get(row["book_id"], ""),
                    "book_path": paths.get(row["book_id"], ""),
                }
            )
    return notes


def get_highlight(book: dict, highlight_id: str) -> dict | None:
    """One saved note of the book, its note read from its card and the book's file
    under `book_path`; None when it is unknown or its card was deleted by hand."""
    with _db() as con:
        row = con.execute(
            "SELECT * FROM highlights WHERE id = ? AND book_id = ?",
            (highlight_id, book["id"]),
        ).fetchone()
    if row is None:
        return None
    card = sidecars.read_card(Path(row["card"]))
    if card is None:
        return None
    return {**_highlight(row, card), "book_path": book["path"]}


CROP_MARGIN = 4  # points around what a note anchors: the edges of its glyphs are not cut


def note_crop(note: dict) -> bytes | None:
    """The region of its page a note anchors, cropped from the page as it is
    displayed: what the text layer cannot carry, an equation or a figure. None
    when it cannot be rendered."""
    return pdfs.crop_region(
        Path(note["book_path"]), note["page"], note_region(note["quads"])
    )


def add_highlight(
    book: dict, page: int, quads: list[list[float]], quote: str, thought: str, figure: bool = False,
    math: bool = False, latex: str | None = None, latex_by: str = "layer",
) -> dict:
    """Save a captured passage: its note as a card beside the PDF, its anchor in SQLite.

    A figure's note (a graph, table, diagram or image) keeps the text inside the
    figure as its quote; the box it fills is its anchor. An equation's note keeps the
    LaTeX it was transcribed to (`latex`, None when the text layer gave none), beside
    the text as the layer has it, `latex_by` saying who made it ("layer", or "agent"
    when the agent corrected the reading before the note was saved).

    An element kept again is the note already kept of it: the same words on the same
    boxes of the same page give that note, with the new thought when it had none.
    """
    words = " ".join(quote.split())
    for kept in list_highlights(book):
        if (
            kept["page"] == page
            and " ".join(kept["quote"].split()) == words
            and same_element(kept["quads"], quads)
        ):
            card_path = Path(_card_path(book, kept["id"]))
            if thought.strip() and not kept["thought"].strip():
                sidecars.set_thought(card_path, thought)
                kept = {**kept, "thought": thought.strip()}
            # an equation kept again with a reading the agent checked, or where the
            # note had none, takes that reading
            if kept["math"] and latex is not None and (latex_by == "agent" or kept["latex"] is None):
                sidecars.set_latex(card_path, latex, latex_by)
                kept = {**kept, "latex": latex, "latex_by": latex_by}
            return {key: kept[key] for key in NOTE_FIELDS}
    cards = sidecars.cards_dir(Path(book["path"]))
    cards.mkdir(parents=True, exist_ok=True)
    number = sidecars.next_card_number(cards)
    created = _now()
    card_path = cards / f"{number:04d}-{sidecars.slug(quote)}.md"
    sidecars.write_card(
        card_path, number=number, page=page, quote=quote, thought=thought, created=created,
        math=math, latex=latex, latex_by=latex_by,
    )
    highlight_id = uuid.uuid4().hex
    with _db() as con:
        con.execute(
            "INSERT INTO highlights (id, book_id, page, quads, card, created_at, figure)"
            " VALUES (?, ?, ?, ?, ?, ?, ?)",
            (highlight_id, book["id"], page, json.dumps(quads), str(card_path), created, int(figure)),
        )
    refresh_cards(book)
    return {
        "id": highlight_id,
        "page": page,
        "quads": quads,
        "content_id": content_id(page, quads),
        "card": f"cards/{card_path.name}",
        "created_at": created,
        "number": number,
        "quote": quote,
        "thought": thought,
        "figure": figure,
        "math": math,
        "latex": latex,
        "latex_by": latex_by if latex is not None else None,
    }


def _card_path(book: dict, highlight_id: str) -> str:
    with _db() as con:
        row = con.execute(
            "SELECT card FROM highlights WHERE id = ? AND book_id = ?", (highlight_id, book["id"])
        ).fetchone()
    return row["card"]

def set_note_thought(book: dict, highlight_id: str, thought: str) -> dict | None:
    """Put the reader's comment on a kept note in place of the one it had; the note
    as it now is, or None when the highlight is unknown."""
    if get_highlight(book, highlight_id) is None:
        return None
    sidecars.set_thought(Path(_card_path(book, highlight_id)), thought)
    return get_highlight(book, highlight_id)


def note_region(quads: list) -> tuple[float, float, float, float]:
    """The box around a note's boxes, on its page as displayed, grown by the margin."""
    left = min(q[0] for q in quads) - CROP_MARGIN
    top = min(q[1] for q in quads) - CROP_MARGIN
    return (
        left,
        top,
        max(q[0] + q[2] for q in quads) - left + CROP_MARGIN,
        max(q[1] + q[3] for q in quads) - top + CROP_MARGIN,
    )


def _answer(row: sqlite3.Row, book: dict) -> dict | None:
    card = sidecars.read_card(Path(row["card"]))
    if card is None or card.get("answer") is None:  # gone by hand, or not an answer's card
        return None
    note = None
    if row["note_id"]:
        with _db() as con:
            hit = con.execute("SELECT card FROM highlights WHERE id = ?", (row["note_id"],)).fetchone()
        note_card = sidecars.read_card(Path(hit["card"])) if hit else None
        note = note_card["number"] if note_card else None
    return {
        "id": row["id"],
        "book_id": row["book_id"],
        "page": card["page"],
        "number": card["number"],
        "question": card["question"],
        "answer": card["answer"],
        "note": note,
        "motion": card.get("motion"),
        "artifact": card.get("artifact"),
        "card": f"cards/{Path(row['card']).name}",
        "created_at": row["created_at"],
    }


def list_answers(book: dict) -> list[dict]:
    """A book's kept answers, each with the number of the note it hangs on, or None."""
    with _db() as con:
        rows = con.execute(
            "SELECT * FROM answers WHERE book_id = ? ORDER BY page, created_at", (book["id"],)
        ).fetchall()
    return [answer for row in rows if (answer := _answer(row, book)) is not None]


def add_answer(
    book: dict, notes: list[dict], question: str, answer: str, page: int, motion: dict | None = None,
    artifact: str | None = None,
) -> dict:
    """Keep an answer as a card beside the PDF, hanging on the first note it was about.

    That note's page is the answer's page; without a note it is the page given. The
    equation-in-movement plot the answer showed, if any, is kept in the card as its spec.
    `artifact` names what the app asked for: "explain", "visualize", "connections"
    or "ask"; None for the reader's own question, or an answer on no note."""
    cards = sidecars.cards_dir(Path(book["path"]))
    cards.mkdir(parents=True, exist_ok=True)
    number = sidecars.next_card_number(cards)
    created = _now()
    card_path = cards / f"{number:04d}-{sidecars.slug(question)}.md"
    trigger = notes[0]["number"] if notes else None
    sidecars.write_answer_card(
        card_path, number=number, page=notes[0]["page"] if notes else page, question=question,
        answer=answer, created=created, trigger=trigger, motion=motion,
        artifact=artifact if notes else None,
    )
    answer_id = uuid.uuid4().hex
    with _db() as con:
        con.execute(
            "INSERT INTO answers (id, book_id, page, card, created_at, note_id)"
            " VALUES (?, ?, ?, ?, ?, ?)",
            (answer_id, book["id"], notes[0]["page"] if notes else page, str(card_path), created,
             notes[0]["id"] if notes else None),
        )
    refresh_cards(book)
    return {
        "id": answer_id,
        "book_id": book["id"],
        "page": notes[0]["page"] if notes else page,
        "number": number,
        "question": question.strip(),
        "answer": answer.strip(),
        "note": trigger,
        "motion": motion,
        "artifact": artifact if notes else None,
        "card": f"cards/{card_path.name}",
        "created_at": created,
    }


def remove_answer(answer_id: str) -> bool:
    """Forget an answer and delete its card; False when it is unknown."""
    with _db() as con:
        row = con.execute("SELECT card, book_id FROM answers WHERE id = ?", (answer_id,)).fetchone()
        if row is None:
            return False
        con.execute("DELETE FROM answers WHERE id = ?", (answer_id,))
    Path(row["card"]).unlink(missing_ok=True)
    if book := get_book(row["book_id"]):
        refresh_cards(book)
    return True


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
        con.execute("UPDATE answers SET note_id = NULL WHERE note_id = ?", (highlight_id,))
        con.execute("UPDATE connections SET note_id = NULL WHERE note_id = ?", (highlight_id,))
    Path(row["card"]).unlink(missing_ok=True)
    if book := get_book(book_id):
        refresh_cards(book)
    return True
