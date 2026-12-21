"""Agent chat SSE endpoint: unusable providers, the tool loop, conversation memory, reset."""

import json

from fastapi.testclient import TestClient

import app.routers.providers as prov
from app import config_store, motion
from app.main import app
from app.runtime import (
    AUTH_FAILED_MESSAGE,
    FIGURE_NOTE,
    FIGURE_UNAVAILABLE,
    assistant_message,
    user_message,
)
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
        self.system = None
        self.tools: list[list[dict]] = []

    async def stream(self, messages, tools, system):
        self.calls.append([dict(m) for m in messages])
        self.tools.append(tools)
        self.system = system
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


def test_the_agent_is_guided(monkeypatch):
    connector = use_connector(monkeypatch, ANSWER_TURN)
    chat("which page?")
    assert "Lead with the answer" in connector.system
    assert "How the reader wants to be spoken to" not in connector.system


def test_the_agent_explains_the_way_the_reader_asked(isolated_app_state, monkeypatch):
    connector = use_connector(monkeypatch, ANSWER_TURN)
    config_store.write_config({"explain_style": "Intuition before formalism; I know calculus."})
    chat("why does it hold?")
    assert "Intuition before formalism" in connector.system
    assert connector.system.index("How the reader wants") > connector.system.index("Lead with the answer")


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

    assert client.post("/api/agent/reset", json={}).json() == {"ok": True}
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


def test_a_figure_the_reader_refers_to_is_sent_as_its_image(folder, make_pdf, import_folder, monkeypatch):
    import pymupdf

    path = folder / "book.pdf"
    with pymupdf.open() as doc:
        page = doc.new_page()
        page.draw_line((40, 40), (200, 40))
        page.draw_line((40, 40), (40, 200))
        page.insert_text((60, 100), "a plot", fontsize=12)
        doc.set_metadata({"title": "Book"})
        doc.save(path)
    book = import_folder(folder)["added"][0]
    figure = client.post(
        f"/api/books/{book['id']}/highlights",
        json={"page": 1, "quads": [[38.0, 38.0, 162.0, 162.0]], "quote": "a plot", "figure": True},
    ).json()
    passage = client.post(
        f"/api/books/{book['id']}/highlights",
        json={"page": 1, "quads": [[60.0, 150.0, 30.0, 11.0]], "quote": "words"},
    ).json()
    connector = use_connector(monkeypatch, ANSWER_TURN)

    chat("@No.1", notes=[figure["id"]])

    sent = connector.calls[0][0]
    assert [b["type"] for b in sent["content"]] == ["text", "image"]
    image = sent["content"][1]
    assert image["media_type"] == "image/png"
    pixmap = pymupdf.Pixmap(__import__("base64").b64decode(image["data"]))
    assert pixmap.width > 0
    text = sent["content"][0]["text"]
    assert "@No.1 · p. 1 · Book\n> a plot" in text
    assert text.endswith(FIGURE_NOTE)
    # the figure stays with the exchange in the conversation
    chat("and the axes?")
    assert connector.calls[1][0] == sent

    # a note of words sends no image: a model with no vision is not sent one
    chat("@No.2", notes=[passage["id"]])
    # (each call carries the whole conversation: the new message is its last)
    assert [b["type"] for b in connector.calls[2][-1]["content"]] == ["text"]

    # a figure whose file is gone is asked about by its text alone, and it says so
    (folder / "book.pdf").unlink()
    chat("@No.1", notes=[figure["id"]])
    last = connector.calls[3][-1]
    assert [b["type"] for b in last["content"]] == ["text"]
    assert last["content"][0]["text"].endswith(FIGURE_UNAVAILABLE)


def paper(folder, make_pdf, import_folder) -> dict:
    """A three-page book whose pages each say what they are, with a figure on page 2."""
    import pymupdf

    path = folder / "book.pdf"
    with pymupdf.open() as doc:
        for number in (1, 2, 3):
            page = doc.new_page()
            page.insert_text((72, 100), f"Page {number} speaks of zygotes.", fontsize=12)
        page = doc[1]
        page.draw_circle((120, 275), 60)  # the plot: a curve, drawn as one shape
        page.insert_text((100, 230), "a plot", fontsize=12)
        doc.set_toc([[1, "Introduction", 1], [1, "Results", 2], [1, "End", 3]])
        doc.set_metadata({"title": "Book"})
        doc.save(path)
    return import_folder(folder)["added"][0]


def turn(name, **inputs) -> list[dict]:
    return [{"type": "tool_call", "id": "tu_1", "name": name, "input": inputs},
            {"type": "message_end", "stop_reason": "tool_use"}]


def test_the_agent_reads_the_open_book_with_tools(folder, make_pdf, import_folder, monkeypatch):
    book = paper(folder, make_pdf, import_folder)
    connector = use_connector(
        monkeypatch,
        turn("read_page", page=2),
        turn("get_document_map"),
        turn("search_document", query="zygotes"),
        ANSWER_TURN,
    )
    events = chat("what is this page?", book=book["id"])
    assert [e["type"] for e in events] == ["tool_call", "tool_result"] * 3 + [
        "text_delta", "text_delta", "done",
    ]
    read, mapped, found = (e["result"] for e in events if e["type"] == "tool_result")
    assert read == {"page": 2, "text": [
        {"kind": "figure", "text": "a plot"},
        {"kind": "text", "text": "Page 2 speaks of zygotes."},
    ]}
    assert mapped == {"page_count": 3, "first_lines": None, "outline": [
        {"level": 1, "title": "Introduction", "page": 1},
        {"level": 1, "title": "Results", "page": 2},
        {"level": 1, "title": "End", "page": 3},
    ]}
    assert found == {"query": "zygotes", "results": [
        {"page": 1, "text": "Page 1 speaks of zygotes."},
        {"page": 2, "text": "Page 2 speaks of zygotes."},
        {"page": 3, "text": "Page 3 speaks of zygotes."},
    ]}
    # the tools are offered with the book, and only then
    assert {t["name"] for t in connector.tools[0]} == {
        "get_reader_state", "read_page", "get_document_map", "search_document",
        "show_equation_motion", "show_phase_portrait",
        "read_agents_md",
        "edit_agents_md",
        "find_paper", "search_research", "citations_of", "references_of", "show_connections",
    }
    bare = use_connector(monkeypatch, ANSWER_TURN)
    chat("no book open")
    assert [t["name"] for t in bare.tools[0]] == ["get_reader_state"]

    # a page past the end says so
    use_connector(monkeypatch, turn("read_page", page=9), ANSWER_TURN)
    events = chat("?", book=book["id"])
    assert "cannot be read" in events[1]["result"]["error"]


def test_figures_a_tool_reads_reach_the_model_as_images(folder, make_pdf, import_folder, monkeypatch):
    book = paper(folder, make_pdf, import_folder)
    connector = use_connector(monkeypatch, turn("read_page", page=2, see_figures=True), ANSWER_TURN)
    chat("what does the plot show?", book=book["id"])
    sent = connector.calls[1]
    roles = [m["role"] for m in sent]
    assert roles[-2:] == ["user", "user"]
    figures = sent[-1]["content"]
    assert [b["type"] for b in figures] == ["text", "image"]
    assert figures[1]["media_type"] == "image/png"
    # without see_figures, the same page goes in as text alone
    again = use_connector(monkeypatch, turn("read_page", page=2), ANSWER_TURN)
    chat("and now?", book=book["id"])
    # (a call sees the conversation before the answer it is about to give)
    after = again.calls[1]
    assert [m["role"] for m in after] == (
        ["user", "assistant", "user", "user", "assistant"] + ["user", "assistant", "user"]
    )
    # only the read with see_figures sent an image
    assert sum(b["type"] == "image" for m in after for b in m["content"]) == 1


def test_conversations_are_kept_per_book(folder, make_pdf, import_folder, monkeypatch):
    make_pdf(folder / "one.pdf", title="One", pages=2)
    make_pdf(folder / "two.pdf", title="Two", pages=2)
    one, two = (b["id"] for b in import_folder(folder)["added"])
    connector = use_connector(monkeypatch, ANSWER_TURN)
    chat("about one", book=one)
    chat("about two", book=two)
    assert len(connector.calls[-1]) == 1  # nothing of book one's talk
    chat("more on one", book=one)
    assert [m["role"] for m in connector.calls[-1]] == ["user", "assistant", "user"]
    assert client.post("/api/agent/reset", json={"book": one}).json() == {"ok": True}
    chat("again on one", book=one)
    assert len(connector.calls[-1]) == 1
    chat("still two", book=two)
    assert len(connector.calls[-1]) == 3


def test_an_answer_is_kept_as_a_card_on_its_note(folder, make_pdf, import_folder, monkeypatch):
    book = paper(folder, make_pdf, import_folder)
    note = capture(book, page=2, quote="zygotes", thought="what are they?")

    saved = client.post(
        "/api/agent/answers",
        json={
            "book": book["id"],
            "question": "@No.1 what are they?",
            "answer": "A zygote is a fertilised egg.",
            "notes": [note["id"]],
        },
    )
    assert saved.status_code == 201
    answer = saved.json()
    assert (answer["number"], answer["page"], answer["note"], answer["card"]) == (
        2, 2, 1, "cards/0002-no-1-what-are.md",
    )
    card = folder / "book.r4d" / answer["card"]
    assert card.read_text() == (
        '---\nid: 2\npage: 2\nkind: qa\nquestion: "@No.1 what are they?"\n'
        f'created: {answer["created_at"]}\ntrigger: 1\n---\n\nA zygote is a fertilised egg.\n'
    )
    assert client.get(f"/api/books/{book['id']}/answers").json() == [answer]

    # an answer on no note stands on the page the reader is on
    client.post("/api/reader/state", json={"page": 3, "page_count": 3, "zoom": 1, "mode": "single", "title": "Book"})
    loose = client.post(
        "/api/agent/answers",
        json={"book": book["id"], "question": "Who wrote this?", "answer": "Nobody knows."},
    ).json()
    assert (loose["page"], loose["note"]) == (3, None)
    listed = client.get(f"/api/books/{book['id']}/answers").json()
    assert [a["number"] for a in listed] == [2, 3]

    # the notes file carries the answers under their note, and the loose ones last
    client.post(f"/api/books/{book['id']}/notes.md", json={})
    notes = (folder / "book.r4d" / "book.notes.md").read_text()
    assert notes.index("> zygotes") < notes.index("### @No.1 what are they?\n\nA zygote is a fertilised egg.")
    assert notes.rstrip().endswith("## Answers\n\n### p. 3 · Who wrote this?\n\nNobody knows.")

    # deleting the note leaves the answer, now on no note; deleting the answer removes its card
    client.delete(f"/api/books/{book['id']}/highlights/{note['id']}")
    assert client.get(f"/api/books/{book['id']}/answers").json()[0]["note"] is None
    assert client.delete(f"/api/agent/answers/{answer['id']}").status_code == 204
    assert not card.exists()
    assert client.delete(f"/api/agent/answers/{answer['id']}").status_code == 404
    assert client.get(f"/api/books/{book['id']}/answers").json() == [loose]

    # an answer needs its book, question and answer
    assert client.post(
        "/api/agent/answers", json={"book": book["id"], "question": " ", "answer": "x"}
    ).status_code == 422
    assert client.post(
        "/api/agent/answers", json={"book": "nope", "question": "q", "answer": "a"}
    ).status_code == 404


PROFIT = {  # pi = P0 + L(s a - l abar - k a^2/2), automation a in movement
    "title": "Profit as automation rises",
    "latex": r"\\pi_i = \\Pi_0 + L(s\\alpha_i - \\ell\\bar\\alpha - \\frac{k}{2}\\alpha_i^2)",
    "expression": "P0 + L * (s*a - l*abar - k*a^2/2)",
    "readout": "profit",
    "variables": [
        {"name": "a", "label": "automation rate α", "min": 0, "max": 1, "value": 0.4, "animate": True},
        {"name": "abar", "label": "rivals' automation ᾱ", "min": 0, "max": 1, "value": 0.3},
    ],
    "parameters": [
        {"name": "s", "label": "saving s", "min": 0, "max": 1, "value": 0.5},
        {"name": "l", "label": "loss ℓ", "min": 0, "max": 1, "value": 0.3},
        {"name": "k", "label": "cost k", "min": 0.1, "max": 2, "value": 1},
    ],
    "constants": {"P0": 1, "L": 10},
}


def test_an_equation_in_motion_is_shown_and_explained(folder, make_pdf, import_folder, monkeypatch):
    book = paper(folder, make_pdf, import_folder)
    wrong = {**PROFIT, "expression": "P0 + L*(s*a - l*abar - k*a^2)/2a"}  # 2a: no *
    use_connector(
        monkeypatch,
        turn("show_equation_motion", **wrong),
        turn("show_equation_motion", **PROFIT),
        ANSWER_TURN,
    )
    events = chat("@No.1 put the equation in movement", book=book["id"])
    kinds = [e["type"] for e in events]
    assert kinds == ["tool_call", "tool_result"] * 2 + ["text_delta", "text_delta", "done"]
    # a flawed spec goes back as the result, saying why, and the agent writes it again
    assert "Write a multiplication explicitly" in events[1]["result"]["error"]
    assert events[3]["result"] == {"ok": True}
    assert events[2]["input"] == PROFIT

    # the spec is kept with the answer, and comes back with the card
    saved = client.post(
        "/api/agent/answers",
        json={
            "book": book["id"],
            "question": "@No.1 put the equation in movement",
            "answer": "a is the firm's own automation: it sweeps the curve.",
            "motion": PROFIT,
        },
    ).json()
    assert saved["motion"] == PROFIT
    card = folder / "book.r4d" / saved["card"]
    assert "trigger" not in card.read_text()
    listed = client.get(f"/api/books/{book['id']}/answers").json()
    assert listed == [saved]
    client.post(f"/api/books/{book['id']}/notes.md", json={})
    assert "```r4d-motion\n" in (folder / "book.r4d" / "book.notes.md").read_text()
    # an answer's kept plot is checked like the tool's
    bad = client.post(
        "/api/agent/answers",
        json={"book": book["id"], "question": "q", "answer": "a", "motion": {**PROFIT, "expression": "alert(1)"}},
    )
    assert bad.status_code == 422


def test_what_makes_a_motion_spec_acceptable():
    assert motion.check_spec(PROFIT) is None
    for expression, why in [
        ("P0 + 2a", "Write a multiplication explicitly"),
        ("2(a + s)", "Write a multiplication explicitly"),
        ("x + 1", "'x' is not among"),
        ("a + alert(a)", "'alert' is not among"),
        ("a +", None),  # a dangling operator is the parser's to refuse, not a token's
        ("sin(a)", None),
        ("2*pi*a", None),
        ("max(a, s)", "is not allowed"),
        ("a; drop", "';' is not allowed"),
        ("(a", "A '(' is never closed"),
        ("", "The expression is empty"),
    ]:
        problem = motion.check_spec({**PROFIT, "expression": expression})
        assert (problem is None) == (why is None) and (why is None or why in problem), (expression, problem)
    assert "animate: true" in motion.check_spec(
        {**PROFIT, "variables": [PROFIT["variables"][0], {**PROFIT["variables"][1], "animate": True}]}
    )
    assert "min < max" in motion.check_spec(
        {**PROFIT, "parameters": [{**PROFIT["parameters"][0], "max": 0}]}
    )
    # a constant may not take a variable's name
    assert "not a usable constant name" in motion.check_spec(
        {**PROFIT, "constants": {"a": 1, "P0": 1, "L": 10}}
    )
    assert "not a number" in motion.check_spec(
        {**PROFIT, "constants": {"P0": "1", "L": 10}}
    )


PREDATOR_PREY = {  # lotka-volterra, rabbits x and foxes y
    "x": {"name": "x", "label": "prey x", "min": 0, "max": 4, "value": 2},
    "y": {"name": "y", "label": "predators y", "min": 0, "max": 4, "value": 1},
    "dx": "x*(1 - y/2)",
    "dy": "y*(x/2 - 1)",
}


def test_what_makes_a_phase_portrait_acceptable():
    assert motion.check_phase(PREDATOR_PREY) is None
    assert "Every symbol needs a name" in motion.check_phase({**PREDATOR_PREY, "y": "y"})
    assert "needs min < max" in motion.check_phase(
        {**PREDATOR_PREY, "y": {**PREDATOR_PREY["y"], "min": 4}}
    )
    assert "In `dx`" in motion.check_phase({**PREDATOR_PREY, "dx": "2x"})
    assert "not among the spec's" in motion.check_phase({**PREDATOR_PREY, "dy": "y*k"})
    assert motion.check_phase({**PREDATOR_PREY, "dy": "y*(k - 1)", "constants": {"k": 0.5}}) is None
    assert "not a number" in motion.check_phase(
        {**PREDATOR_PREY, "constants": {"k": "2"}, "dy": "y*(k - 1)"}
    )


def test_a_phase_portrait_is_shown_and_its_flaws_go_back(monkeypatch, folder, make_pdf, import_folder):
    make_pdf(folder / "book.pdf", title="Systems", pages=1)
    book = import_folder(folder)["added"][0]
    bad = {**PREDATOR_PREY, "dx": "x*y + z"}
    use_connector(
        monkeypatch,
        [{"type": "tool_call", "id": "p1", "name": "show_phase_portrait", "input": bad}, END],
        [{"type": "tool_call", "id": "p2", "name": "show_phase_portrait", "input": PREDATOR_PREY}, END],
        [{"type": "text_delta", "text": "The streams loop."}, END],
    )
    events = chat("show the phase portrait", book=book["id"])
    shown = [e for e in events if e["type"] == "tool_result" and e["name"] == "show_phase_portrait"]
    assert "'z' is not among" in shown[0]["result"]["error"]
    assert shown[1]["result"] == {"ok": True}


def test_an_artifact_says_what_the_app_asked_for(folder, make_pdf, import_folder):
    book = paper(folder, make_pdf, import_folder)
    note = capture(book, page=2, quote="zygotes", thought="")

    kept = client.post(
        "/api/agent/answers",
        json={
            "book": book["id"],
            "question": "@No.1 Explain this passage",
            "answer": "A zygote is a fertilised egg.",
            "notes": [note["id"]],
            "artifact": "explain",
        },
    )
    assert kept.status_code == 201
    answer = kept.json()
    assert answer["artifact"] == "explain"
    card = folder / "book.r4d" / answer["card"]
    assert "artifact: explain\ntrigger: 1\n---" in card.read_text()
    assert client.get(f"/api/books/{book['id']}/answers").json() == [answer]
    assert client.post(
        "/api/agent/answers",
        json={"book": book["id"], "question": "q", "answer": "a", "artifact": "guess"},
    ).status_code == 422
