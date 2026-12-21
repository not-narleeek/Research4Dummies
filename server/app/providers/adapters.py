"""Neutral provider adapters. Streams neutral events; no provider shapes leak."""

import json
from abc import ABC, abstractmethod
from collections.abc import AsyncIterator
from typing import Any

import anyio

ANTHROPIC_OAUTH_BETA = "oauth-2025-04-20"

# How long a provider may take. The SDKs' defaults are a 10-minute wait for each
# chunk and none for the stream as a whole, so a connection the provider opens and
# then leaves silent holds the request for ever: the reader waits with no end, and
# the server cannot shut down or reload while it does (uvicorn waits for requests).
# Each SDK is given its wait as a plain number of seconds (each vendors its own
# HTTP client, so one client's `Timeout` type is not another's); the wait between
# two events of an answer is kept by `_alive`, for both.
FIRST_TOKEN_SECONDS = 90  # to the first event of the answer: the model is thinking
CHUNK_SECONDS = 60  # between two events of one answer: it is streaming, or stalled
TOTAL_SECONDS = 15 * 60  # the whole of one answer, however long it streams


async def _alive(events: AsyncIterator, first: float, between: float, total: float) -> AsyncIterator:
    """`events`, each yielded within its time: `first` for the first, `between` for
    each after the last, and no more than `total` for all of them. A provider that
    goes past one is stalled, and the answer ends with an error rather than a wait
    with no end."""
    deadline = anyio.current_time() + total
    arrived = False
    while True:
        left = deadline - anyio.current_time()
        if left <= 0:
            raise TimeoutError  # the whole answer ran past its time
        wait = min(first if not arrived else between, left)
        with anyio.fail_after(wait):
            try:
                item = await events.__anext__()
            except StopAsyncIteration:
                return
        arrived = True
        yield item


def to_anthropic_messages(messages: list[dict]) -> list[dict]:
    """Neutral blocks -> anthropic format (tool_result has content: str)."""
    out = []
    for m in messages:
        content = []
        for b in m["content"]:
            if b["type"] == "text":
                content.append({"type": "text", "text": b["text"]})
            elif b["type"] == "image":
                content.append(
                    {
                        "type": "image",
                        "source": {
                            "type": "base64",
                            "media_type": b["media_type"],
                            "data": b["data"],
                        },
                    }
                )
            elif b["type"] == "tool_use":
                content.append(
                    {"type": "tool_use", "id": b["id"], "name": b["name"], "input": b["input"]}
                )
            elif b["type"] == "tool_result":
                content.append(
                    {
                        "type": "tool_result",
                        "tool_use_id": b["tool_use_id"],
                        "content": b["content"],
                    }
                )
        out.append({"role": m["role"], "content": content})
    return out


def to_openai_messages(system: str | None, messages: list[dict]) -> list[dict]:
    out = []
    if system:
        out.append({"role": "system", "content": system})
    for m in messages:
        if m["role"] == "user":
            parts = []
            tool_results = []
            for b in m["content"]:
                if b["type"] == "text":
                    parts.append({"type": "text", "text": b["text"]})
                elif b["type"] == "image":
                    parts.append(
                        {"type": "image_url", "image_url": {"url": f"data:{b['media_type']};base64,{b['data']}"}}
                    )
                elif b["type"] == "tool_result":
                    tool_results.append(b)
            if tool_results:
                for b in tool_results:
                    out.append({"role": "tool", "tool_call_id": b["tool_use_id"], "content": b["content"]})
                if parts:
                    out.append({"role": "user", "content": parts})
            else:
                out.append({"role": "user", "content": parts})
        else:
            texts = []
            tool_calls = []
            for b in m["content"]:
                if b["type"] == "text":
                    texts.append(b["text"])
                elif b["type"] == "tool_use":
                    tool_calls.append(
                        {
                            "id": b["id"],
                            "type": "function",
                            "function": {
                                "name": b["name"],
                                "arguments": json.dumps(b["input"]),
                            },
                        }
                    )
            # Chat Completions takes assistant text as a plain string, never as content parts
            msg: dict[str, Any] = {"role": "assistant", "content": "\n".join(texts) or None}
            if tool_calls:
                msg["tool_calls"] = tool_calls
            out.append(msg)
    return out


class ProviderConnector(ABC):
    """async stream(messages, tools, system) -> yields neutral events."""

    @abstractmethod
    async def stream(self, messages, tools, system): ...


class AnthropicConnector(ProviderConnector):
    def __init__(self, api_key: str | None = None, auth_token: str | None = None, model: str = ""):
        import anthropic

        if auth_token:
            self.client = anthropic.AsyncAnthropic(
                auth_token=auth_token, default_headers={"anthropic-beta": ANTHROPIC_OAUTH_BETA}, timeout=CHUNK_SECONDS
            )
        else:
            self.client = anthropic.AsyncAnthropic(api_key=api_key, timeout=CHUNK_SECONDS)
        self.model = model

    async def stream(self, messages, tools, system):
        params: dict[str, Any] = {
            "model": self.model,
            "max_tokens": 4096,
            "messages": to_anthropic_messages(messages),
            "tools": [
                {
                    "name": t["name"],
                    "description": t["description"],
                    "input_schema": t["input_schema"],
                }
                for t in tools
            ],
        }
        if system:
            params["system"] = system
        stop_reason = "end_turn"
        text_buf: list[str] = []
        current_tool: dict | None = None
        async with self.client.messages.stream(**params) as stream:
            async for event in _alive(stream, FIRST_TOKEN_SECONDS, CHUNK_SECONDS, TOTAL_SECONDS):
                et = event.type
                if et == "content_block_start" and event.content_block.type == "tool_use":
                    cb = event.content_block
                    current_tool = {"id": cb.id, "name": cb.name, "input_json": ""}
                elif et == "content_block_delta":
                    d = event.delta
                    if d.type == "text_delta":
                        text_buf.append(d.text)
                        yield {"type": "text_delta", "text": d.text}
                    elif d.type == "input_json_delta" and current_tool:
                        current_tool["input_json"] += d.partial_json
                elif et == "content_block_stop" and current_tool:
                    yield {
                        "type": "tool_call",
                        "id": current_tool["id"],
                        "name": current_tool["name"],
                        "input": json.loads(current_tool["input_json"] or "{}"),
                    }
                    current_tool = None
                elif et == "message_delta":
                    stop_reason = event.delta.stop_reason or stop_reason
        yield {"type": "message_end", "stop_reason": stop_reason}


class OpenAICompatConnector(ProviderConnector):
    """For openai, custom OpenAI-compatible, and local providers."""

    def __init__(self, base_url: str | None = None, api_key: str | None = None, model: str = ""):
        import openai

        self.client = openai.AsyncOpenAI(base_url=base_url, api_key=api_key or "local", timeout=CHUNK_SECONDS, max_retries=2)
        self.model = model

    async def stream(self, messages, tools, system):
        params = {
            "model": self.model,
            "messages": to_openai_messages(system, messages),
            "stream": True,
        }
        if tools:
            params["tools"] = [
                {
                    "type": "function",
                    "function": {
                        "name": t["name"],
                        "description": t["description"],
                        "parameters": t["input_schema"],
                    },
                }
                for t in tools
            ]
        stop_reason = "stop"
        current_tool: dict | None = None
        stream = await self.client.chat.completions.create(**params)
        async for chunk in _alive(stream, FIRST_TOKEN_SECONDS, CHUNK_SECONDS, TOTAL_SECONDS):
            if not chunk.choices:
                continue
            delta = chunk.choices[0].delta
            fr = chunk.choices[0].finish_reason
            if fr == "tool_calls":
                stop_reason = "tool_use"
            if delta.content:
                yield {"type": "text_delta", "text": delta.content}
            for tc in delta.tool_calls or []:
                if tc.id:
                    if current_tool:
                        yield self._finish_tool(current_tool)
                    current_tool = {"id": tc.id, "name": tc.function.name, "input_json": ""}
                if tc.function and tc.function.arguments and current_tool:
                    current_tool["input_json"] += tc.function.arguments
            if fr == "stop":
                stop_reason = "stop"
        if current_tool:
            yield self._finish_tool(current_tool)
        yield {"type": "message_end", "stop_reason": stop_reason}

    @staticmethod
    def _finish_tool(tool: dict) -> dict:
        return {
            "type": "tool_call",
            "id": tool["id"],
            "name": tool["name"],
            "input": json.loads(tool["input_json"] or "{}"),
        }
