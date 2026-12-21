"""AgentRuntime: provider-agnostic tool loop streaming SSE events."""

import base64
import logging
from collections.abc import AsyncIterator
from pathlib import Path

import anyio

log = logging.getLogger(__name__)

MAX_ITERATIONS = 8
MAX_HISTORY = 40  # neutral messages kept across turns, tool exchanges included
AUTH_FAILED_MESSAGE = (
    "The active provider rejected its stored credentials (HTTP 401). Reconnect it in Settings."
)
# how the agent answers: read once, beside this module, so it can be edited without code
SYSTEM_GUIDE = Path(__file__).with_name("agent-guide.md").read_text()


def system_guide(explain_style: str = "") -> str:
    """The system prompt of a reading conversation: the guide, then what the reader
    asked explanations to be like (their Settings, not anything a document said)."""
    style = explain_style.strip()
    if not style:
        return SYSTEM_GUIDE
    return (
        f"{SYSTEM_GUIDE}\n\n## How the reader wants to be spoken to\n\n"
        f"Standing requirement of the reader, set in the app's Settings; it holds over what a "
        f"document's map says about them:\n\n{style}\n"
    )


def user_message(text: str, images: list[dict] | None = None) -> dict:
    """A message of the reader, with the figures it refers to as images:
    `{"type": "image", "media_type": "image/png", "data": <base64>}`."""
    return {"role": "user", "content": [{"type": "text", "text": text}, *(images or [])]}


def image_block(png: bytes) -> dict:
    return {"type": "image", "media_type": "image/png", "data": base64.b64encode(png).decode("ascii")}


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
FIGURES_MESSAGE = "The figures of the page you just read, in reading order."


def message_with_notes(message: str, notes: list[dict], uncaptured: frozenset[str] = frozenset()) -> str:
    """The reader's message, then the saved notes it refers to as @No.n.

    A note is the passage the reader captured and their own note on it, as its card
    reads now; the model answers in the context of the notes referred to. A figure's
    image follows the message, unless its id is in `uncaptured`: then it says so.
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
        if note["figure"]:
            lines.append(FIGURE_UNAVAILABLE if note["id"] in uncaptured else FIGURE_NOTE)
        if note.get("math"):
            lines.append(
                (EQUATION_UNAVAILABLE if note["id"] in uncaptured else EQUATION_NOTE)
                + (
                    f" Its LaTeX: ${note['latex']}$"
                    + (
                        ", corrected by you against the page when it was saved."
                        if note.get("latex_by") == "agent"
                        else ", transcribed from the page's text layer and not checked: it may be wrong."
                    )
                    if note.get("latex")
                    else ""
                )
            )
    return "\n".join(lines)


FIGURE_NOTE = (
    "This note captures a figure (a graph, table, diagram or image), and the figure is"
    " attached to this message as an image of that part of the page; the quote is only"
    " the text inside it."
)
FIGURE_UNAVAILABLE = (
    "This note captures a figure (a graph, table, diagram or image), which is quoted only"
    " by the text inside it: its image could not be made."
)
EQUATION_NOTE = (
    "This note captures an equation, attached to this message as an image of that part of"
    " the page. Read the equation from the image, and give its LaTeX in your answer."
)
EQUATION_UNAVAILABLE = (
    "This note captures an equation, quoted only by its text layer, which mangles it: its"
    " image could not be made."
)


def _is_plain_user(message: dict) -> bool:
    """A message of the reader, as opposed to one carrying a tool's results."""
    return message["role"] == "user" and all(b["type"] in ("text", "image") for b in message["content"])


class Conversation:
    """Neutral message history of the single local session (in memory, never persisted)."""

    def __init__(self, max_messages: int = MAX_HISTORY) -> None:
        self.messages: list[dict] = []
        self._max_messages = max_messages
        # one exchange at a time: two runs appending to the one list would interleave
        # their messages, and a failed one would cut the other's away with its own
        self._lock = anyio.Lock()

    def busy(self) -> bool:
        """Whether an exchange on this conversation is still running."""
        return self._lock.locked()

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
    def __init__(
        self,
        connector,
        registry,
        conversation: Conversation | None = None,
        system: str | None = SYSTEM_GUIDE,
    ):
        self.connector = connector
        self.registry = registry
        self.conversation = conversation if conversation is not None else Conversation()
        self.system = system

    async def run(self, message: str, images: list[dict] | None = None) -> AsyncIterator[dict]:
        """Yields SSE-ready events: text_delta | tool_call | tool_result | done | error.

        A finished exchange (user message through final answer) stays in the
        conversation for the next turn; a failed or cut-off one is dropped.
        """
        read = getattr(self.registry, "images", None)  # figures the tools read this exchange
        messages = self.conversation.messages
        tools = self.registry.specs()
        kept = False
        try:
            # The lock is held from the first message to the cleanup, so the list is
            # this run's alone: a second run on the same conversation waits here
            # instead of interleaving its messages, and this run's cleanup cannot
            # cut another's away.
            async with self.conversation._lock:
                start = len(messages)
                messages.append(user_message(message, images))
                for _ in range(MAX_ITERATIONS):
                    tool_uses: list[dict] = []
                    reply: list[str] = []
                    stop_reason = "end_turn"
                    async for event in self.connector.stream(messages, tools, self.system):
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
                    if read:
                        # a tool's result is text, so the figures it read follow as their own message
                        messages.append(user_message(FIGURES_MESSAGE, list(read)))
                        read.clear()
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
