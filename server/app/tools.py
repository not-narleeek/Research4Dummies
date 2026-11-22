"""Tool registry (P0: get_reader_state only)."""

from collections.abc import Callable
from typing import Any


class ToolRegistry:
    def __init__(self) -> None:
        self._tools: dict[str, dict] = {}

    def register(self, name: str, description: str, input_schema: dict, fn: Callable) -> None:
        self._tools[name] = {
            "name": name,
            "description": description,
            "input_schema": input_schema,
            "fn": fn,
        }

    def specs(self) -> list[dict]:
        return [
            {"name": t["name"], "description": t["description"], "input_schema": t["input_schema"]}
            for t in self._tools.values()
        ]

    async def execute(self, name: str, input: dict[str, Any]) -> Any:
        if name not in self._tools:
            return {"error": f"Unknown tool: {name}"}
        return await self._tools[name]["fn"](**input) if input else await self._tools[name]["fn"]()


def default_registry(reader_state) -> ToolRegistry:
    registry = ToolRegistry()

    async def get_reader_state() -> dict:
        return reader_state.get()

    registry.register(
        "get_reader_state",
        "Returns the reader's current state: page, page_count, zoom, mode, title.",
        {"type": "object", "properties": {}, "required": []},
        get_reader_state,
    )
    return registry
