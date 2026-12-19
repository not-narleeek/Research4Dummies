"""Note cards kept beside a PDF, in its sidecar folder:

    book.pdf
    book.r4d/cards/0001-first-words-of-the-quote.md    one card per saved highlight

A card is a user-editable document with a small front matter block. It is written
once when the passage is captured and read back field by field; string values are
JSON-encoded, which is also valid YAML, so quotes, colons and newlines survive.

On request the cards are also rendered into one plain notes file,
`book.r4d/<title>.notes.md`, for readers outside the app (Obsidian and the like).
It is derived from the cards and rewritten whole on every export.
"""

import json
import re
from pathlib import Path

CARD_NAME = re.compile(r"^(\d{4})-.*\.md$")


def cards_dir(pdf_path: Path) -> Path:
    """The cards directory of the PDF's sidecar folder (`book.r4d` beside `book.pdf`)."""
    return pdf_path.with_suffix(".r4d") / "cards"


def slug(text: str, words: int = 4) -> str:
    """A file-name-friendly version of the first words of `text`."""
    parts = re.findall(r"[^\W_]+", text)[:words]
    return "-".join(part.lower() for part in parts) or "note"


def next_card_number(cards: Path) -> int:
    """One past the highest card number in `cards` (1 for a new folder)."""
    numbers = [int(match.group(1)) for path in cards.glob("*.md") if (match := CARD_NAME.match(path.name))]
    return max(numbers, default=0) + 1


def write_card(
    path: Path, *, number: int, page: int, quote: str, thought: str, created: str
) -> None:
    lines = [
        "---",
        f"id: {number}",
        f"page: {page}",
        "kind: capture",
        f"quote: {json.dumps(quote, ensure_ascii=False)}",
        f"created: {created}",
        "---",
        "",
        *("> " + line if line else ">" for line in quote.split("\n")),
        "",
    ]
    if thought:
        lines += [thought, ""]
    path.write_text("\n".join(lines), encoding="utf-8")


def read_card(path: Path) -> dict | None:
    """The card's fields and its thought; None when the file is missing or not a card."""
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return None
    head, closed, body = text[4:].partition("\n---\n")
    if not text.startswith("---\n") or not closed:
        return None
    meta: dict[str, str] = {}
    for line in head.splitlines():
        key, colon, value = line.partition(":")
        if colon:
            meta[key.strip()] = value.strip()
    try:
        card = {
            "number": int(meta["id"]),
            "page": int(meta["page"]),
            "quote": json.loads(meta["quote"]),
            "created": meta["created"],
        }
    except (KeyError, ValueError):
        return None
    _, _, thought = body.partition("\n\n")
    card["thought"] = thought.strip()
    return card


def notes_path(pdf_path: Path, title: str) -> Path:
    """Where a PDF's notes are exported to: `<title>.notes.md` in its sidecar folder."""
    words = re.findall(r"[^\W_]+", title.lower())[:8]
    return pdf_path.with_suffix(".r4d") / f"{'-'.join(words)[:60].rstrip('-') or 'notes'}.notes.md"


def render_notes(title: str, author: str, notes: list[dict], exported: str) -> str:
    """The notes file: one document heading, then every note in reading order."""
    count = len(notes)
    lines = [f"# {title}", ""]
    if author:
        lines += [f"*{author}*", ""]
    lines += [f"{count} note{'' if count == 1 else 's'} · exported {exported}", ""]
    for index, note in enumerate(notes):
        lines += [f"## No. {note['number']} · p. {note['page']}", ""]
        lines += ["> " + line if line else ">" for line in note["quote"].split("\n")]
        lines += [""]
        if note["thought"]:
            lines += [note["thought"], ""]
        if index < count - 1:
            lines += ["---", ""]
    return "\n".join(lines).rstrip("\n") + "\n"
