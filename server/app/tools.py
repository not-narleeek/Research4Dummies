"""Tool registry: what the agent can do in the app. Each tool is a name, what it
is for, its input schema and the coroutine that runs it."""

import inspect
from collections.abc import Callable
from functools import partial
from pathlib import Path
from typing import Any

import pymupdf
from fastapi.concurrency import run_in_threadpool

from . import agents_md, motion, pdfs
from .runtime import image_block


class ToolRegistry:
    def __init__(self) -> None:
        self._tools: dict[str, dict] = {}
        # figures the tools of the exchange just read, as image blocks for the model:
        # the runtime sends them after the tools' results (a result itself is text)
        self.images: list[dict] = []

    def register(self, name: str, description: str, input_schema: dict, fn: Callable) -> None:
        self._tools[name] = {
            "name": name,
            "description": description,
            "input_schema": input_schema,
            "fn": fn,
        }

    def specs(self) -> list[dict]:
        return [
            {"name": t["name"], "description": t["description"], "input_schema": t["input_schema"]}
            for t in self._tools.values()
        ]

    async def execute(self, name: str, input: dict[str, Any]) -> Any:
        if name not in self._tools:
            return {"error": f"Unknown tool: {name}"}
        fn = self._tools[name]["fn"]
        call = partial(fn, **input)
        # the tools read files: that stays off the event loop
        if inspect.iscoroutinefunction(fn):
            return await call()
        return await run_in_threadpool(call)


SEARCH_PAGES = 400  # a search reads at most this many pages, from the first
SEARCH_RESULTS = 20


def _document_map(path: Path) -> dict:
    """The document's outline, and when it has none worth the name, the first line of
    each page, which on most papers names its section."""
    first_lines = None
    count = None
    try:
        with pymupdf.open(path) as doc:
            count = doc.page_count
            outline = pdfs.outline(path)
            if len(outline) < 3:
                first_lines = [page.get_text().strip().split("\n", 1)[0][:100] for page in doc]
    except (RuntimeError, OSError, ValueError):
        return {"error": "The document cannot be read."}
    return {"page_count": count, "outline": outline, "first_lines": first_lines}


def search_document(path: Path, query: str) -> list[dict]:
    """Pages and passages where `query` occurs, in reading order."""
    query = query.strip()
    if not query:
        return []
    found: list[dict] = []
    seen: set[tuple[int, str]] = set()
    try:
        with pymupdf.open(path) as doc:
            for number, page in enumerate(doc, start=1):
                if number > SEARCH_PAGES or len(found) >= SEARCH_RESULTS:
                    break
                try:
                    hits = page.search_for(query)
                except (RuntimeError, ValueError):  # a query PyMuPDF cannot parse
                    return []
                if not hits:
                    continue
                blocks = pdfs.cached_page_blocks(path, number)
                for hit in hits:
                    center = pymupdf.Point((hit.x0 + hit.x1) / 2, (hit.y0 + hit.y1) / 2)
                    for block in (blocks or {}).get("blocks", []):
                        x, y, w, h = block["bbox"]
                        if x <= center.x <= x + w and y <= center.y <= y + h:
                            key = (number, block["text"])
                            if key not in seen:
                                seen.add(key)
                                found.append({"page": number, "text": block["text"][:400]})
                            break
    except (RuntimeError, OSError, ValueError):
        return found
    return found[:SEARCH_RESULTS]


def document_registry(reader_state, book: dict) -> ToolRegistry:
    """The agent's tools while a book is open: the reader's state and the book itself."""
    registry = ToolRegistry()
    path = Path(book["path"])

    async def get_reader_state() -> dict:
        return reader_state.get()

    def read_page(page: int, see_figures: bool = False) -> dict:
        """One page's text, and with `see_figures` its figures as images."""
        blocks = pdfs.cached_page_blocks(path, page)
        if blocks is None:
            return {"error": f"Page {page} cannot be read (this book has {book['page_count']} pages)."}
        out = {
            "page": page,
            "text": [
                {"kind": "figure" if b["kind"] == "figure" else "text", "text": b["text"]}
                for b in blocks["blocks"]
            ],
        }
        if see_figures:
            out["figures"] = 0
            for block in blocks["blocks"]:
                if block["kind"] != "figure":
                    continue
                png = pdfs.crop_region(path, page, tuple(block["bbox"]))
                if png is not None:
                    out["figures"] += 1
                    registry.images.append(image_block(png))
        return out

    def get_document_map() -> dict:
        return _document_map(path)

    def search(query: str) -> dict:
        return {"query": query, "results": search_document(path, query)}

    def read_agents_md() -> dict:
        """The document's memory as it reads now; what "where was I" is answered from."""
        text = agents_md.read(agents_md.agents_md_path(path))
        return {"text": text} if text is not None else {"error": "This document has no AGENTS.md yet."}

    def edit_agents_md(edits: dict) -> dict:
        return agents_md.map_edits(agents_md.agents_md_path(path), edits)

    def show_equation_motion(**spec) -> dict:
        """The plot's spec as the agent wrote it, checked: a flaw goes back as the result."""
        problem = motion.check_spec(spec)
        return {"ok": True} if problem is None else {"error": problem}

    registry.register(
        "get_reader_state",
        "Returns the reader's current state: page, page_count, zoom, mode, title.",
        {"type": "object", "properties": {}, "required": []},
        get_reader_state,
    )
    registry.register(
        "read_page",
        "Reads one page of the open document: its passages and figures in reading order"
        " (as text, extracted; equations come out mangled). With see_figures, the page's"
        " figures (graphs, tables, diagrams) are also sent as images. Call it when the"
        " answer depends on what a page says; the page the reader is on comes from"
        " get_reader_state.",
        {
            "type": "object",
            "properties": {
                "page": {"type": "integer", "description": "1-based page number"},
                "see_figures": {"type": "boolean", "description": "default false"},
            },
            "required": ["page"],
        },
        read_page,
    )
    registry.register(
        "get_document_map",
        "The open document's outline (sections with their pages); for a document without"
        " one, the first line of each page.",
        {"type": "object", "properties": {}, "required": []},
        get_document_map,
    )
    registry.register(
        "search_document",
        "Finds where a word or phrase occurs in the open document: pages and the passage"
        " around each hit.",
        {
            "type": "object",
            "properties": {"query": {"type": "string"}},
            "required": ["query"],
        },
        search,
    )
    registry.register(
        "show_equation_motion", motion.TOOL_DESCRIPTION, motion.SPEC_SCHEMA, show_equation_motion
    )
    registry.register(
        "read_agents_md",
        "The document's memory, AGENTS.md: what the document does, its structure and"
        " notation, where it gets hard, and where the reader got to (page, sessions,"
        " cards). Read it first for 'where was I', 'what does this paper do', 'what do"
        " these symbols mean': it answers without reading any page. It is the reader's"
        " file too: what they wrote of themselves in it is theirs.",
        {"type": "object", "properties": {}, "required": []},
        read_agents_md,
    )
    registry.register(
        "edit_agents_md",
        agents_md.EDIT_DESCRIPTION,
        agents_md.EDIT_SCHEMA,
        edit_agents_md,
    )
    return registry


def default_registry(reader_state, book: dict | None = None) -> ToolRegistry:
    """The agent's tools: always the reader's state; the open document when there is one."""
    if book is None:
        registry = ToolRegistry()

        async def get_reader_state() -> dict:
            return reader_state.get()

        registry.register(
            "get_reader_state",
            "Returns the reader's current state: page, page_count, zoom, mode, title.",
            {"type": "object", "properties": {}, "required": []},
            get_reader_state,
        )
        return registry
    return document_registry(reader_state, book)
