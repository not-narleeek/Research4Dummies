"""The proactive companion (P6): one discreet offer on a page the document's map
says is hard, or one the reader left a question open on.

Nothing here calls a model. What is offered comes from the document's `AGENTS.md`
(`Difficulty hotspots`, `Open threads`), so resting on a page costs nothing. An
offer is made only when the reader rests on such a page, and not more often than
`MIN_GAP` seconds per document, so a straight read is not interrupted.

`Open threads` is the one section of the file that this writes: a question the
reader typed, on the page they were on, kept until its answer is kept as a card.
"""

import re
import time
from pathlib import Path

from . import agents_md, config_store

MIN_GAP = 120  # seconds between two offers on one document, unless the reader set another
THREADS = 12  # open questions kept; the oldest give way
THREADS_HEADING = "Open threads"

# the last offer on a book: (when, page)
_offered: dict[str, tuple[float, int]] = {}

# `p. 8`, `p. 13 (…)`, `pp. 10, 19`, `pp. 36–53`: pages as the map writes them
PAGES = re.compile(r"p{1,2}\.\s*(\d+(?:\s*[–\-]\s*\d+)?(?:\s*,\s*\d+(?:\s*[–\-]\s*\d+)?)*)")
THREAD = re.compile(r"^- p\. (\d+): (.+)$")
MAX_SPAN = 400  # pages a range may cover: the document's whole appendix, not a typo


def pages_of(ref: str) -> set[int]:
    """The pages a page reference of the map names: `8`, `10, 19`, `36–53`."""
    out: set[int] = set()
    for part in re.split(r"\s*,\s*", ref):
        bounds = re.split(r"\s*[–\-]\s*", part)
        if len(bounds) == 1:
            out.add(int(bounds[0]))
        elif int(bounds[1]) - int(bounds[0]) <= MAX_SPAN:
            out.update(range(int(bounds[0]), int(bounds[1]) + 1))
    return out


def hotspots(text: str) -> list[tuple[set[int], str]]:
    """The map's `Difficulty hotspots`, entry by entry: the pages it names and why
    they are hard. An entry that names no page is not one."""
    body = agents_md.section(text, "Document map")
    if body is None:
        return []
    match = re.search(rf"^- {re.escape(agents_md.MAP_KEYS['hotspots'])}:", body, flags=re.MULTILINE)
    if match is None:
        return []
    end = re.search(r"^(?:- |## |\s*$)", body[match.start() + 1 :], flags=re.MULTILINE)
    bullet = body[match.end() : match.start() + 1 + end.start()] if end else body[match.end() :]
    out = []
    for line in bullet.splitlines():
        line = line.strip()
        if not line or line == agents_md.UNMAPPED:
            continue
        where = PAGES.match(line)
        if where is None:
            continue
        reason = line[where.end() :].lstrip(" :—-")
        out.append((pages_of(where.group(1)), reason or "a page the map marks as hard"))
    return out


def threads(text: str) -> list[tuple[int, str]]:
    """The questions left open: `(page, question)`, oldest first."""
    body = agents_md.section(text, THREADS_HEADING) or ""
    found = (THREAD.match(line) for line in body.splitlines())
    return [(int(m.group(1)), m.group(2)) for m in found if m]


def suggest(book: dict, page: int) -> dict | None:
    """The one offer for resting on `page` of `book`, or None: the page is not one
    the map knows, or an offer was made already on this document just now."""
    now = time.monotonic()
    gap = config_store.read_config().get("companion_gap", MIN_GAP)
    last = _offered.get(book["id"])
    if last and now - last[0] < gap:
        return None
    text = agents_md.read(agents_md.agents_md_path(Path(book["path"])))
    if text is None:
        return None
    offer = None
    for at, question in threads(text):
        if at == page:
            # the question again, as the reader put it
            offer = {"kind": "thread", "page": page, "text": question, "message": question}
            break
    if offer is None:
        # the narrowest entry naming the page: `p. 8` before `pp. 36–53`
        named = [(pages, reason) for pages, reason in hotspots(text) if page in pages]
        if named:
            narrowest = min(named, key=lambda entry: len(entry[0]))
            offer = {
                "kind": "hotspot",
                "page": page,
                "text": narrowest[1],
                "message": f"Explain page {page}: {narrowest[1].rstrip('.')}. Read the page first; "
                "the intuition before the detail.",
            }
    if offer is not None:
        _offered[book["id"]] = (now, page)
    return offer


def open_thread(book: dict, page: int, question: str) -> bool:
    """Keep a question the reader typed as an open thread; False when it is one
    already, is empty, or the document has no memory file.

    The check for one already there and the write are one update of the file: two
    questions arriving together cannot both pass the check."""
    path = agents_md.agents_md_path(Path(book["path"]))
    asked = agents_md.one_line(re.sub(r"@No\.\d+\s*", "", question), 300)
    added = False

    def change(text: str) -> str:
        nonlocal added
        lines = [line for line in (agents_md.section(text, THREADS_HEADING) or "").splitlines() if line.strip()]
        if not asked or f"- p. {page}: {asked}" in lines:
            return text
        added = True
        kept = [*lines[-(THREADS - 1) :], f"- p. {page}: {asked}"]
        return agents_md.replace_section(text, THREADS_HEADING, "\n".join(kept))

    return agents_md.update(path, change) is not None and added


def close_thread(book: dict, question: str) -> bool:
    """Drop the open thread of a question whose answer was kept; False when there is none."""
    path = agents_md.agents_md_path(Path(book["path"]))
    asked = agents_md.one_line(question, 300)
    removed = False

    def change(text: str) -> str:
        nonlocal removed
        lines = [line for line in (agents_md.section(text, THREADS_HEADING) or "").splitlines() if line.strip()]
        kept = [line for line in lines if not THREAD.match(line) or THREAD.match(line).group(2) != asked]
        if len(kept) == len(lines):
            return text
        removed = True
        return agents_md.replace_section(text, THREADS_HEADING, "\n".join(kept))

    return agents_md.update(path, change) is not None and removed
