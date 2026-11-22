"""Agent chat endpoint (SSE)."""

import json

from fastapi import APIRouter
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from ..reader_state import reader_state
from ..runtime import AgentRuntime
from ..tools import default_registry
from .providers import get_active_connector

router = APIRouter(prefix="/api/agent")


class ChatIn(BaseModel):
    message: str


def sse_event(event: dict) -> str:
    return f"data: {json.dumps(event)}\n\n"


@router.post("/chat")
async def chat(body: ChatIn) -> StreamingResponse:
    connector = get_active_connector()

    async def gen():
        if connector is None:
            yield sse_event(
                {"type": "error", "message": "No provider connected. Connect one in Settings."}
            )
            yield sse_event({"type": "done", "stop_reason": "no_provider"})
            return
        runtime = AgentRuntime(connector, default_registry(reader_state))
        async for event in runtime.run(body.message):
            yield sse_event(event)

    return StreamingResponse(gen(), media_type="text/event-stream")
