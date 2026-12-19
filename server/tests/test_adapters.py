"""Neutral -> provider message conversion and stream parsing. No network."""

from types import SimpleNamespace

import pytest

from app.providers.adapters import (
    AnthropicConnector,
    OpenAICompatConnector,
    to_anthropic_messages,
    to_openai_messages,
)
from app.runtime import assistant_message, user_message

TOOL_USE = {"type": "tool_use", "id": "c1", "name": "get_reader_state", "input": {}}
TOOL_RESULT = {"type": "tool_result", "tool_use_id": "c1", "content": "{'page': 3}"}


def neutral_history():
    return [
        user_message("where am I?"),
        {"role": "assistant", "content": [TOOL_USE]},
        {"role": "user", "content": [TOOL_RESULT]},
        assistant_message("Page 3."),
        user_message("and the zoom?"),
    ]


def test_anthropic_keeps_every_block():
    assert to_anthropic_messages(neutral_history()) == [
        {"role": "user", "content": [{"type": "text", "text": "where am I?"}]},
        {
            "role": "assistant",
            "content": [
                {"type": "tool_use", "id": "c1", "name": "get_reader_state", "input": {}}
            ],
        },
        {
            "role": "user",
            "content": [{"type": "tool_result", "tool_use_id": "c1", "content": "{'page': 3}"}],
        },
        {"role": "assistant", "content": [{"type": "text", "text": "Page 3."}]},
        {"role": "user", "content": [{"type": "text", "text": "and the zoom?"}]},
    ]


def test_openai_assistant_text_is_a_string_and_tool_turns_are_split():
    assert to_openai_messages("be brief", neutral_history()) == [
        {"role": "system", "content": "be brief"},
        {"role": "user", "content": [{"type": "text", "text": "where am I?"}]},
        {
            "role": "assistant",
            "content": None,
            "tool_calls": [
                {
                    "id": "c1",
                    "type": "function",
                    "function": {"name": "get_reader_state", "arguments": "{}"},
                }
            ],
        },
        {"role": "tool", "tool_call_id": "c1", "content": "{'page': 3}"},
        {"role": "assistant", "content": "Page 3."},
        {"role": "user", "content": [{"type": "text", "text": "and the zoom?"}]},
    ]


class Items:
    """Async iterator over ready-made chunks or events."""

    def __init__(self, items) -> None:
        self.items = list(items)

    def __aiter__(self):
        return self

    async def __anext__(self):
        if not self.items:
            raise StopAsyncIteration
        return self.items.pop(0)


class Stream(Items):
    """What the Anthropic SDK's `messages.stream(...)` hands back."""

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False


def openai_chunk(delta, finish=None):
    delta = {"content": None, "tool_calls": None, **delta}
    return SimpleNamespace(
        choices=[SimpleNamespace(delta=SimpleNamespace(**delta), finish_reason=finish)]
    )


def tool_call_part(arguments, id=None, name=None):
    return SimpleNamespace(
        index=0, id=id, function=SimpleNamespace(name=name, arguments=arguments)
    )


@pytest.mark.anyio
async def test_openai_stream_becomes_neutral_events(monkeypatch):
    connector = OpenAICompatConnector(base_url="http://local/v1", api_key="k", model="m")

    async def create(**params):
        return Items(
            [
                openai_chunk({"content": "Let me"}),
                openai_chunk({"content": " check."}),
                openai_chunk(
                    {"tool_calls": [tool_call_part(None, id="call_1", name="get_reader_state")]}
                ),
                openai_chunk({"tool_calls": [tool_call_part('{"page"')]}),
                openai_chunk({"tool_calls": [tool_call_part(": 3}")]}, finish="tool_calls"),
            ]
        )

    monkeypatch.setattr(connector.client.chat.completions, "create", create)
    events = [e async for e in connector.stream([user_message("hi")], [], None)]
    assert events == [
        {"type": "text_delta", "text": "Let me"},
        {"type": "text_delta", "text": " check."},
        {"type": "tool_call", "id": "call_1", "name": "get_reader_state", "input": {"page": 3}},
        {"type": "message_end", "stop_reason": "tool_use"},
    ]


@pytest.mark.anyio
async def test_anthropic_stream_becomes_neutral_events(monkeypatch):
    connector = AnthropicConnector(api_key="k", model="m")
    stream = Stream(
        [
            SimpleNamespace(
                type="content_block_start", content_block=SimpleNamespace(type="text")
            ),
            SimpleNamespace(
                type="content_block_delta", delta=SimpleNamespace(type="text_delta", text="On page")
            ),
            SimpleNamespace(type="content_block_stop"),
            SimpleNamespace(
                type="content_block_start",
                content_block=SimpleNamespace(type="tool_use", id="tu_1", name="get_reader_state"),
            ),
            SimpleNamespace(
                type="content_block_delta",
                delta=SimpleNamespace(type="input_json_delta", partial_json='{"page"'),
            ),
            SimpleNamespace(
                type="content_block_delta",
                delta=SimpleNamespace(type="input_json_delta", partial_json=": 3}"),
            ),
            SimpleNamespace(type="content_block_stop"),
            SimpleNamespace(type="message_delta", delta=SimpleNamespace(stop_reason="tool_use")),
        ]
    )
    monkeypatch.setattr(connector.client.messages, "stream", lambda **params: stream)
    events = [e async for e in connector.stream([user_message("hi")], [], None)]
    assert events == [
        {"type": "text_delta", "text": "On page"},
        {"type": "tool_call", "id": "tu_1", "name": "get_reader_state", "input": {"page": 3}},
        {"type": "message_end", "stop_reason": "tool_use"},
    ]


def test_an_image_the_reader_referred_to_reaches_both_providers():
    history = [user_message("what does this plot show?", [{"type": "image", "media_type": "image/png", "data": "AAAA"}])]
    assert to_anthropic_messages(history) == [
        {
            "role": "user",
            "content": [
                {"type": "text", "text": "what does this plot show?"},
                {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": "AAAA"}},
            ],
        }
    ]
    assert to_openai_messages(None, history) == [
        {
            "role": "user",
            "content": [
                {"type": "text", "text": "what does this plot show?"},
                {"type": "image_url", "image_url": {"url": "data:image/png;base64,AAAA"}},
            ],
        }
    ]
