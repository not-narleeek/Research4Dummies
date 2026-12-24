"""Library service: which PDFs the reader registered, where each one is on disk, how
far the reader got in it, and which passages were captured in it.

That is app state, so it lives in SQLite (PLAN invariant 1): the book list, reading
progress, and for each captured passage its anchor on the page plus a pointer to
its note. The PDFs themselves stay where they are and are only referenced by path.
A captured passage's note is a markdown card beside the PDF (see sidecars.py); cover
images are a derived cache under DATA_DIR/covers.
"""

import json
import re
import sqlite3
import subprocess
import sys
import urllib.request
import uuid
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import unquote, urlparse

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
    sessions     INTEGER NOT NULL DEFAULT 0,
    pinned       INTEGER NOT NULL DEFAULT 0,
    year         INTEGER  -- 0 once looked for and not found, so it is not looked for again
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
CREATE TABLE IF NOT EXISTS projects (
    id          TEXT PRIMARY KEY,
    name        TEXT NOT NULL,
    color       TEXT NOT NULL,
    position    INTEGER NOT NULL,
    created_at  TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS book_projects (
    book_id     TEXT NOT NULL,
    project_id  TEXT NOT NULL,
    PRIMARY KEY (book_id, project_id)
);
CREATE TABLE IF NOT EXISTS tags (
    id          INTEGER PRIMARY KEY,
    name        TEXT NOT NULL UNIQUE COLLATE NOCASE
);
CREATE TABLE IF NOT EXISTS book_tags (
    book_id     TEXT NOT NULL,
    tag_id      INTEGER NOT NULL,
    PRIMARY KEY (book_id, tag_id)
);
"""

# columns added after a library was first made: which table each goes to, and how
MIGRATIONS = {
    "figure": ("highlights", "ALTER TABLE highlights ADD COLUMN figure INTEGER NOT NULL DEFAULT 0"),
    "sessions": ("books", "ALTER TABLE books ADD COLUMN sessions INTEGER NOT NULL DEFAULT 0"),
    "pinned": ("books", "ALTER TABLE books ADD COLUMN pinned INTEGER NOT NULL DEFAULT 0"),
    "year": ("books", "ALTER TABLE books ADD COLUMN year INTEGER"),
}
SESSION_GAP_MINUTES = 30  # a reading resumed later than this is another session

FIGURE_QUOTE = "[Figure]"  # the quote of a figure that holds no text
EQUATION_QUOTE = "[Equation]"  # the quote of an equation whose text layer is empty
NOTE_COLOR = "#facc15"  # the stroke over a kept passage on the page: the marker's yellow
WORKED_COLOR = "#0078c7"  # the same over a note the agent has added to: the pen's blue


def note_colours() -> dict[str, str]:
    """The reader's two strokes over a kept passage on the page: over a note, and over
    one the agent has added to; the design's own until the reader changes them."""
    cfg = config_store.read_config()
    return {
        "note_color": cfg.get("note_color", NOTE_COLOR),
        "worked_color": cfg.get("worked_color", WORKED_COLOR),
    }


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
    for column, (table, statement) in MIGRATIONS.items():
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
    from . import connections as kept

    cards = len(list_highlights(book)) + len(list_answers(book)) + len(kept.list_connections(book))
    agents_md.update(
        agents_md_path(book["path"]),
        lambda text: agents_md.replace_section(
            text, "Reading state", agents_md.reading_state(book["last_page"], book["sessions"], cards)
        ),
    )


def refresh_cards(book: dict) -> None:
    """Write the book's cards into its AGENTS.md, when it has one."""
    agents_md.update(
        agents_md_path(book["path"]),
        lambda text: agents_md.replace_section(
            text,
            "Companion cards",
            agents_md.cards_table(list_highlights(book), list_answers(book), _connections(book)),
        ),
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


def _mark_words(note: dict, answers: list[dict], linked: list[dict]) -> str:
    """What a note says on the exported PDF, where its highlight is opened: the passage
    as the notes file prints it (an equation's LaTeX, else its words), the reader's
    comment, then the agent's answers and the connections kept on it."""
    parts = [note["latex"] or note["quote"]]
    if note["thought"]:
        parts.append(note["thought"])
    parts += [f"{answer['question']}\n\n{answer['answer']}" for answer in answers]
    parts += [
        f"{sidecars.KINDS[item['category']]}{' · DIFFERS' if item['differs'] else ''}:"
        f" {item['title']}{f' ({item['year']})' if item['year'] else ''} — {item['why']} {item['url']}"
        for item in linked
    ]
    return "\n\n".join(parts)


def annotated_pdf(book: dict) -> bytes | None:
    """The book's PDF with every note marked on its page, as a copy to take out of the
    app: a highlight over the passage, in the note's colour (`WORKED_COLOR` where the
    agent added to the note, `NOTE_COLOR` otherwise), carrying the passage, the reader's
    comment and what the agent made of it. None when the book has no notes. The reader's
    own file is not written."""
    notes = sorted(list_highlights(book), key=lambda note: (note["page"], note["number"]))
    if not notes:
        return None
    answers = list_answers(book)
    linked = _connections(book)
    # the notes the agent added to: one an answer or a connection hangs on
    worked = {card["note"] for card in (*answers, *linked) if card["note"] is not None}
    colours = note_colours()
    marks = [
        {
            "page": note["page"],
            "quads": note["quads"],
            "color": colours["worked_color"] if note["number"] in worked else colours["note_color"],
            "words": _mark_words(
                note,
                [answer for answer in answers if answer["note"] == note["number"]],
                [item for item in linked if item["note"] == note["number"]],
            ),
        }
        for note in notes
    ]
    return pdfs.annotated(Path(book["path"]), marks)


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
        "year": row["year"] or None,
        "pinned": bool(row["pinned"]),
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


def _catalog(con: sqlite3.Connection, book_ids: Iterable[str]) -> dict[str, dict]:
    """What the catalog holds of these papers: the projects each is in (in the rail's
    order), its tags, and how many notes it has; three queries whatever the library's size."""
    ids = list(book_ids)
    if not ids:
        return {}
    marks = ",".join("?" * len(ids))
    projects = {row["id"]: _project(row) for row in con.execute("SELECT * FROM projects ORDER BY position")}
    found = {book_id: {"projects": [], "tags": [], "note_count": 0} for book_id in ids}
    linked: dict[str, set[str]] = {book_id: set() for book_id in ids}
    for link in con.execute(f"SELECT book_id, project_id FROM book_projects WHERE book_id IN ({marks})", ids):
        linked[link["book_id"]].add(link["project_id"])
    for project in projects.values():  # the rail's order, not the table's
        for book_id, member_of in linked.items():
            if project["id"] in member_of:
                found[book_id]["projects"].append(project)
    for tag in con.execute(
        f"SELECT bt.book_id, t.name FROM book_tags bt JOIN tags t ON t.id = bt.tag_id"
        f" WHERE bt.book_id IN ({marks}) ORDER BY t.name",
        ids,
    ):
        found[tag["book_id"]]["tags"].append(tag["name"])
    for count in con.execute(
        f"SELECT book_id, COUNT(*) AS notes FROM highlights WHERE book_id IN ({marks})"
        " GROUP BY book_id",
        ids,
    ):
        found[count["book_id"]]["note_count"] = count["notes"]
    return found


def _enriched(con: sqlite3.Connection, row: sqlite3.Row) -> dict:
    return _with_notes_file({**_book(row), **_catalog(con, [row["id"]])[row["id"]]})


def _fill_years(con: sqlite3.Connection) -> None:
    """Give the papers of a library made before years were kept the year of their file,
    once: a file that says none is marked as looked at, and is not opened again."""
    for row in con.execute("SELECT id, path FROM books WHERE year IS NULL").fetchall():
        con.execute(
            "UPDATE books SET year = ? WHERE id = ?",
            (pdfs.year_of(Path(row["path"])) or 0, row["id"]),
        )


def list_books() -> list[dict]:
    with _db() as con:
        _fill_years(con)
        rows = con.execute(f"SELECT * FROM books ORDER BY {LIST_ORDER}").fetchall()
        catalog = _catalog(con, [row["id"] for row in rows])
    return [_with_notes_file({**_book(row), **catalog[row["id"]]}) for row in rows]


def get_book(book_id: str) -> dict | None:
    with _db() as con:
        row = con.execute("SELECT * FROM books WHERE id = ?", (book_id,)).fetchone()
        return _enriched(con, row) if row else None


def book_by_path(path: Path) -> dict | None:
    with _db() as con:
        row = con.execute("SELECT * FROM books WHERE path = ?", (str(path),)).fetchone()
        return _enriched(con, row) if row else None


def current_book() -> dict | None:
    """The book the reader was in most recently, among those still on disk: the one to
    resume on open. A file that has moved or gone is no resume target."""
    with _db() as con:
        rows = con.execute(
            "SELECT * FROM books WHERE last_read_at IS NOT NULL ORDER BY last_read_at DESC"
        ).fetchall()
        row = next((row for row in rows if Path(row["path"]).is_file()), None)
        return _enriched(con, row) if row else None


def add_book(path: Path) -> dict | None:
    """Register the PDF at `path` (it stays where it is); None if it is not a readable PDF."""
    path = path.resolve()
    info = pdfs.inspect(path)
    if info is None:
        return None
    book_id = uuid.uuid4().hex
    with _db() as con:
        con.execute(
            "INSERT INTO books (id, path, title, author, page_count, year, added_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?)",
            (book_id, str(path), info["title"] or path.stem, info["author"],
             info["page_count"], info["year"] or 0, _now()),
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
        con.execute("DELETE FROM book_projects WHERE book_id = ?", (book_id,))
        con.execute("DELETE FROM book_tags WHERE book_id = ?", (book_id,))
        _prune_tags(con)
        cur = con.execute("DELETE FROM books WHERE id = ?", (book_id,))
    cover_path(book_id).unlink(missing_ok=True)
    cover_path(book_id, "art").unlink(missing_ok=True)
    return cur.rowcount > 0


# ---- The catalog: projects, tags, pins; a file that moved; what a project exports ----

PROJECT_COLORS = (  # the dots a project's name stands under: muted, never a rainbow
    "#e8b04a",
    "#d97757",
    "#8fbf8f",
    "#7fa6c9",
    "#b48ead",
    "#cdb98a",
    "#6fb3b0",
    "#9aa3ad",
)
MAX_TAG_LENGTH = 40
MAX_DOWNLOAD = 64 * 1024 * 1024  # bytes: a paper is a few; this is not a video downloader
ARXIV_LINK = re.compile(
    r"^(?:https?://)?(?:www\.)?arxiv\.org/(?:abs|pdf|html)/(\d{4}\.\d{4,5})(?:v\d+)?(?:\.pdf)?/?$",
    re.IGNORECASE,
)
ARXIV_ID = re.compile(r"^(\d{4}\.\d{4,5})(?:v\d+)?$", re.IGNORECASE)
_BIB_SPECIAL = str.maketrans(
    {"&": r"\&", "%": r"\%", "$": r"\$", "#": r"\#", "_": r"\_", "{": r"\{", "}": r"\}"}
)

_BIB_FILLERS = {"the", "a", "an", "and", "of", "on", "in", "to", "for", "with", "via", "by", "at", "from"}


class NotImported(Exception):
    """Why one entry of the clipboard could not be added, in a sentence."""


def _project(row: sqlite3.Row) -> dict:
    return {"id": row["id"], "name": row["name"], "color": row["color"]}


def list_projects() -> list[dict]:
    """The projects in the order the rail shows them, each with how many papers it holds
    and how many notes over them."""
    with _db() as con:
        rows = con.execute("SELECT * FROM projects ORDER BY position").fetchall()
        papers = dict(con.execute("SELECT project_id, COUNT(*) FROM book_projects GROUP BY project_id"))
        notes = dict(
            con.execute(
                "SELECT bp.project_id, COUNT(*) FROM book_projects bp"
                " JOIN highlights h ON h.book_id = bp.book_id GROUP BY bp.project_id"
            )
        )
    return [
        {
            **_project(row),
            "position": row["position"],
            "paper_count": papers.get(row["id"], 0),
            "note_count": notes.get(row["id"], 0),
        }
        for row in rows
    ]


def get_project(project_id: str) -> dict | None:
    with _db() as con:
        row = con.execute("SELECT * FROM projects WHERE id = ?", (project_id,)).fetchone()
    return {**_project(row), "position": row["position"]} if row else None


def create_project(name: str, color: str) -> dict:
    """A new project at the end of the rail (`name` and `color` are checked by the caller)."""
    project = {"id": uuid.uuid4().hex, "name": name, "color": color}
    with _db() as con:
        position = con.execute("SELECT COALESCE(MAX(position), -1) + 1 FROM projects").fetchone()[0]
        con.execute(
            "INSERT INTO projects (id, name, color, position, created_at) VALUES (?, ?, ?, ?, ?)",
            (project["id"], name, color, position, _now()),
        )
    return {**project, "position": position, "paper_count": 0, "note_count": 0}


def update_project(project_id: str, name: str | None, color: str | None) -> dict | None:
    """Give a project another name or colour; only what is named. None when it is unknown."""
    with _db() as con:
        if not con.execute("SELECT 1 FROM projects WHERE id = ?", (project_id,)).fetchone():
            return None
        con.execute(
            "UPDATE projects SET name = COALESCE(?, name), color = COALESCE(?, color)"
            " WHERE id = ?",
            (name, color, project_id),
        )
        row = con.execute("SELECT * FROM projects WHERE id = ?", (project_id,)).fetchone()
    return {**_project(row), "position": row["position"]}


def delete_project(project_id: str) -> bool:
    """Forget a project; its papers stay in the library, under whatever else files them."""
    with _db() as con:
        con.execute("DELETE FROM book_projects WHERE project_id = ?", (project_id,))
        cur = con.execute("DELETE FROM projects WHERE id = ?", (project_id,))
    return cur.rowcount > 0


def set_book_projects(book_id: str, project_ids: list[str]) -> dict | None:
    """Make these the projects a paper is in (several at once, or none: the Inbox); None
    when the paper is unknown, ValueError when a project is."""
    wanted = list(dict.fromkeys(project_ids))
    with _db() as con:
        if not con.execute("SELECT 1 FROM books WHERE id = ?", (book_id,)).fetchone():
            return None
        known = {row[0] for row in con.execute("SELECT id FROM projects")}
        if unknown := [project for project in wanted if project not in known]:
            raise ValueError(f"Unknown project: {unknown[0]}")
        con.execute("DELETE FROM book_projects WHERE book_id = ?", (book_id,))
        con.executemany(
            "INSERT INTO book_projects (book_id, project_id) VALUES (?, ?)",
            [(book_id, project) for project in wanted],
        )
        return _enriched(con, con.execute("SELECT * FROM books WHERE id = ?", (book_id,)).fetchone())


def _prune_tags(con: sqlite3.Connection) -> None:
    con.execute("DELETE FROM tags WHERE id NOT IN (SELECT tag_id FROM book_tags)")


def set_book_tags(book_id: str, names: list[str]) -> dict | None:
    """Make these the paper's tags, each written once however it was cased; a tag no
    paper carries is forgotten. None when the paper is unknown."""
    tags: list[str] = []
    for name in names:
        name = " ".join(name.split())
        if name and name.casefold() not in {tag.casefold() for tag in tags}:
            tags.append(name)
    with _db() as con:
        if not con.execute("SELECT 1 FROM books WHERE id = ?", (book_id,)).fetchone():
            return None
        con.execute("DELETE FROM book_tags WHERE book_id = ?", (book_id,))
        for tag in tags:
            con.execute("INSERT OR IGNORE INTO tags (name) VALUES (?)", (tag,))
            con.execute(
                "INSERT INTO book_tags (book_id, tag_id) SELECT ?, id FROM tags WHERE name = ?",
                (book_id, tag),
            )
        _prune_tags(con)
        return _enriched(con, con.execute("SELECT * FROM books WHERE id = ?", (book_id,)).fetchone())


def update_book(
    book_id: str,
    *,
    title: str | None = None,
    author: str | None = None,
    year: int | None = None,
    pinned: bool | None = None,
) -> dict | None:
    """Change what the library says of a paper; only what is named. None when it is unknown.

    A paper named for its exported notes file keeps them under its new name: the file
    is renamed beside the PDF.
    """
    with _db() as con:
        row = con.execute("SELECT * FROM books WHERE id = ?", (book_id,)).fetchone()
        if not row:
            return None
        con.execute(
            "UPDATE books SET title = COALESCE(?, title), author = COALESCE(?, author),"
            " year = COALESCE(?, year), pinned = COALESCE(?, pinned) WHERE id = ?",
            (title, author, year, pinned, book_id),
        )
        book = _enriched(con, con.execute("SELECT * FROM books WHERE id = ?", (book_id,)).fetchone())
        if title is not None and title != row["title"]:
            before = notes_path(_book(row))
            after = notes_path(book)
            if before.is_file() and not after.exists():
                before.rename(after)
                book["notes_file"] = after.name
        return book


def relink_book(book_id: str, path: Path, info: dict) -> dict | None:
    """Point a paper at its file where it now is (`info`: what `pdfs.inspect` says of
    it); None when the paper is unknown. Where the reader got to stays, brought back
    within the file's pages, and so do the notes. The covers are drawn again."""
    with _db() as con:
        row = con.execute("SELECT * FROM books WHERE id = ?", (book_id,)).fetchone()
        if not row:
            return None
        by_file = row["title"] == Path(row["path"]).stem
        con.execute(
            "UPDATE books SET path = ?, page_count = ?, last_page = ?, title = ?, author = ?,"
            " year = ? WHERE id = ?",
            (
                str(path),
                info["page_count"],
                min(row["last_page"] or 1, info["page_count"]),
                Path(path).stem if by_file else row["title"],
                row["author"] or info["author"],
                row["year"] or info["year"] or 0,
                book_id,
            ),
        )
        book = _enriched(con, con.execute("SELECT * FROM books WHERE id = ?", (book_id,)).fetchone())
    for style in ("page1", "art"):
        cover_path(book_id, style).unlink(missing_ok=True)
    pdfs.write_cover(path, cover_path(book_id))
    return book


def search_notes(query: str) -> list[str]:
    """The papers whose saved notes (their cards beside the PDF) hold every word of
    `query`, whatever their case."""
    words = query.casefold().split()
    if not words:
        return []
    with _db() as con:
        cards = con.execute(
            "SELECT book_id, card FROM highlights"
            " UNION SELECT book_id, card FROM answers"
            " UNION SELECT book_id, card FROM connections"
        ).fetchall()
    hits: set[str] = set()
    for row in cards:
        try:
            text = Path(row["card"]).read_text(encoding="utf-8").casefold()
        except OSError:
            continue
        if all(word in text for word in words):
            hits.add(row["book_id"])
    return sorted(hits)


def _launch(*command: str) -> None:
    """Start a desktop program and let it go; RuntimeError when there is none to start."""
    try:
        subprocess.Popen(
            command, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True
        )
    except OSError as exc:
        raise RuntimeError(f"The desktop could not open it ({exc.strerror or exc})") from exc


def show_in_folder(path: Path) -> None:
    """Open the desktop's file manager on `path`."""
    if sys.platform == "darwin":
        _launch("open", "-R", str(path))
    elif sys.platform == "win32":
        _launch("explorer", f"/select,{path}")
    else:
        _launch("xdg-open", str(path.parent))


def open_externally(path: Path) -> None:
    """Open `path` in whatever the desktop opens its kind of file with."""
    if sys.platform == "win32":
        _launch("cmd", "/c", "start", "", str(path))
    elif sys.platform == "darwin":
        _launch("open", str(path))
    else:
        _launch("xdg-open", str(path))


def _tex(text: str) -> str:
    """A field as BibTeX wants it: its ten special characters escaped."""
    return (
        text.replace("\\", "\\textbackslash{}")
        .replace("~", "\\textasciitilde{}")
        .replace("^", "\\textasciicircum{}")
        .translate(_BIB_SPECIAL)
    )


def _bib_key(title: str, author: str, year: int | None, taken: set[str]) -> str:
    """A BibTeX key a person could guess: the first author's surname, the year, the
    title's first real word; the next letter of the alphabet when two papers share them."""
    words = author.split()
    surname = re.sub(r"[^a-z]", "", words[-1].casefold()) if words else ""
    word = next(
        (w for w in re.findall(r"[a-z0-9]+", title.casefold()) if len(w) > 2 and w not in _BIB_FILLERS),
        "",
    )
    stem = f"{surname or 'anon'}{year or 'nd'}{word}"
    key, n = stem, ord("a")
    while key in taken:
        key = f"{stem}{chr(n)}"
        n += 1
    taken.add(key)
    return key


def _file_stem(name: str) -> str:
    """A name as a file can be called: letters, digits, a dot, a dash."""
    return re.sub(r"[^A-Za-z0-9._-]+", "-", name).strip("-.") or "project"


def bibliography(project_id: str, fmt: str) -> dict | None:
    """A project's papers as a bibliography (`fmt` is `bib` or `md`), by author; None
    when the project is unknown."""
    with _db() as con:
        project = con.execute("SELECT name FROM projects WHERE id = ?", (project_id,)).fetchone()
        if not project:
            return None
        rows = con.execute(
            "SELECT b.* FROM books b JOIN book_projects bp ON bp.book_id = b.id"
            " WHERE bp.project_id = ? ORDER BY b.author COLLATE NOCASE, b.title COLLATE NOCASE",
            (project_id,),
        ).fetchall()
    name = _file_stem(project["name"])
    if fmt == "md":
        lines = [f"# {project['name']}", ""]
        for row in rows:
            paper = _book(row)
            when = f" ({paper['year']})" if paper["year"] else ""
            lines.append(f"- {paper['author'] or 'Unknown author'}{when}. *{paper['title']}*.")
            lines.append(f"  `{row['path']}`")
        return {"text": "\n".join(lines) + "\n", "filename": f"{name}.md"}
    taken: set[str] = set()
    entries = []
    for row in rows:
        paper = _book(row)
        fields = [
            f"  title = {{{_tex(paper['title'])}}}",
            f"  author = {{{_tex(paper['author'])}}}",
        ]
        if paper["year"]:
            fields.append(f"  year = {{{paper['year']}}}")
        fields.append(f"  file = {{{row['path']}}}")
        key = _bib_key(paper["title"], paper["author"], paper["year"], taken)
        entries.append(f"@misc{{{key},\n" + ",\n".join(fields) + "\n}")
    return {"text": "\n\n".join(entries) + "\n", "filename": f"{name}.bib"}


def _fetch(url: str) -> bytes:
    """A file from the web for "New from clipboard", read whole and no further than
    MAX_DOWNLOAD."""
    request = urllib.request.Request(url, headers={"User-Agent": "research4dummies"})
    with urllib.request.urlopen(request, timeout=60) as response:
        return response.read(MAX_DOWNLOAD + 1)


def _register(path: Path) -> dict:
    if book_by_path(path) is not None:
        raise NotImported("Already in the library")
    book = add_book(path)
    if book is None:
        raise NotImported("Not a readable PDF")
    return book


def _download(url: str, name: str, download_dir: Path | None) -> dict:
    """Fetch a PDF from `url` into `download_dir` and register it."""
    if download_dir is None:
        raise NotImported("Needs a folder to save downloads into")
    dest = download_dir / name
    if not dest.is_file():
        try:
            data = _fetch(url)
        except OSError as exc:
            raise NotImported(f"Could not download it ({exc.strerror or exc})") from exc
        if len(data) > MAX_DOWNLOAD:
            raise NotImported("Larger than 64 MB")
        if not data.startswith(b"%PDF"):
            raise NotImported("What came back is not a PDF")
        download_dir.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(data)
    return _register(dest)


def _import_entry(entry: str, download_dir: Path | None) -> list[dict]:
    """One line of the clipboard: a PDF's path, a folder of them, an arXiv id or link,
    or a link to a PDF."""
    path = Path(entry.removeprefix("file://")).expanduser()
    if entry.startswith(("file://", "/", "~")) or path.exists():
        if path.is_dir():
            added, unreadable = import_folder(path)
            if not added:
                raise NotImported(
                    "Already in the library"
                    if not unreadable
                    else f"Not readable PDFs: {', '.join(unreadable)}"
                )
            return added
        if not path.is_file():
            raise NotImported("No file at that path")
        return [_register(path)]
    arxiv = ARXIV_LINK.match(entry) or ARXIV_ID.match(entry)
    if arxiv:
        paper = arxiv.group(1)
        return [_download(f"https://arxiv.org/pdf/{paper}", f"{paper}.pdf", download_dir)]
    if entry.startswith(("http://", "https://")):
        url = urlparse(entry)
        name = _file_stem(unquote(url.path.rsplit("/", 1)[-1]) or url.netloc)
        return [_download(entry, name if name.lower().endswith(".pdf") else f"{name}.pdf", download_dir)]
    raise NotImported("Not a path on this computer, an arXiv id or a link")


def import_clipboard(text: str, download_dir: Path | None) -> dict:
    """Register what the clipboard holds, one entry to a line (see `_import_entry`):
    the books added, and for each line that could not be, why."""
    added: list[dict] = []
    errors: list[dict] = []
    for number, raw in enumerate(text.splitlines(), start=1):
        entry = raw.strip().strip("\"'").strip()
        if not entry:
            continue
        try:
            added.extend(_import_entry(entry, download_dir))
        except (NotImported, OSError) as exc:
            errors.append({"line": number, "reason": str(exc)[:200]})
    return {"added": added, "errors": errors}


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
