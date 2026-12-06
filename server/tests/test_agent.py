"""Agent chat SSE endpoint: unusable providers, the tool loop, conversation memory, reset."""

import json

from fastapi.testclient import TestClient

import app.routers.providers as prov
from app import config_store
from app.main import app
from app.runtime import AUTH_FAILED_MESSAGE, assistant_message, user_message
from app.secrets import KeychainUnavailable

client = TestClient(app)

TOOL_TURN = [
    {"type": "tool_call", "id": "tu_1", "name": "get_reader_state", "input": {}},
    {"type": "message_end", "stop_reason": "tool_use"},
]
END = {"type": "message_end", "stop_reason": "end_turn"}
ANSWER_TURN = [{"type": "text_delta", "text": "Page "}, {"type": "text_delta", "text": "3."}, END]


def chat(message: str) -> list[dict]:
    """POST one message to the agent and return the SSE events it streamed back."""
    with client.stream("POST", "/api/agent/chat", json={"message": message}) as response:
        body = "".join(response.iter_text())
    assert response.status_code == 200
    return [json.loads(line[5:]) for line in body.splitlines() if line.startswith("data:")]


class FakeConnector:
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


def use_connector(monkeypatch, *turns) -> FakeConnector:
    connector = FakeConnector(*turns)
    monkeypatch.setattr(prov, "get_active_connector", lambda: connector)
    return connector


def api_key_row() -> dict:
    return client.get("/api/providers").json()["providers"][0]


def test_chat_without_a_connected_provider():
    assert chat("hi") == [
        {"type": "error", "message": "No provider connected. Connect one in Settings."},
        {"type": "done", "stop_reason": "no_provider"},
    ]


def test_chat_reports_an_unavailable_keychain(monkeypatch):
    config_store.write_config(
        {"active": "api-key", "api-key": {"provider": "glm", "model": "m", "base_url": "u"}}
    )

    def locked(key):
        raise KeychainUnavailable("locked")

    monkeypatch.setattr(prov.secrets, "get_secret", locked)
    assert chat("hi") == [
        {"type": "error", "message": "locked"},
        {"type": "done", "stop_reason": "no_provider"},
    ]


def test_chat_reports_a_missing_api_key(isolated_app_state):
    config_store.write_config(
        {"active": "api-key", "api-key": {"provider": "glm", "model": "m", "base_url": "u"}}
    )
    events = chat("hi")
    assert events[0] == {
        "type": "error",
        "message": "No API key stored for glm; reconnect it in Settings.",
    }


def test_chat_streams_the_tool_loop_and_remembers_the_exchange(isolated_app_state, monkeypatch):
    use_connector(monkeypatch, TOOL_TURN, ANSWER_TURN)
    events = chat("where am I?")
    assert [e["type"] for e in events] == [
        "tool_call",
        "tool_result",
        "text_delta",
        "text_delta",
        "done",
    ]
    assert events[0] == {"type": "tool_call", "id": "tu_1", "name": "get_reader_state", "input": {}}
    assert events[1] == {"type": "tool_result", "name": "get_reader_state", "result": {"available": False}}
    assert events[-1] == {"type": "done", "stop_reason": "end_turn"}

    second = use_connector(monkeypatch, ANSWER_TURN)
    chat("and the zoom?")
    sent = second.calls[0]
    assert [m["role"] for m in sent] == ["user", "assistant", "user", "assistant", "user"]
    assert sent[0] == user_message("where am I?")
    assert sent[1]["content"][0]["type"] == "tool_use"
    assert sent[2]["content"][0]["type"] == "tool_result"
    assert sent[3] == assistant_message("Page 3.")
    assert sent[4] == user_message("and the zoom?")


def test_reset_starts_a_new_conversation(isolated_app_state, monkeypatch):
    use_connector(monkeypatch, ANSWER_TURN)
    chat("one")
    after = use_connector(monkeypatch, ANSWER_TURN)

    assert client.post("/api/agent/reset").json() == {"ok": True}
    chat("two")
    assert after.calls[0] == [user_message("two")]


def test_a_failed_exchange_leaves_the_conversation(isolated_app_state, monkeypatch):
    use_connector(monkeypatch, [RuntimeError("boom")])
    assert chat("one")[-2]["type"] == "error"
    after = use_connector(monkeypatch, ANSWER_TURN)
    chat("two")
    assert after.calls[0] == [user_message("two")]


def test_rejected_credentials_are_reported_and_mark_the_provider(isolated_app_state, monkeypatch):
    config_store.write_config(
        {"active": "api-key", "api-key": {"provider": "glm", "model": "m", "base_url": "u"}}
    )
    assert api_key_row()["connected"] is True

    class Rejected(Exception):
        status_code = 401

    use_connector(monkeypatch, [Rejected("401")])
    assert chat("hi") == [
        {"type": "error", "code": "auth_failed", "message": AUTH_FAILED_MESSAGE},
        {"type": "done", "stop_reason": "error"},
    ]
    assert api_key_row()["connected"] is False

    # a request that works again clears the mark
    use_connector(monkeypatch, ANSWER_TURN)
    assert chat("hi again")[-1]["type"] == "done"
    assert api_key_row()["connected"] is True
