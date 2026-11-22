"""Reader state endpoint + runtime tool integration."""

import asyncio

from fastapi.testclient import TestClient

from app.main import app
from app.reader_state import reader_state
from app.runtime import AgentRuntime
from app.tools import default_registry

client = TestClient(app)


def test_push_and_read_state():
    resp = client.post(
        "/api/reader/state",
        json={"page": 7, "page_count": 43, "zoom": 1.5, "mode": "double", "title": "Demo"},
    )
    assert resp.status_code == 204

    class FakeProvider:
        async def stream(self, messages, tools, system):
            yield {"type": "tool_call", "id": "t1", "name": "get_reader_state", "input": {}}
            yield {"type": "message_end", "stop_reason": "end_turn"}

    runtime = AgentRuntime(FakeProvider(), default_registry(reader_state))

    async def collect():
        return [e async for e in runtime.run("x")]

    events = asyncio.run(collect())
    tool_result = next(e for e in events if e["type"] == "tool_result")
    assert tool_result["result"]["page"] == 7
    assert tool_result["result"]["mode"] == "double"
