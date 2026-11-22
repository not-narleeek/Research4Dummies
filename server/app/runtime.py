"""AgentRuntime: provider-agnostic tool loop streaming SSE events."""

import logging
from collections.abc import AsyncIterator

log = logging.getLogger(__name__)

MAX_ITERATIONS = 8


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


class AgentRuntime:
    def __init__(self, connector, registry):
        self.connector = connector
        self.registry = registry

    async def run(self, message: str) -> AsyncIterator[dict]:
        """Yields SSE-ready events: text_delta | tool_call | tool_result | done | error."""
        messages: list[dict] = [user_message(message)]
        tools = self.registry.specs()
        try:
            for _ in range(MAX_ITERATIONS):
                tool_uses: list[dict] = []
                stop_reason = "end_turn"
                async for event in self.connector.stream(messages, tools, None):
                    if event["type"] == "tool_call":
                        tool_uses.append(event)
                        yield event
                    elif event["type"] == "message_end":
                        stop_reason = event["stop_reason"]
                    else:
                        yield event
                if not tool_uses:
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
            log.exception("agent loop error")
            yield {"type": "error", "message": str(exc)}
            yield {"type": "done", "stop_reason": "error"}
