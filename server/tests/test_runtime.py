"""AgentRuntime loop, conversation memory and failure handling — no network."""

import json

import pytest

from app.reader_state import ReaderState
from app.runtime import (
    AUTH_FAILED_MESSAGE,
    AgentRuntime,
    Conversation,
    assistant_message,
    user_message,
)
from app.tools import default_registry


class FakeProvider:
    """Turn 1: tool_call get_reader_state; later turns: text."""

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


class ScriptedProvider:
    """Plays one list of events per provider call (the last one repeats); an
    Exception item is raised."""

    def __init__(self, *turns):
        self.turns = turns
        self.calls = []

    async def stream(self, messages, tools, system):
        self.calls.append([dict(m) for m in messages])
        for item in self.turns[min(len(self.calls), len(self.turns)) - 1]:
            if isinstance(item, Exception):
                raise item
            yield item


TOOL_CALL = {"type": "tool_call", "id": "tu_1", "name": "get_reader_state", "input": {}}
TOOL_END = {"type": "message_end", "stop_reason": "tool_use"}
END = {"type": "message_end", "stop_reason": "end_turn"}
ANSWER = [{"type": "text_delta", "text": "Page 3."}, END]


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


@pytest.mark.anyio
async def test_finished_exchanges_are_remembered(pushed_state):
    provider = ScriptedProvider([TOOL_CALL, TOOL_END], ANSWER)
    conversation = Conversation()
    runtime = AgentRuntime(provider, default_registry(pushed_state), conversation)
    _ = [e async for e in runtime.run("one")]
    _ = [e async for e in runtime.run("two")]

    assert conversation.messages == [
        user_message("one"),
        {
            "role": "assistant",
            "content": [
                {"type": "tool_use", "id": "tu_1", "name": "get_reader_state", "input": {}}
            ],
        },
        {
            "role": "user",
            "content": [
                {
                    "type": "tool_result",
                    "tool_use_id": "tu_1",
                    "content": repr(
                        {
                            "page": 3,
                            "page_count": 43,
                            "zoom": 1.2,
                            "mode": "single",
                            "title": "Turing 1952",
                        }
                    ),
                }
            ],
        },
        assistant_message("Page 3."),
        user_message("two"),
        assistant_message("Page 3."),
    ]
    # the second exchange was sent with the whole first one in front of it
    sent = provider.calls[2]
    assert sent[0] == user_message("one")
    assert sent[3] == assistant_message("Page 3.")
    assert sent[4] == user_message("two")


@pytest.mark.anyio
async def test_a_failed_exchange_is_not_remembered(pushed_state):
    provider = ScriptedProvider([RuntimeError("boom")], ANSWER)
    conversation = Conversation()
    runtime = AgentRuntime(provider, default_registry(pushed_state), conversation)
    events = [e async for e in runtime.run("one")]
    assert events[-2]["type"] == "error"
    assert conversation.messages == []

    _ = [e async for e in runtime.run("two")]
    assert provider.calls[1] == [user_message("two")]


@pytest.mark.anyio
async def test_an_unfinished_exchange_is_not_remembered(pushed_state):
    provider = ScriptedProvider([TOOL_CALL, TOOL_END])
    conversation = Conversation()
    events = [e async for e in AgentRuntime(provider, default_registry(pushed_state), conversation).run("one")]
    assert events[-1] == {"type": "done", "stop_reason": "max_iterations"}
    assert conversation.messages == []


@pytest.mark.anyio
async def test_an_empty_answer_is_not_remembered(pushed_state):
    provider = ScriptedProvider([END])
    conversation = Conversation()
    _ = [e async for e in AgentRuntime(provider, default_registry(pushed_state), conversation).run("one")]
    assert conversation.messages == []


@pytest.mark.anyio
async def test_rejected_credentials_are_reported_as_such(pushed_state):
    class Rejected(Exception):
        status_code = 401

    runtime = AgentRuntime(ScriptedProvider([Rejected("401")]), default_registry(pushed_state))
    events = [e async for e in runtime.run("one")]
    assert events == [
        {"type": "error", "code": "auth_failed", "message": AUTH_FAILED_MESSAGE},
        {"type": "done", "stop_reason": "error"},
    ]


@pytest.mark.anyio
async def test_history_drops_whole_exchanges_only(pushed_state):
    conversation = Conversation(max_messages=5)
    provider = ScriptedProvider([TOOL_CALL, TOOL_END], ANSWER)
    runtime = AgentRuntime(provider, default_registry(pushed_state), conversation)
    for message in ("one", "two"):
        _ = [e async for e in runtime.run(message)]

    # six messages do not fit under a cap of five: the oldest exchange went, whole,
    # and the second one was still sent with the first one in front of it
    assert provider.calls[2][0] == user_message("one")
    assert conversation.messages == [user_message("two"), assistant_message("Page 3.")]


def test_reset_empties_the_conversation():
    conversation = Conversation()
    conversation.messages.append(user_message("one"))
    conversation.reset()
    assert conversation.messages == []
