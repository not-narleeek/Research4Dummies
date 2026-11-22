"""AgentRuntime loop tests against a FakeProvider — no network."""

import json

import pytest

from app.reader_state import ReaderState
from app.runtime import AgentRuntime
from app.tools import default_registry


class FakeProvider:
    """Turn 1: tool_call get_reader_state; turn 2: text."""

    def __init__(self):
        self.turn = 0
        self.calls = []

    async def stream(self, messages, tools, system):
        self.calls.append(json.dumps(messages, default=str))
        self.turn += 1
        if self.turn == 1:
            yield {"type": "tool_call", "id": "tu_1", "name": "get_reader_state", "input": {}}
            yield {"type": "message_end", "stop_reason": "tool_use"}
        else:
            yield {"type": "text_delta", "text": "You are on page "}
            yield {"type": "text_delta", "text": "3"}
            yield {"type": "message_end", "stop_reason": "end_turn"}


@pytest.fixture
def pushed_state():
    state = ReaderState()
    state.set(
        {"page": 3, "page_count": 43, "zoom": 1.2, "mode": "single", "title": "Turing 1952"}
    )
    return state


@pytest.mark.anyio
async def test_runtime_loop(pushed_state):
    runtime = AgentRuntime(FakeProvider(), default_registry(pushed_state))
    events = [e async for e in runtime.run("where am I?")]

    types = [e["type"] for e in events]
    assert "tool_call" in types
    assert types.count("tool_call") == 1
    assert events[types.index("tool_call")]["name"] == "get_reader_state"

    tr = events[types.index("tool_result")]
    assert tr["name"] == "get_reader_state"
    assert tr["result"]["page"] == 3
    assert tr["result"]["title"] == "Turing 1952"

    assert events[-1] == {"type": "done", "stop_reason": "end_turn"}
    texts = [e["text"] for e in events if e["type"] == "text_delta"]
    assert "".join(texts) == "You are on page 3"


@pytest.mark.anyio
async def test_neutral_blocks_assembled(pushed_state):
    fake = FakeProvider()
    runtime = AgentRuntime(fake, default_registry(pushed_state))
    _ = [e async for e in runtime.run("hi")]

    second_call = json.loads(fake.calls[1])
    # assistant turn carries tool_use block
    assistant = second_call[1]
    assert assistant["role"] == "assistant"
    assert assistant["content"][0] == {
        "type": "tool_use", "id": "tu_1", "name": "get_reader_state", "input": {},
    }
    # user turn carries tool_result block with content
    results = second_call[2]
    assert results["role"] == "user"
    rb = results["content"][0]
    assert rb["type"] == "tool_result"
    assert rb["tool_use_id"] == "tu_1"
    assert "Turing 1952" in rb["content"]
