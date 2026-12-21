"""`book.r4d/AGENTS.md`: the agent's memory of a document, a markdown sidecar beside
the PDF that the reader may edit freely.

    ## Document map                      what the document holds: written by the
                                         bootstrap job, from the file's outline and
                                         sampled pages; the agent may change it, key by key
    ## Reader profile & standing requirements
                                         the reader's own: no agent writes here
    ## Reading state                     where the reader got to: kept by the app
    ## Companion cards                   the notes and answers kept: kept by the app
    ## Open threads                      questions left open

The file is never rewritten whole by a job: the app creates it once from the template,
then each change replaces one section or one line of the map. What comes out of the
document (outline titles, page text) and out of the model is kept to the line it
belongs to: it cannot grow into a heading or into another section.
"""

import re
import threading
from collections.abc import Callable
from pathlib import Path

from . import sidecars

TEMPLATE_HEADING = "# AGENTS.md — "
NOTE = "> Agent memory for this document. Edit freely; the agent reads this on open."
UNMAPPED = "not mapped yet"
PROFILE_HINT = "- Wants: (yours to write; the agent never changes this section)"

# the lines of the document map, by the label they start with; the first two are the
# app's from the file, all are the agent's to replace; none reaches another section
MAP_KEYS = {
    "type": "Type",
    "structure": "Structure",
    "summary": "What the document does",
    "notation": "Notation",
    "hotspots": "Difficulty hotspots",
}
APP_SECTIONS = ("Reading state", "Companion cards")  # written by the app alone
AGENT_SECTIONS = ("Document map",)  # written by the agent, key by key


def agents_md_path(pdf_path: Path) -> Path:
    return pdf_path.with_suffix(".r4d") / "AGENTS.md"


# One writer at a time on any AGENTS.md: every change to the file is a read,
# transform, write-back of the whole text (one section or one map line at a time),
# and the writers run in different threads — the reader turns a page while a card
# is kept, the mapping agent edits while a thread opens. Without the lock, one
# writer's write-back would carry a text read before another's and erase it.
_FILE_LOCK = threading.Lock()


def _apply(path: Path, change: Callable[[str], str]) -> str | None:
    """`update` and `update_or_create` under a lock already held."""
    text = read(path)
    if text is None:
        return None
    written = change(text)
    if written != text:
        path.write_text(written, encoding="utf-8")
    return written


def update(path: Path, change: Callable[[str], str]) -> str | None:
    """The file's text with `change` applied, read and written back under the file's
    lock: no other update interleaves. None when there is no file."""
    with _FILE_LOCK:
        return _apply(path, change)


def update_or_create(path: Path, change: Callable[[str], str], create: Callable[[], str]) -> str:
    """`update`, writing the file from `create()` first when there is none — the
    check and the write are one step under the lock, so a first reader's save and
    the memory job cannot both create it, and the creation cannot erase an update."""
    with _FILE_LOCK:
        if read(path) is None:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(create(), encoding="utf-8")
        return _apply(path, change)


def read(path: Path) -> str | None:
    """The file's text; None when there is none."""
    try:
        return path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return None


def one_line(text: str, limit: int = 160) -> str:
    """A value from the document or the model, made one line that cannot open a section."""
    return re.sub(r"\s+", " ", text).strip()[:limit]


def _value_block(value: str, limit: int = 2500) -> list[str]:
    """A map value as the lines of its bullet: the first line as it is, the rest indented
    under it, and no line a heading."""
    lines = [line.rstrip() for line in value.strip().splitlines() if line.strip()]
    out: list[str] = []
    for line in lines:
        if re.match(r"#{1,6}\s", line):
            continue
        out.append(line)
        if sum(len(word) for word in out) > limit:
            break
    if not out:
        out = [UNMAPPED]
    return [out[0], *(f"  {line}" for line in out[1:])]


def render_template(title: str, author: str, page_count: int, outline: list[dict]) -> str:
    """The file as a document is first opened: what the file says of itself, and the
    rest waiting to be mapped."""
    by = f" · {one_line(author)}" if author else ""
    structure: list[str] = []
    for entry in outline:
        if entry["level"] == 1:
            structure.append(f"{one_line(entry['title'], 120)} (p. {entry['page']})")
        if len(structure) == 40:
            break
    if not structure:
        structure = [f"{page_count} pages, no outline in the file"]
    return "\n".join(
        [
            TEMPLATE_HEADING + one_line(title),
            NOTE,
            "",
            "## Document map",
            f"- Type: {one_line(title)}{by} · {page_count} pages",
            "- Structure:",
            *(f"  - {line}" for line in structure),
            *[f"- {label}: {UNMAPPED}" for key, label in MAP_KEYS.items() if key not in ("type", "structure")],
            "",
            "## Reader profile & standing requirements",
            PROFILE_HINT,
            "",
            "## Reading state",
            "- Last position: not started · sessions: 0 · cards saved: 0",
            "",
            "## Companion cards",
            "Nothing kept yet.",
            "",
            "## Open threads",
            "",
        ]
    )


def _section_span(text: str, heading: str) -> tuple[int, int] | None:
    """Where a `##` section's body starts and ends in `text` (the lines between its
    heading and the next `## ` heading); None when there is no such section."""
    match = re.search(rf"^## {re.escape(heading)}[ \t]*\n", text, flags=re.MULTILINE)
    if match is None:
        return None
    after = re.search(r"^## ", text[match.end() :], flags=re.MULTILINE)
    end = match.end() + after.start() if after else len(text)
    return match.end(), end


def _key_span(section: str, label: str) -> tuple[int, int] | None:
    """Where a map key's bullet starts and ends inside its section: from its `- Label:`
    line to the next top-level bullet, blank line or heading."""
    match = re.search(rf"^- {re.escape(label)}:", section, flags=re.MULTILINE)
    if match is None:
        return None
    after = re.search(r"^(?:- |## |\s*$)", section[match.start() + 1 :], flags=re.MULTILINE)
    end = match.start() + 1 + after.start() if after else len(section)
    return match.start(), end


def section(text: str, heading: str) -> str | None:
    """The body of `## heading` in `text`, as it reads; None when the file has no such section."""
    span = _section_span(text, heading)
    return None if span is None else text[span[0]:span[1]]


def replace_section(text: str, heading: str, body: str) -> str:
    """`text` with the body of `## heading` replaced by `body` (the heading kept);
    the section is appended at the end when the reader removed it."""
    span = _section_span(text, heading)
    if span is None:
        return text.rstrip("\n") + f"\n\n## {heading}\n{body.rstrip()}\n"
    start, end = span
    return f"{text[:start]}{body.rstrip()}\n\n{text[end:].lstrip(chr(10))}"


def replace_map_key(text: str, key: str, value: str) -> str:
    """`text` with the document map's `key` bullet replaced by `value`.

    ValueError when the key is not one of the map's, or the file has no such line
    (the reader may have removed it): then the file is left as it is."""
    if key not in MAP_KEYS:
        raise ValueError(f"'{key}' is not a line of the document map; the agent changes nothing else.")
    span = _section_span(text, "Document map")
    if span is None:
        raise ValueError("This file has no '## Document map' section.")
    start, end = span
    section = text[start:end]
    at = _key_span(section, MAP_KEYS[key])
    if at is None:
        raise ValueError(f"The document map has no '{MAP_KEYS[key]}' line to change.")
    block = "\n".join(_value_block(value))
    new = f"{section[:at[0]]}- {MAP_KEYS[key]}: {block}\n{section[at[1]:]}"
    return f"{text[:start]}{new}{text[end:]}"


def reading_state(page: int | None, sessions: int, cards: int) -> str:
    if page is None:
        return "- Last position: not started · sessions: 0 · cards saved: "
        + str(cards) + "\n"
    return f"- Last position: p. {page} · sessions: {sessions} · cards saved: {cards}\n"


def cards_table(notes: list[dict], answers: list[dict], connections: list[dict] = ()) -> str:
    """The companion cards section: one row per card, notes and answers alike, in
    reading order."""
    rows = []
    for note in notes:
        quote = one_line(note["quote"], 60) or "[figure]"
        kind = "figure" if note["figure"] else "equation" if note.get("math") else "note"
        rows.append(
            f"| {note['number']} | {note['page']} | {kind}"
            f" | {quote.replace('|', '/')} | {note['card']} |"
        )
    for answer in answers:
        question = one_line(answer["question"], 60).replace("|", "/")
        rows.append(f"| {answer['number']} | {answer['page']} | answer | {question} | {answer['card']} |")
    for item in connections:
        title = one_line(item["title"], 60).replace("|", "/")
        badge = " · DIFFERS" if item["differs"] else ""
        rows.append(
            f"| {item['number']} | {item['page']} | {sidecars.KINDS[item['category']].lower()}{badge} | {title} | {item['card']} |"
        )
    if not rows:
        return "Nothing kept yet.\n"
    rows.sort(key=lambda row: int(row.split("|")[1].strip()))
    head = "| # | Page | Kind | Of | File |\n|---|---|---|---|---|\n"
    return head + "\n".join(rows) + "\n"


def map_edits(path: Path, edits: dict) -> dict:
    """Several lines of the map in one go. A key that is not the map's, or a line the
    reader removed, is refused on its own and the rest is written; the result names
    the lines written and, for each refused key, why.

    The whole set is one update of the file, so the mapping agent's write-back
    cannot erase what the reader's app wrote between its read and its write."""
    result = {"ok": False, "lines": [], "refused": {}}

    def change(now: str) -> str:
        written = now
        for key, text in edits.items():
            try:
                written = replace_map_key(written, key, str(text))
                result["lines"].append(MAP_KEYS[key])
            except ValueError as exc:
                result["refused"][key] = str(exc)
        result["ok"] = bool(result["lines"])
        return written

    if update(path, change) is None:
        return {"error": "The document's AGENTS.md is gone; nothing was written."}
    return result


EDIT_DESCRIPTION = (
    "Writes lines of the document's map in AGENTS.md, and nothing else of the file:"
    " `edits` maps each line's key to its new text, all in one call. Keys: "
    + ", ".join(f"'{key}' ({label})" for key, label in MAP_KEYS.items())
    + ". Each text replaces that line."
)
EDIT_SCHEMA = {
    "type": "object",
    "properties": {
        "edits": {
            "type": "object",
            "description": "key -> the line's new text",
            "additionalProperties": {"type": "string"},
        }
    },
    "required": ["edits"],
    "additionalProperties": False,
}
