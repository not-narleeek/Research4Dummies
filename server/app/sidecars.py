"""Note cards kept beside a PDF, in its sidecar folder:

    book.pdf
    book.r4d/cards/0001-first-words-of-the-quote.md    one card per saved highlight

A card is a user-editable document with a small front matter block. It is written
once when the passage is captured and read back field by field; string values are
JSON-encoded, which is also valid YAML, so quotes, colons and newlines survive.
A card is of one of two kinds: `capture`, a passage with the reader's thought, or
`qa`, an answer the agent gave to a question, hanging on the note it was about.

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


def _front_matter(fields: dict) -> list[str]:
    return ["---", *(f"{key}: {value}" for key, value in fields.items()), "---", ""]


def write_answer_card(
    path: Path,
    *,
    number: int,
    page: int,
    question: str,
    answer: str,
    created: str,
    trigger: int | None,
    motion: dict | None = None,
) -> None:
    """An answer as a card: its question, then the answer as the agent gave it. The
    equation-in-movement plot it showed is kept as its spec."""
    fields = {
        "id": number,
        "page": page,
        "kind": "qa",
        "question": json.dumps(question, ensure_ascii=False),
        "created": created,
    }
    if trigger is not None:
        fields["trigger"] = trigger
    if motion is not None:
        fields["motion"] = json.dumps(motion, ensure_ascii=False, separators=(",", ":"))
    path.write_text(
        "\n".join([*_front_matter(fields), answer.strip(), ""]), encoding="utf-8"
    )


def write_card(
    path: Path, *, number: int, page: int, quote: str, thought: str, created: str
) -> None:
    lines = [
        *_front_matter(
            {
                "id": number,
                "page": page,
                "kind": "capture",
                "quote": json.dumps(quote, ensure_ascii=False),
                "created": created,
            }
        ),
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
    if meta.get("kind") == "qa":
        return _read_answer(meta, body)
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


def _read_answer(meta: dict[str, str], body: str) -> dict | None:
    try:
        card = {
            "number": int(meta["id"]),
            "page": int(meta["page"]),
            "question": json.loads(meta["question"]),
            "created": meta["created"],
        }
    except (KeyError, ValueError):
        return None
    card["answer"] = body.strip()
    card["trigger"] = int(meta["trigger"]) if meta.get("trigger", "").isdigit() else None
    try:
        card["motion"] = json.loads(meta["motion"]) if meta.get("motion") else None
    except ValueError:
        card["motion"] = None
    return card


def notes_path(pdf_path: Path, title: str) -> Path:
    """Where a PDF's notes are exported to: `<title>.notes.md` in its sidecar folder."""
    words = re.findall(r"[^\W_]+", title.lower())[:8]
    return pdf_path.with_suffix(".r4d") / f"{'-'.join(words)[:60].rstrip('-') or 'notes'}.notes.md"


def render_notes(
    title: str, author: str, notes: list[dict], exported: str, answers: list[dict] = ()
) -> str:
    """The notes file: one document heading, then every note in reading order, each
    followed by the answers kept on it; answers kept on no note come last."""
    answers = list(answers)
    kept = [a for a in answers if a["note"] is not None]
    loose = [a for a in answers if a["note"] is None]
    tally = [f"{len(notes)} note{'' if len(notes) == 1 else 's'}"]
    if answers:
        tally.append(f"{len(answers)} answer{'' if len(answers) == 1 else 's'}")
    lines = [f"# {title}", ""]
    if author:
        lines += [f"*{author}*", ""]
    lines += [f"{' · '.join(tally)} · exported {exported}", ""]

    def answer_block(answer: dict, heading: str) -> list[str]:
        block = [f"### {heading}", "", answer["answer"], ""]
        if answer.get("motion"):  # the equation-in-movement plot, as its spec
            block += [
                "```r4d-motion",
                json.dumps(answer["motion"], ensure_ascii=False),
                "```",
                "",
            ]
        return block

    for index, note in enumerate(notes):
        lines += [f"## No. {note['number']} · p. {note['page']}", ""]
        lines += ["> " + line if line else ">" for line in note["quote"].split("\n")]
        lines += [""]
        if note["thought"]:
            lines += [note["thought"], ""]
        for answer in kept:
            if answer["note"] == note["number"]:
                lines += answer_block(answer, answer["question"])
        if index < len(notes) - 1:
            lines += ["---", ""]
    if loose:
        lines += ["## Answers", ""]
        for answer in loose:
            lines += answer_block(answer, f"p. {answer['page']} · {answer['question']}")
    return "\n".join(lines).rstrip("\n") + "\n"
