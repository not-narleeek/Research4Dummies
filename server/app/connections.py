"""Connections of a passage (P7): what echoes it, how it is read, what shaped it
and what it went on to shape, shown by the agent and kept item by item as cards.

The agent shows them with the `show_connections` tool, as data: a definition and
four groups of items. An item's link may only be one a research tool found in the
same conversation (PLAN invariant 4: no link from the model's memory), and that is
checked here before anything is shown. A kept item is a card beside the PDF
(`kind: connection`) with its row in SQLite, like a kept answer.
"""

import json
import re
import uuid
from datetime import UTC, datetime
from pathlib import Path

from . import sidecars

CATEGORIES = ("echoes", "interpretations", "before", "after")

DEFINITIONS = {
    "echoes": "Echoes: who quotes or alludes to the passage",
    "interpretations": "Interpretations: how it is read, readings that differ marked DIFFERS",
    "before": "Before: what shaped it",
    "after": "After: what it went on to shape",
}

LIMITS = {"definition": 600, "title": 240, "authors": 160, "why": 500, "quote": 500, "url": 2000}
GROUP_LIMIT = 8

ITEM_SCHEMA = {
    "type": "object",
    "properties": {
        "title": {"type": "string", "description": "the paper's title, as the tool gave it"},
        "authors": {"type": "string", "description": "the authors, as the tool gave them"},
        "year": {"type": "integer"},
        "url": {"type": "string", "description": "exactly the url a research tool returned for it"},
        "why": {"type": "string", "description": "1-2 sentences: how it connects to the passage"},
        "quote": {"type": "string", "description": "a citing paper's sentence, from its contexts, when it has one"},
        "differs": {"type": "boolean", "description": "interpretations only: reads the passage against the grain"},
    },
    "required": ["title", "url", "why"],
}

SPEC_SCHEMA = {
    "type": "object",
    "properties": {
        "definition": {"type": "string", "description": "what the highlighted passage says, in two or three sentences"},
        "groups": {
            "type": "object",
            "properties": {name: {"type": "array", "maxItems": GROUP_LIMIT, "items": ITEM_SCHEMA} for name in CATEGORIES},
            "required": list(CATEGORIES),
        },
    },
    "required": ["definition", "groups"],
}

TOOL_DESCRIPTION = """Shows the reader the connections of the passage, in four groups.
`definition`: what the passage says, in plain words. Then `groups`:
- `echoes`: papers quoting or alluding to it. Take them from `citations_of`, whose items carry
  `contexts` (the citing sentences): put the sentence in `quote`.
- `interpretations`: how later papers read it. `differs: true` on a reading that disputes,
  dismisses or reverses it; say in `why` how.
- `before`: what shaped it: the paper's own references (`references_of`) or older work found
  with `search_research` and a `year_to`.
- `after`: what it went on to shape: later work, from `citations_of` or `search_research`
  with a `year_from`.
Each item: `title`, `authors`, `year`, `why` (1-2 sentences on the connection), and `url`
copied exactly from a tool's result: a link made up is refused. An empty group is an empty
list. Call it once with everything you found, then end your turn with one short paragraph
on what the groups show."""


def _text(item: dict, field: str, *, required: bool) -> str | None:
    value = item.get(field)
    if value is None or value == "":
        return None if required else ""
    if not isinstance(value, str):
        raise ValueError(f"'{field}' is not text.")  # noqa: TRY004 -- one error kind for a bad item
    return re.sub(r"\s+", " ", value).strip()[: LIMITS[field]]


def _item(item: dict, category: str) -> dict:
    """An item as it is shown and kept, or ValueError on why it cannot be."""
    if not isinstance(item, dict):
        raise ValueError("An item is not an object.")  # noqa: TRY004 -- one error kind for a bad item
    title = _text(item, "title", required=True)
    why = _text(item, "why", required=True)
    url = _text(item, "url", required=True)
    if not (title and why and url):
        raise ValueError("An item needs a title, a url and `why`.")
    if not re.match(r"https?://\S+$", url):
        raise ValueError(f"'{url[:60]}' is not an http(s) link.")
    year = item.get("year")
    if year is not None and (isinstance(year, bool) or not isinstance(year, int) or not 1000 <= year <= 3000):
        raise ValueError(f"'{year}' is not a year.")
    quote = _text(item, "quote", required=False)
    if category != "echoes":
        quote = ""  # only an echo is quoted
    return {
        "category": category,
        "title": title,
        "authors": _text(item, "authors", required=False) or "",
        "year": year,
        "url": url,
        "why": why,
        "quote": quote or "",
        "differs": bool(item.get("differs")) and category == "interpretations",
    }


def check_spec(spec: dict, found: frozenset[str] | None) -> tuple[str | None, dict | None]:
    """Why the connections cannot be shown, and else None with them as they will be
    shown: `(problem, clean)`. `found` are the links the research tools returned in
    this conversation; an item whose link is not among them is refused (None skips
    that check)."""
    if not isinstance(spec, dict):
        return "The connections are not an object.", None
    definition = _text(spec, "definition", required=True)
    if not definition:
        return "The connections need a `definition` of the passage.", None
    groups = spec.get("groups")
    if not isinstance(groups, dict):
        return "The connections need their four `groups`.", None
    clean: dict[str, list[dict]] = {}
    unknown = []
    for category in CATEGORIES:
        items = groups.get(category) or []
        if not isinstance(items, list):
            return f"`{category}` is not a list.", None
        try:
            clean[category] = [_item(item, category) for item in items[:GROUP_LIMIT]]
        except ValueError as exc:
            return f"In `{category}`: {exc}", None
        unknown += [item["url"] for item in clean[category] if found is not None and item["url"] not in found]
    if unknown:
        shown = ", ".join(url[:70] for url in unknown[:3])
        return (
            f"These links were not found by a research tool, so they cannot be shown: {shown}."
            " Search again and use the links a tool returns, or leave the items out."
        ), None
    if not any(clean.values()):
        return "The connections have no items: search before showing them.", None
    return None, {"definition": definition, "groups": clean}


def count(spec: dict) -> dict[str, int]:
    return {name: len(items) for name, items in spec["groups"].items()}


# ---- kept connections: a card each, indexed in SQLite ----


def add_connection(book: dict, note: dict | None, category: str, item: dict, page: int) -> dict:
    """Keep one connection as a card beside the PDF, hanging on the note it was found
    for; that note's page is its page, else the page given."""
    if category not in CATEGORIES:
        raise ValueError(f"'{category}' is not one of the four groups.")
    clean = _item(item, category)
    at = note["page"] if note else page
    cards = sidecars.cards_dir(Path(book["path"]))
    cards.mkdir(parents=True, exist_ok=True)
    number = sidecars.next_card_number(cards)
    created = datetime.now(UTC).isoformat()
    card_path = cards / f"{number:04d}-{sidecars.slug(clean['title'])}.md"
    fields = {
        "id": number,
        "page": at,
        "kind": "connection",
        "connection": json.dumps(clean, ensure_ascii=False, separators=(',', ':')),
        "created": created,
    }
    if note:
        fields["trigger"] = note["number"]
    card_path.write_text("\n".join([*sidecars._front_matter(fields)]), encoding="utf-8")
    connection_id = uuid.uuid4().hex
    from . import library

    with library._db() as con:
        con.execute(
            "INSERT INTO connections (id, book_id, page, card, created_at, note_id)"
            " VALUES (?, ?, ?, ?, ?, ?)",
            (connection_id, book["id"], at, str(card_path), created, note["id"] if note else None),
        )
    library.refresh_cards(book)
    return {
        "id": connection_id,
        "number": number,
        "page": at,
        "note": note["number"] if note else None,
        **clean,
        "card": f"cards/{card_path.name}",
        "created_at": created,
    }




def list_connections(book: dict) -> list[dict]:
    """The connections kept in a book, each with the number of the note it hangs on, or None."""
    from . import library

    with library._db() as con:
        rows = con.execute(
            "SELECT * FROM connections WHERE book_id = ? ORDER BY page, created_at", (book["id"],)
        ).fetchall()
        notes = {
            row["id"]: row["card"]
            for row in con.execute(
                "SELECT id, card FROM highlights WHERE book_id = ?", (book["id"],)
            ).fetchall()
        }
    out = []
    for row in rows:
        card = sidecars.read_card(Path(row["card"]))
        if card is None or card.get("connection") is None:  # gone by hand
            continue
        note_card = sidecars.read_card(Path(notes[row["note_id"]])) if row["note_id"] in notes else None
        out.append(
            {
                "id": row["id"],
                "number": card["number"],
                "page": card["page"],
                "note": note_card["number"] if note_card else None,
                **card["connection"],
                "card": f"cards/{Path(row['card']).name}",
                "created_at": row["created_at"],
            }
        )
    return out


def remove_connection(connection_id: str) -> bool:
    """Forget a kept connection and delete its card; False when it is unknown."""
    from . import library

    with library._db() as con:
        row = con.execute("SELECT card, book_id FROM connections WHERE id = ?", (connection_id,)).fetchone()
        if row is None:
            return False
        con.execute("DELETE FROM connections WHERE id = ?", (connection_id,))
    Path(row["card"]).unlink(missing_ok=True)
    if book := library.get_book(row["book_id"]):
        library.refresh_cards(book)
    return True
