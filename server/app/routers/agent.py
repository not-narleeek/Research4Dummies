"""Agent chat endpoint (SSE)."""

import json

from fastapi import APIRouter
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from .. import library
from ..reader_state import reader_state
from ..runtime import AgentRuntime, Conversation, message_with_notes
from ..secrets import KeychainUnavailable
from ..tools import default_registry
from . import providers

router = APIRouter(prefix="/api/agent")

# the single local session's conversation: in memory for the server's lifetime
conversation = Conversation()


class ChatIn(BaseModel):
    message: str
    notes: list[str] = []  # ids of the saved notes the message refers to as @No.n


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
        if connector is None:
            yield sse_event({"type": "error", "message": problem})
            yield sse_event({"type": "done", "stop_reason": "no_provider"})
            return
        # The notes the message refers to travel with it (reading cards stays off the event loop).
        notes = await run_in_threadpool(library.referenced_notes, body.notes)
        message = message_with_notes(body.message, notes) if body.notes else body.message
        runtime = AgentRuntime(connector, default_registry(reader_state), conversation)
        failed = False
        async for event in runtime.run(message):
            if event["type"] == "error":
                failed = True
                if event.get("code") == "auth_failed":
                    providers.mark_auth_failed()
            elif event["type"] == "done" and not failed:
                providers.clear_auth_failure()
            yield sse_event(event)

    return StreamingResponse(gen(), media_type="text/event-stream")


@router.post("/reset")
def reset() -> dict:
    """Forget the conversation: the next message starts a new one."""
    conversation.reset()
    return {"ok": True}
