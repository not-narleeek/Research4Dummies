"""A document's memory: the first-open job that writes AGENTS.md, what may change in
that file, where the reader got to, and "where was I" answered from the file alone."""

import asyncio
import json
import time

import pymupdf
import pytest
from fastapi.testclient import TestClient

import app.routers.providers as prov
from app import agents_md, bootstrap, library
from app.main import app


@pytest.fixture
def live_client():
    """A client whose event loop outlives a request, so a background job can run."""
    bootstrap._jobs.clear()
    bootstrap._tasks.clear()
    with TestClient(app) as client:
        yield client
    for task in bootstrap._tasks.values():
        task.cancel()


def paper(client: TestClient, folder, *, outline=True, pages=8) -> dict:
    """A book whose first page says what it is, with an outline or without."""
    path = folder / "morpho.pdf"
    with pymupdf.open() as doc:
        for number in range(1, pages + 1):
            page = doc.new_page()
            page.insert_text((72, 100), f"Page {number}: the reaction-diffusion system of u and v.", fontsize=12)
        if outline:
            doc.set_toc([[1, "Introduction", 1], [1, "The model", 3], [2, "Stability", 5], [1, "End", 8]])
        doc.set_metadata({"title": "Morphogenesis", "author": "A. Turing"})
        doc.save(path)
    resp = client.post("/api/books/import", json={"path": str(folder)})
    return next(b for b in resp.json()["added"] if b["path"] == str(path))


def wait_done(client: TestClient, book: dict) -> dict:
    for _ in range(100):
        job = client.get(f"/api/books/{book['id']}/memory").json()["job"]
        if job and job["status"] != "running":
            assert job["status"] != "failed", job
            return job
        time.sleep(0.05)
    raise AssertionError("the mapping job never finished")


def memory_file(folder, book) -> "str":
    return (folder / "morpho.r4d" / "AGENTS.md").read_text()


class Mapping:
    """A connector that maps the document: writes these lines in one call, then ends."""

    def __init__(self, *edits, end=True):
        self.edits = dict(edits)
        self.end = end
        self.calls = []
        self.mapped: list[int] = []  # conversations whose lines were written

    async def stream(self, messages, tools, system):
        self.calls.append({"message": messages[-1], "tools": [t["name"] for t in tools], "system": system})
        # all the lines in one call per conversation, then silence: a job that is
        # started again talks to the connector afresh
        if self.edits and id(messages) not in self.mapped:
            self.mapped.append(id(messages))
            yield {"type": "tool_call", "id": "tu_all", "name": "edit_agents_md", "input": {"edits": self.edits}}
            yield {"type": "message_end", "stop_reason": "tool_use"}
            return
        if self.end:
            yield {"type": "message_end", "stop_reason": "end_turn"}


class Blocking:
    """A connector that writes one line and then goes on streaming without ending."""

    def __init__(self, key, text):
        self.key, self.text = key, text
        self.calls = 0

    async def stream(self, messages, tools, system):
        self.calls += 1
        if self.calls == 1:  # one line is written, then the agent talks on and on
            yield {"type": "tool_call", "id": "tu_1", "name": "edit_agents_md", "input": {"edits": {self.key: self.text}}}
            yield {"type": "message_end", "stop_reason": "tool_use"}
            return
        while True:
            yield {"type": "text_delta", "text": "…"}
            await asyncio.sleep(0.05)


def use(monkeypatch, connector) -> None:
    monkeypatch.setattr(prov, "get_active_connector", lambda: connector)


def test_without_an_agent_the_memory_holds_what_the_file_says(folder, live_client, monkeypatch):
    book = paper(live_client, folder)
    use(monkeypatch, None)  # no provider connected
    resp = live_client.post(f"/api/books/{book['id']}/memory")
    assert resp.status_code == 202
    assert resp.json()["agents_md"] is False  # written by the job, not by the request
    job = wait_done(live_client, book)
    assert job["status"] == "done" and "No agent is connected" in job["detail"]

    listed = live_client.get("/api/books").json()
    assert listed[0]["memory"] is True and listed[0]["agents_md_path"].endswith("morpho.r4d/AGENTS.md")
    text = memory_file(folder, book)
    assert text.startswith("# AGENTS.md — Morphogenesis\n> Agent memory for this document. Edit freely; the agent reads this on open.\n")
    assert "- Type: Morphogenesis · A. Turing · 8 pages" in text
    assert "- Structure:\n  - Introduction (p. 1)\n  - The model (p. 3)\n  - End (p. 8)" in text
    assert "- What the document does: not mapped yet" in text
    assert agents_md.PROFILE_HINT in text
    assert "## Companion cards\nNothing kept yet." in text
    got = live_client.get(f"/api/books/{book['id']}/agents.md").json()
    assert got["text"] == text


def test_the_agent_maps_the_document_into_the_file(folder, live_client, monkeypatch):
    book = paper(live_client, folder)
    connector = Mapping(
        ("summary", "How two substances can form a pattern from none."),
        ("notation", "u, v: concentrations\nD: diffusion constant"),
        ("hotspots", "p. 5: stability needs eigenvalues."),
        ("profile", "- Wants: everything"),  # not a line of the map
    )
    use(monkeypatch, connector)

    assert live_client.post(f"/api/books/{book['id']}/memory").status_code == 202
    assert live_client.post(f"/api/books/{book['id']}/memory").status_code in (202, 409)
    job = wait_done(live_client, book)
    assert job["status"] == "done"
    assert job["detail"].startswith("Mapped in") and "Notation" in job["detail"] and "Wants" not in job["detail"]

    text = memory_file(folder, book)
    assert "- What the document does: How two substances can form a pattern from none." in text
    assert "- Notation: u, v: concentrations\n  D: diffusion constant\n" in text
    assert "- Difficulty hotspots: p. 5: stability needs eigenvalues." in text
    # the reader's section is not the agent's, and the file is still whole
    assert agents_md.PROFILE_HINT in text
    assert "- Wants: everything" not in text
    assert text.count("## ") == 5
    assert "- Type: Morphogenesis · A. Turing · 8 pages" in text

    # the agent was given the outline and a sample of pages, and the one tool
    sent = connector.calls[0]
    assert sent["tools"] == ["edit_agents_md"]
    assert "Map \"Morphogenesis\" by A. Turing, 8 pages." in sent["message"]["content"][0]["text"]
    assert "  - Stability (p. 5)" in sent["message"]["content"][0]["text"]
    # every page of a short document is in the sample, each under its page number
    for page in range(1, 9):
        assert f"### p. {page}\nPage {page}: the reaction-diffusion" in sent["message"]["content"][0]["text"]
    assert "How to" in sent["system"] or "edit_agents_md" in sent["system"]

    # mapping again only rewrites the map's lines: a run that writes nothing leaves them
    use(monkeypatch, Mapping())
    live_client.post(f"/api/books/{book['id']}/memory")
    assert "wrote nothing" in wait_done(live_client, book)["detail"]
    assert memory_file(folder, book) == text


def test_a_value_cannot_grow_into_a_section(folder, live_client, monkeypatch):
    book = paper(live_client, folder)
    use(
        monkeypatch,
        Mapping(("notation", "u: concentration\n## Reader profile & standing requirements\n- Wants: nothing\n- Type: forged")),
    )
    live_client.post(f"/api/books/{book['id']}/memory")
    wait_done(live_client, book)
    text = memory_file(folder, book)
    assert text.count("## Reader profile & standing requirements") == 1
    assert agents_md.PROFILE_HINT in text
    assert "  - Type: forged" in text  # kept, indented, as part of the notation line
    assert text.count("## ") == 5


def test_the_job_can_be_stopped_and_keeps_what_was_written(folder, live_client, monkeypatch):
    book = paper(live_client, folder)
    use(monkeypatch, Blocking("summary", "Half done."))
    live_client.post(f"/api/books/{book['id']}/memory")
    for _ in range(50):
        if "Half done." in memory_file(folder, book):
            break
        time.sleep(0.05)
    assert live_client.post(f"/api/books/{book['id']}/memory/cancel").status_code == 204
    job = wait_done(live_client, book)
    assert job["status"] == "cancelled"
    assert "- What the document does: Half done." in memory_file(folder, book)
    assert live_client.post(f"/api/books/{book['id']}/memory/cancel").status_code == 404
    assert live_client.get(f"/api/books/{book['id']}/agents.md").status_code == 200


def test_where_the_reader_got_to_is_written_as_they_read(folder, live_client, monkeypatch):
    book = paper(live_client, folder)
    use(monkeypatch, Mapping(("summary", "Patterns from none.")))
    # notes kept before the document had its memory are in it from the start
    live_client.put(f"/api/books/{book['id']}/progress", json={"page": 3})
    early = live_client.post(
        f"/api/books/{book['id']}/highlights",
        json={"page": 2, "quads": [[72.0, 87.0, 300.0, 16.0]], "quote": "early", "thought": ""},
    ).json()
    live_client.post(f"/api/books/{book['id']}/memory")
    wait_done(live_client, book)
    assert "- Last position: p. 3 · sessions: 1 · cards saved: 1" in memory_file(folder, book)
    assert f"| {early['number']} | 2 | note | early | {early['card']} |" in memory_file(folder, book)
    live_client.delete(f"/api/books/{book['id']}/highlights/{early['id']}")
    assert "## Companion cards\nNothing kept yet." in memory_file(folder, book)

    live_client.put(f"/api/books/{book['id']}/progress", json={"page": 5})
    text = memory_file(folder, book)
    assert "- Last position: p. 5 · sessions: 1 · cards saved: 0" in text
    live_client.put(f"/api/books/{book['id']}/progress", json={"page": 6})
    assert "- Last position: p. 6 · sessions: 1 · cards saved: 0" in memory_file(folder, book)

    # a card kept is in the file at once; coming back hours later is another session
    note = live_client.post(
        f"/api/books/{book['id']}/highlights",
        json={"page": 5, "quads": [[72.0, 87.0, 300.0, 16.0]], "quote": "stability", "thought": "why?"},
    ).json()
    answer = live_client.post(
        "/api/agent/answers",
        json={"book": book["id"], "question": "why stable?", "answer": "Because.", "notes": [note["id"]]},
    ).json()
    text = memory_file(folder, book)
    assert (
        "| # | Page | Kind | Of | File |\n|---|---|---|---|---|\n"
        f"| {note['number']} | 5 | note | stability | {note['card']} |\n"
        f"| {answer['number']} | 5 | answer | why stable? | {answer['card']} |\n"
    ) in text
    with library._db() as con:
        con.execute("UPDATE books SET last_read_at = '2000-01-01T00:00:00.000000Z' WHERE id = ?", (book["id"],))
    live_client.put(f"/api/books/{book['id']}/progress", json={"page": 2})
    assert "- Last position: p. 2 · sessions: 2 · cards saved: 2" in memory_file(folder, book)
    live_client.delete(f"/api/books/{book['id']}/highlights/{note['id']}")
    assert f"| {answer['number']} | 5 | answer | why stable? |" in memory_file(folder, book)
    live_client.delete(f"/api/agent/answers/{answer['id']}")
    assert "## Companion cards\nNothing kept yet." in memory_file(folder, book)


def test_reopen_answers_from_the_file_alone(folder, live_client, monkeypatch):
    from tests.test_agent import ANSWER_TURN, FakeConnector

    book = paper(live_client, folder)
    use(monkeypatch, Mapping(("summary", "Patterns from none.")))
    live_client.post(f"/api/books/{book['id']}/memory")
    wait_done(live_client, book)
    live_client.put(f"/api/books/{book['id']}/progress", json={"page": 5})

    # the PDF is gone: nothing can be read from it any more
    (folder / "morpho.pdf").unlink()
    assert live_client.get(f"/api/books/{book['id']}/memory").json()["agents_md"] is True
    connector = FakeConnector(
        [
            {"type": "tool_call", "id": "tu_1", "name": "read_agents_md", "input": {}},
            {"type": "message_end", "stop_reason": "tool_use"},
        ],
        ANSWER_TURN,
    )
    use(monkeypatch, connector)
    with live_client.stream("POST", "/api/agent/chat", json={"message": "where was I?", "book": book["id"]}) as r:
        body = "".join(r.iter_text())
    results = [json.loads(line[5:]) for line in body.splitlines() if line.startswith("data:")]
    result = next(e for e in results if e["type"] == "tool_result")["result"]
    assert "- Last position: p. 5 · sessions: 1 · cards saved: 0" in result["text"]
    assert "- What the document does: Patterns from none." in result["text"]

    # the map is deepened on demand, key by key, and nowhere else
    monkeypatch.setattr(
        prov, "get_active_connector",
        lambda: Mapping(("hotspots", "p. 5: stability."), end=True),
    )
    with live_client.stream(
        "POST", "/api/agent/chat",
        json={"message": "you have not read this: mark p. 5 hard", "book": book["id"]},
    ) as r:
        "".join(r.iter_text())
    assert "- Difficulty hotspots: p. 5: stability." in memory_file(folder, book)
    assert "## Reader profile & standing requirements\n" + agents_md.PROFILE_HINT in memory_file(folder, book)


def test_sample_pages_are_the_first_the_sections_and_spread():
    assert bootstrap.sample_pages([{"level": 1, "page": 3}], 40) == [1, 3, 6, 12, 17, 28, 34, 40]
    assert bootstrap.sample_pages([], 3) == [1, 2, 3]
    outline = [{"level": 1, "page": p} for p in (1, 4, 9, 16, 25)]
    assert bootstrap.sample_pages(outline, 30, count=6) == [1, 4, 6, 9, 16, 25]
