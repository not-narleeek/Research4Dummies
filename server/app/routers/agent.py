"""Agent chat endpoint (SSE)."""

import json
import logging

from fastapi import APIRouter, HTTPException
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from .. import companion, config_store, library, motion
from ..reader_state import reader_state
from ..runtime import (
    AgentRuntime,
    Conversation,
    image_block,
    message_with_notes,
    system_guide,
)
from ..secrets import KeychainUnavailable
from ..tools import default_registry
from . import providers

log = logging.getLogger(__name__)

router = APIRouter(prefix="/api/agent")

# the conversation of each open book, in memory for the server's lifetime: one book's
# talk does not leak into another's, and none of it is kept past a restart
conversations: dict[str, Conversation] = {}


def conversation_of(book_id: str | None) -> Conversation:
    return conversations.setdefault(book_id or "", Conversation())


class ChatIn(BaseModel):
    message: str
    notes: list[str] = []  # ids of the saved notes the message refers to as @No.n
    book: str | None = None  # the open book, whose pages the agent can read
    thread: bool = False  # the reader typed the question: it is left as an open thread


class ResetIn(BaseModel):
    book: str | None = None


class AnswerIn(BaseModel):
    book: str  # the open book: the answer is kept beside its PDF
    question: str
    answer: str
    notes: list[str] = []  # the notes the question referred to; its page and passage are the first's
    motion: dict | None = None  # the equation-in-movement plot the answer showed, as its spec
    artifact: str | None = None  # what the app asked for: explain | visualize | connections | ask; None: the reader's own question


def sse_event(event: dict) -> str:
    return f"data: {json.dumps(event)}\n\n"


@router.post("/chat")
async def chat(body: ChatIn) -> StreamingResponse:
    async def gen():
        # reading the keychain (and an OAuth refresh) can block: keep it off the event loop
        try:
            connector = await run_in_threadpool(providers.get_active_connector)
            problem = "No provider connected. Connect one in Settings." if connector is None else ""
        except (KeychainUnavailable, providers.ProviderError) as exc:
            connector, problem = None, str(exc)
        except Exception as exc:  # the keychain gave something no code path expected
            log.exception("agent chat: the provider could not be read")
            connector, problem = None, f"The agent in use could not be read: {exc}"
        book = library.get_book(body.book) if body.book else None
        if connector is None:
            yield sse_event({"type": "error", "message": problem})
            yield sse_event({"type": "done", "stop_reason": "no_provider"})
            return
        # The notes the message refers to travel with it (reading cards stays off the event loop).
        # The figures of the referred notes are cropped from their pages for the model to see.
        notes = await run_in_threadpool(library.referenced_notes, body.notes)
        if body.thread and book:
            await run_in_threadpool(companion.open_thread, book, reader_state.get().get("page") or 1, body.message)
        images, uncaptured = await run_in_threadpool(figures, notes)
        message = message_with_notes(body.message, notes, uncaptured) if body.notes else body.message
        conversation = conversation_of(body.book)
        if conversation.busy():
            # a second question while the first is still being answered: the one
            # conversation cannot hold both (its messages would interleave)
            yield sse_event({
                "type": "error",
                "code": "busy",
                "message": "The agent is still answering your last question. Wait for it, then ask.",
            })
            yield sse_event({"type": "done", "stop_reason": "busy"})
            return
        runtime = AgentRuntime(
            connector,
            default_registry(reader_state, book),
            conversation,
            system=system_guide(config_store.read_config().get("explain_style", "")),
        )
        failed = False
        try:
            async for event in runtime.run(message, images):
                if event["type"] == "error":
                    failed = True
                    if event.get("code") == "auth_failed":
                        providers.mark_auth_failed()
                elif event["type"] == "done" and not failed:
                    providers.clear_auth_failure()
                yield sse_event(event)
        except Exception:
            # a generator cut off by a disconnect is normal; anything else must reach
            # the reader as an event, not as a stream that ends without a word
            log.exception("agent chat: the stream failed")
            yield sse_event({"type": "error", "message": "The answer could not be completed. Try again."})
            yield sse_event({"type": "done", "stop_reason": "error"})

    return StreamingResponse(gen(), media_type="text/event-stream")


def figures(notes: list[dict]) -> tuple[list[dict], frozenset[str]]:
    """The figures and equations the referred notes captured, as image blocks cropped
    from their pages, and the ids of those whose image could not be made. A message
    with neither sends no image: a model with no vision is not sent one."""
    images = []
    uncaptured = set()
    for note in notes:
        if not (note["figure"] or note.get("math")):
            continue
        png = library.note_crop(note)
        if png is None:
            uncaptured.add(note["id"])
        else:
            images.append(image_block(png))
    return images, frozenset(uncaptured)


@router.post("/reset")
def reset(body: ResetIn) -> dict:
    """Forget a book's conversation: the next message starts a new one."""
    conversation_of(body.book).reset()
    return {"ok": True}


@router.post("/answers", status_code=201)
def save_answer(body: AnswerIn) -> dict:
    """Keep an answer as a card: beside the PDF of the book its notes are from, on the
    page of the first note it refers to (else the page the reader is on)."""
    book = library.get_book(body.book)
    if book is None:
        raise HTTPException(404, f"Unknown book: {body.book}")
    if not body.question.strip() or not body.answer.strip():
        raise HTTPException(422, "An answer is kept with its question; both are empty.")
    if body.artifact not in (None, "explain", "visualize", "connections", "ask"):
        raise HTTPException(422, "An artifact is one of: explain, visualize, connections, ask.")
    # kept: the question is answered, and is no longer an open thread
    companion.close_thread(book, body.question)
    try:
        problem = motion.check_spec(body.motion) if body.motion is not None else None
        if problem:
            raise HTTPException(422, problem)
        return library.add_answer(
            book, library.referenced_notes(body.notes), body.question, body.answer,
            reader_state.get().get("page") or 1, body.motion, body.artifact,
        )
    except OSError as exc:
        raise HTTPException(500, f"The answer could not be written beside the PDF: {exc}") from exc


@router.delete("/answers/{answer_id}", status_code=204)
def remove_answer(answer_id: str) -> None:
    if not library.remove_answer(answer_id):
        raise HTTPException(404, f"Unknown answer: {answer_id}")
