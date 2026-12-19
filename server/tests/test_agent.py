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


def chat(message: str, **fields) -> list[dict]:
    """POST one message to the agent and return the SSE events it streamed back."""
    with client.stream("POST", "/api/agent/chat", json={"message": message, **fields}) as response:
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


def capture(book: dict, **fields) -> dict:
    """A note saved on page 1 of `book`: the highlight the endpoint created."""
    body = {"page": 1, "quads": [[72.0, 100.5, 120.0, 11.0]], "quote": "Zygote", "thought": ""}
    resp = client.post(f"/api/books/{book['id']}/highlights", json={**body, **fields})
    assert resp.status_code == 201
    return resp.json()


def test_the_notes_a_message_refers_to_travel_with_it(folder, make_pdf, import_folder, monkeypatch):
    make_pdf(folder / "book.pdf", title="Book", pages=5)
    book = import_folder(folder)["added"][0]
    first = capture(book, page=2, quote="MORPHOGENESIS", thought="what does this mean?")
    second = capture(book, quote="Zygote")
    # the card is the note: an edit there is what the agent is given
    card = folder / "book.r4d" / second["card"]
    card.write_text(card.read_text().replace("Zygote", "Zygote, the fertilised egg"))

    connector = use_connector(monkeypatch, ANSWER_TURN)
    assert chat("what links @No.2 and @No.1?", notes=[second["id"], first["id"], "gone"])[-1] == {
        "type": "done",
        "stop_reason": "end_turn",
    }

    sent = connector.calls[0][0]
    assert sent["role"] == "user" and [b["type"] for b in sent["content"]] == ["text"]
    text = sent["content"][0]["text"]
    assert text.startswith("what links @No.2 and @No.1?\n\nThe message refers to notes")
    assert "a question on it included; otherwise the notes are the context of the message." in text
    # in the order referred to, as the cards read now, and without the note that is gone
    assert text.index("@No.2 · p. 1 · Book\n> Zygote, the fertilised egg") < text.index(
        "@No.1 · p. 2 · Book\n> MORPHOGENESIS\nReader's note: what does this mean?"
    )
    assert "gone" not in text

    # the notes stay in the conversation, so a follow-up is still answered in their context
    chat("and which came first?")
    assert connector.calls[1][0] == sent
    assert connector.calls[1][-1] == user_message("and which came first?")


def test_a_reference_to_a_note_that_is_gone_says_so(isolated_app_state, monkeypatch):
    connector = use_connector(monkeypatch, ANSWER_TURN)
    chat("what is @No.9?", notes=["gone"])
    text = connector.calls[0][0]["content"][0]["text"]
    assert text.startswith("what is @No.9?\n\n")
    assert "none of them exists any more" in text
