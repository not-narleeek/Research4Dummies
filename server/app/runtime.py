"""AgentRuntime: provider-agnostic tool loop streaming SSE events."""

import logging
from collections.abc import AsyncIterator

log = logging.getLogger(__name__)

MAX_ITERATIONS = 8
MAX_HISTORY = 40  # neutral messages kept across turns, tool exchanges included
AUTH_FAILED_MESSAGE = (
    "The active provider rejected its stored credentials (HTTP 401). Reconnect it in Settings."
)


def user_message(text: str) -> dict:
    return {"role": "user", "content": [{"type": "text", "text": text}]}


def build_connector(provider_cfg: dict, secret: str | None = None):
    from .providers.adapters import AnthropicConnector, OpenAICompatConnector

    ptype = provider_cfg["type"]
    model = provider_cfg.get("model", "")
    if ptype == "anthropic":
        return AnthropicConnector(api_key=secret, model=model)
    if ptype == "oauth-claude":
        if not secret:
            raise ValueError("No oauth tokens stored")
        return AnthropicConnector(auth_token=secret, model=model)
    if ptype in ("openai", "custom", "local", "glm"):
        return OpenAICompatConnector(
            base_url=provider_cfg.get("base_url"), api_key=secret, model=model
        )
    raise ValueError(f"Unknown provider type: {ptype}")


def assistant_message(text: str) -> dict:
    return {"role": "assistant", "content": [{"type": "text", "text": text}]}


NOTES_HEADER = (
    "The message refers to notes the reader saved, written @No.n: the passage they captured,"
    " then their own note on it. A bare reference (@No.1 on its own) asks for what that note"
    " asks, a question on it included; otherwise the notes are the context of the message."
)
NO_NOTES = "The message refers to notes the reader saved as @No.n, but none of them exists any more."


def message_with_notes(message: str, notes: list[dict]) -> str:
    """The reader's message, then the saved notes it refers to as @No.n.

    A note is the passage the reader captured and their own note on it, as its card
    reads now; the model answers in the context of the notes referred to.
    """
    lines = [message, "", NOTES_HEADER if notes else NO_NOTES]
    for note in notes:
        lines += [
            "",
            f"@No.{note['number']} · p. {note['page']} · {note['book_title']}",
            *("> " + line if line else ">" for line in note["quote"].split("\n")),
        ]
        if note["thought"]:
            lines.append(f"Reader's note: {note['thought']}")
    return "\n".join(lines)


def _is_plain_user(message: dict) -> bool:
    return message["role"] == "user" and all(b["type"] == "text" for b in message["content"])


class Conversation:
    """Neutral message history of the single local session (in memory, never persisted)."""

    def __init__(self, max_messages: int = MAX_HISTORY) -> None:
        self.messages: list[dict] = []
        self._max_messages = max_messages

    def reset(self) -> None:
        self.messages.clear()

    def trim(self, start: int) -> None:
        """Call after the exchange that began at `start` finished: drop whole older
        exchanges until the history fits the cap. Only whole exchanges go, so the
        history never begins inside a tool exchange."""
        while len(self.messages) > self._max_messages and start > 0:
            begin = max(i for i in range(start) if _is_plain_user(self.messages[i]))
            del self.messages[begin:start]
            start = begin


class AgentRuntime:
    def __init__(self, connector, registry, conversation: Conversation | None = None):
        self.connector = connector
        self.registry = registry
        self.conversation = conversation if conversation is not None else Conversation()

    async def run(self, message: str) -> AsyncIterator[dict]:
        """Yields SSE-ready events: text_delta | tool_call | tool_result | done | error.

        A finished exchange (user message through final answer) stays in the
        conversation for the next turn; a failed or cut-off one is dropped.
        """
        messages = self.conversation.messages
        start = len(messages)
        messages.append(user_message(message))
        tools = self.registry.specs()
        kept = False
        try:
            for _ in range(MAX_ITERATIONS):
                tool_uses: list[dict] = []
                reply: list[str] = []
                stop_reason = "end_turn"
                async for event in self.connector.stream(messages, tools, None):
                    if event["type"] == "tool_call":
                        tool_uses.append(event)
                        yield event
                    elif event["type"] == "text_delta":
                        reply.append(event["text"])
                        yield event
                    elif event["type"] == "message_end":
                        stop_reason = event["stop_reason"]
                    else:
                        yield event
                if not tool_uses:
                    if reply:
                        messages.append(assistant_message("".join(reply)))
                        self.conversation.trim(start)
                        kept = True
                    yield {"type": "done", "stop_reason": stop_reason}
                    return
                # append assistant block with tool_use, then tool_results as user turn
                messages.append(
                    {
                        "role": "assistant",
                        "content": [
                            {"type": "tool_use", "id": t["id"], "name": t["name"], "input": t["input"]}
                            for t in tool_uses
                        ],
                    }
                )
                results = []
                for t in tool_uses:
                    result = await self.registry.execute(t["name"], t["input"])
                    yield {"type": "tool_result", "name": t["name"], "result": result}
                    results.append(
                        {
                            "type": "tool_result",
                            "tool_use_id": t["id"],
                            "content": repr(result),
                        }
                    )
                messages.append({"role": "user", "content": results})
            yield {"type": "error", "message": "Exceeded max agent iterations"}
            yield {"type": "done", "stop_reason": "max_iterations"}
        except Exception as exc:
            if getattr(exc, "status_code", None) == 401:
                log.warning("agent loop: the provider rejected the stored credentials (401)")
                yield {"type": "error", "code": "auth_failed", "message": AUTH_FAILED_MESSAGE}
            else:
                log.exception("agent loop error")
                yield {"type": "error", "message": str(exc)}
            yield {"type": "done", "stop_reason": "error"}
        finally:
            if not kept:
                del messages[start:]  # a failed, cut-off or empty exchange is no usable history
