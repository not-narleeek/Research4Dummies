"""The first-open job that gives a document its `AGENTS.md`.

It never keeps the reader waiting: the file is written at once from what the PDF says
of itself (title, outline), and what needs understanding (what the document does, its
notation, where it gets hard) is then mapped by the connected agent from a sample of
pages, never the whole document. The job runs in the background, shows its step, can
be cancelled, and is given up after `TIMEOUT` seconds with the outline kept.
"""

import asyncio
import logging
import time
from pathlib import Path

from . import agents_md, library, pdfs
from .runtime import AgentRuntime, Conversation
from .tools import ToolRegistry

log = logging.getLogger(__name__)

SAMPLE_PAGES = 8  # pages the agent is shown: the first, the sections' first, then spread
SAMPLE_CHARS = 2200  # of each sampled page's text
TIMEOUT = 90  # seconds the agent has; the outline is kept past it

MEMORY_GUIDE = Path(__file__).with_name("memory-guide.md").read_text()

# the job of each book being mapped or mapped last: what the reader is shown
_jobs: dict[str, dict] = {}
_tasks: dict[str, asyncio.Task] = {}


def status(book_id: str) -> dict | None:
    job = _jobs.get(book_id)
    return dict(job) if job else None


def sample_pages(outline: list[dict], page_count: int, count: int = SAMPLE_PAGES) -> list[int]:
    """The pages to show the agent: the first, then where each top-level section starts,
    then pages spread evenly, up to `count`, in reading order."""
    if page_count <= count:
        return list(range(1, page_count + 1))
    # evenly spread over the document, the first and the last page among them
    spread = {1 + (page_count - 1) * k // (count - 1) for k in range(count)}
    wanted = sorted(spread | {entry["page"] for entry in outline if entry["level"] == 1})
    if len(wanted) <= count:
        return wanted
    # too many for the sample: the section starts and the first page stay, the rest is thinned
    starts = {1} | {entry["page"] for entry in outline if entry["level"] == 1}
    kept = sorted(starts & set(wanted))
    rest = [page for page in wanted if page not in starts]
    room = max(count - len(kept), 0)
    if room == 0:
        return kept[:count]
    take = {rest[round(i * (len(rest) - 1) / (room - 1))] for i in range(room)} if room > 1 else {rest[0]}
    return sorted(set(kept) | take)


def sample_text(path: Path, pages: list[int]) -> str:
    """The sampled pages' text, as the layout reads it: passages and the labels of figures."""
    parts = []
    for number in pages:
        blocks = pdfs.cached_page_blocks(path, number)
        if blocks is None:
            continue
        lines = []
        for block in blocks["blocks"]:
            text = block["text"].strip()
            if text:
                lines.append(f"[figure: {text}]" if block["kind"] == "figure" else text)
        page_text = "\n".join(lines)[:SAMPLE_CHARS]
        if page_text:
            parts.append(f"### p. {number}\n{page_text}")
    return "\n\n".join(parts)


def _registry(path: Path) -> ToolRegistry:
    """The one thing the mapping agent may do: write a line of the document map."""

    def edit_agents_md(edits: dict) -> dict:
        return agents_md.map_edits(path, edits)

    registry = ToolRegistry()
    registry.register(
        "edit_agents_md", agents_md.EDIT_DESCRIPTION, agents_md.EDIT_SCHEMA, edit_agents_md
    )
    return registry


def _message(book: dict, outline: list[dict], pages: list[int], sample: str) -> str:
    listed = "\n".join(
        f"{'  ' * (entry['level'] - 1)}- {entry['title']} (p. {entry['page']})" for entry in outline
    ) or "(the file has no outline)"
    return (
        f'Map "{book["title"]}"' + (f" by {book['author']}" if book["author"] else "")
        + f", {book['page_count']} pages.\n\nIts outline:\n{listed}\n\n"
        + f"The text of {len(pages)} sampled pages ({', '.join(f'p. {n}' for n in pages)}), "
        "extracted from the PDF, so equations come out mangled:\n\n"
        + sample
    )


def start(book: dict, connector, problem: str = "") -> dict:
    """Map a document in the background: write its AGENTS.md from the file's own facts
    at once, then let the agent fill in the rest. `problem` says why there is no agent,
    when there is none. Returns the job as the reader sees it."""
    book_id = book["id"]
    path = agents_md.agents_md_path(Path(book["path"]))
    job = {
        "status": "running",
        "step": "Reading the file's outline",
        "detail": "",
        "started_at": time.time(),
        "finished_at": None,
    }
    _jobs[book_id] = job
    _tasks[book_id] = asyncio.create_task(_run(job, book, path, connector, problem))
    return dict(job)


def cancel(book_id: str) -> bool:
    """Stop the job of a book; False when none runs. What was written stays."""
    task = _tasks.get(book_id)
    if task is None or task.done():
        return False
    task.cancel()
    return True


async def _run(job: dict, book: dict, path: Path, connector, problem: str = "") -> None:
    def say(step: str, **fields) -> None:
        job.update(step=step, **fields)

    def finish(status: str, detail: str) -> None:
        job.update(
            status=status, step={"done": "Done", "failed": "Failed", "cancelled": "Stopped"}[status],
            detail=detail, finished_at=time.time(),
        )

    pdf = Path(book["path"])
    began = time.time()
    edits: list[str] = []
    try:
        outline = pdfs.outline(pdf)
        if agents_md.read(path) is None:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(
                agents_md.render_template(book["title"], book["author"], book["page_count"], outline),
                encoding="utf-8",
            )
        # the app's own sections say where the reader is, from the library
        library.refresh_reading_state(book["id"])
        library.refresh_cards(book)
        if connector is None:
            finish(
                "done",
                problem or "No agent is connected: the map holds what the file says of"
                " itself. Connect one in Settings and map it again.",
            )
            return

        say("Sampling the pages")
        pages = sample_pages(outline, book["page_count"])
        sample = await asyncio.to_thread(sample_text, pdf, pages)
        message = _message(book, outline, pages, sample)
        say("Mapping the document with the agent")
        runtime = AgentRuntime(connector, _registry(path), Conversation(), system=MEMORY_GUIDE)

        async def exchange() -> None:
            async for event in runtime.run(message):
                if event["type"] == "tool_call" and event["name"] == "edit_agents_md":
                    keys = list(event["input"].get("edits", {}))
                    say("Writing " + (", ".join(agents_md.MAP_KEYS.get(k, k) for k in keys) or "the map"))
                elif (
                    event["type"] == "tool_result"
                    and event["name"] == "edit_agents_md"
                    and isinstance(event["result"], dict)
                    and event["result"].get("ok")
                ):
                    edits.extend(line for line in event["result"]["lines"] if line not in edits)

        try:
            await asyncio.wait_for(exchange(), TIMEOUT)
        except TimeoutError:
            finish("failed", f"The agent did not finish in {TIMEOUT} s; the outline is kept. Map it again to go on.")
            return
        except Exception as exc:  # the provider refused, or the network dropped
            log.exception("mapping job failed")
            finish("failed", str(exc)[:300])
            return
        took = time.time() - began
        if edits:
            finish("done", f"Mapped in {took:.0f} s: " + ", ".join(edits) + ".")
        else:
            finish("done", f"The agent wrote nothing into the map ({took:.0f} s); the outline is kept.")
    except asyncio.CancelledError:
        finish("cancelled", "Stopped; what was written is kept.")
    except Exception as exc:  # the file itself could not be read
        log.exception("mapping job failed")
        finish("failed", f"The document could not be read: {exc}"[:300])
    finally:
        _tasks.pop(book["id"], None)
