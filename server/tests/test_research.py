"""The research graph: what the research tools return, links only from tools,
connections shown in one piece, and kept item by item."""

import json
import pathlib

import pytest
from fastapi.testclient import TestClient

from app import agents_md, connections, library, research
from app.main import app
from tests.test_agent import END, use_connector

client = TestClient(app)

PAPER = "oa:W1980661496"
DOI_PAGE = "https://doi.org/10.1098/rstb.1952.0012"
RAW_SEARCH = {  # OpenAlex, as its API answers a search
    "results": [{
        "id": "https://openalex.org/W1", "doi": None, "title": "Organisers and genes",
        "publication_year": 1940, "authorships": [{"author": {"display_name": "C. H. Waddington"}}],
        "cited_by_count": 9, "abstract_inverted_index": {},
    }]
}
RAW_CITATIONS = {  # Semantic Scholar: each citing paper with the sentences it cites in
    "data": [{
        "citingPaper": {"paperId": "s2abc", "title": "A three-dimensional model", "year": 2026,
                        "authors": [{"name": "A. B. Smith"}], "externalIds": {"DOI": "10.1000/x"}},
        "contexts": ["The first is Turing instability."], "intents": ["background"],
    }]
}
ITEM = {"title": "A three-dimensional model", "authors": "A. B. Smith", "year": 2026,
        "url": "https://doi.org/10.1000/x", "why": "Quotes the instability."}


@pytest.fixture(autouse=True)
def fresh():
    research._cache.clear()
    yield


@pytest.fixture
def book(folder, make_pdf, import_folder):
    make_pdf(folder / "book.pdf", title="Morphogenesis", author="Turing", pages=3)
    return import_folder(folder)["added"][0]


def patch_get(monkeypatch, answers: dict):
    """`research._get` answers with the value whose key is in the url, longest key first."""
    def fake(url, params, headers=None):
        for key in sorted(answers, key=len, reverse=True):
            if key in url:
                return json.loads(json.dumps(answers[key]))
        raise research.Unavailable("no such route")
    monkeypatch.setattr(research, "_get", fake)


def the_s2(monkeypatch, asked: list | None = None):
    def s2(path, params):
        if asked is not None:
            asked.append(path)
        return json.loads(json.dumps(RAW_CITATIONS))
    monkeypatch.setattr(research, "_s2", s2)


def spec(**groups):
    """Connections with `groups` filled; `definition` says what the passage is."""
    definition = groups.pop("definition", "The passage defines Turing instability.")
    return {"definition": definition,
            "groups": {"echoes": [], "interpretations": [], "before": [], "after": [], **groups}}


def chat(message: str, book_id: str | None) -> list[dict]:
    with client.stream("POST", "/api/agent/chat", json={"message": message, "book": book_id}) as response:
        body = "".join(response.iter_text())
    assert response.status_code == 200
    return [json.loads(line[5:]) for line in body.splitlines() if line.startswith("data:")]


def results(events: list[dict], tool: str) -> list[dict]:
    return [e["result"] for e in events if e["type"] == "tool_result" and e["name"] == tool]


# ---- the tools, against canned catalogues ----


def test_a_search_returns_works_with_their_links(monkeypatch):
    patch_get(monkeypatch, {"openalex.org/works": RAW_SEARCH})
    got = research.search("morphogenesis", year_to=1950)
    item = got["results"][0]
    assert item["paper_id"] == "oa:W1" and item["url"] == "https://openalex.org/W1"
    assert item["authors"] == "C. H. Waddington" and item["year"] == 1940
    assert research.urls_in(got) == {"https://openalex.org/W1"}


def test_citations_come_from_semantic_scholar_with_their_contexts(monkeypatch):
    patch_get(monkeypatch, {"works/W1980661496": {"doi": DOI_PAGE}})
    asked = []
    the_s2(monkeypatch, asked)
    got = research.citations_of(PAPER)
    assert asked == ["/paper/DOI:10.1098/rstb.1952.0012/citations"]
    first = got["citing"][0]
    assert got["source"] == "Semantic Scholar" and first["paper_id"] == "s2:s2abc"
    assert first["contexts"] == ["The first is Turing instability."] and first["url"] == ITEM["url"]


def test_citations_fall_back_to_openalex_when_semantic_scholar_waits(monkeypatch):
    monkeypatch.setattr(research, "PAUSES", ())
    monkeypatch.setattr(
        research, "_s2",
        lambda path, params: (_ for _ in ()).throw(research.Unavailable("rate-limited")),
    )
    patch_get(monkeypatch, {"works/W1980661496": {"doi": DOI_PAGE}})
    monkeypatch.setattr(research, "_openalex_graph", lambda key, citing: [])
    assert research.citations_of(PAPER) == {"source": "OpenAlex", "citing": []}


def test_a_catalogue_that_cannot_be_asked_raises_unavailable(monkeypatch):
    def down(url, params, headers=None):
        raise research.Unavailable("The catalogue could not be reached")
    monkeypatch.setattr(research, "_get", down)
    with pytest.raises(research.Unavailable, match="could not be reached"):
        research.find_paper("anything")


def test_answers_are_cached_for_the_run(monkeypatch):
    calls = []
    def counting(url, params, headers=None):
        calls.append(url)
        return json.loads(json.dumps(RAW_SEARCH))
    monkeypatch.setattr(research, "_get", counting)
    research.search("morphogenesis")
    research.search("morphogenesis", 1900, 2000)
    research.search("morphogenesis")
    assert len(calls) == 2


# ---- what is shown: links only from tools ----


def test_only_links_tools_found_can_be_shown():
    found = frozenset({ITEM["url"]})
    problem, clean = connections.check_spec(spec(echoes=[{**ITEM, "quote": "q"}]), found)
    assert problem is None and clean["groups"]["echoes"][0]["quote"] == "q"
    # the same item with a link nobody found
    invented = spec(echoes=[{**ITEM, "url": "https://en.wikipedia.org/wiki/Turing"}])
    problem, clean = connections.check_spec(invented, found)
    assert clean is None and "not found by a research tool" in problem and "wikipedia" in problem
    # an item with no link; nothing found at all
    problem, _ = connections.check_spec(spec(after=[{k: v for k, v in ITEM.items() if k != "url"}]), None)
    assert "needs a title, a url" in problem
    assert connections.check_spec(spec(), None)[0] == "The connections have no items: search before showing them."
    # kept of an item: a quote only for an echo, DIFFERS only for an interpretation
    both = {**ITEM, "differs": True, "quote": "q"}
    _, clean = connections.check_spec(spec(interpretations=[both], echoes=[both]), None)
    assert clean["groups"]["interpretations"][0]["differs"] is True
    assert clean["groups"]["echoes"][0] == {**clean["groups"]["echoes"][0], "differs": False, "quote": "q"}


def test_the_agent_finds_then_shows_and_a_made_up_link_is_refused(monkeypatch, book):
    use_connector(
        monkeypatch,
        [{"type": "tool_call", "id": "t1", "name": "citations_of", "input": {"paper_id": PAPER}}, END],
        [{"type": "tool_call", "id": "t2", "name": "show_connections",
          "input": spec(echoes=[{**ITEM, "url": "https://example.org/made-up"}])}, END],
        [{"type": "tool_call", "id": "t3", "name": "show_connections",
          "input": spec(echoes=[{**ITEM, "quote": "The first is Turing instability."}])}, END],
        [{"type": "text_delta", "text": "One echo, thinly."}, END],
    )
    patch_get(monkeypatch, {"works/W1980661496": {"doi": DOI_PAGE}})
    the_s2(monkeypatch)
    events = chat("find its connections", book["id"])
    got = results(events, "show_connections")
    assert got[0]["error"].startswith("These links were not found")
    assert got[1]["ok"] and got[1]["shown"]["groups"]["echoes"][0]["url"] == ITEM["url"]
    assert events[-1] == {"type": "done", "stop_reason": "end_turn"}


def test_a_catalogue_out_of_reach_is_the_tools_result_not_a_crash(monkeypatch, book):
    use_connector(
        monkeypatch,
        [{"type": "tool_call", "id": "t1", "name": "find_paper", "input": {"title": "x"}}, END],
        [{"type": "text_delta", "text": "The catalogues are down."}, END],
    )
    def down(url, params, headers=None):
        raise research.Unavailable("The catalogue could not be reached")
    monkeypatch.setattr(research, "_get", down)
    events = chat("connections?", book["id"])
    assert "could not be asked" in results(events, "find_paper")[0]["error"]
    assert events[-1]["stop_reason"] == "end_turn"


def test_the_research_tools_need_the_open_book(monkeypatch, book):
    connector = use_connector(monkeypatch, [{"type": "text_delta", "text": "ok"}, END])
    chat("hi", book["id"])
    assert {"find_paper", "search_research", "citations_of", "references_of", "show_connections"} <= {
        t["name"] for t in connector.tools[0]
    }
    chat("hi", None)  # no book open: none of them is offered
    assert not {"find_paper", "show_connections"} & {t["name"] for t in connector.tools[-1]}


# ---- kept as cards ----


def a_note(book, page=2) -> dict:
    return library.add_highlight(book, page, [[72, 90, 40, 10]], "Turing instability", "")


def test_a_connection_is_kept_as_a_card_on_its_note_and_exported(book):
    note = a_note(book)
    memory = pathlib.Path(book["agents_md_path"])
    memory.parent.mkdir(exist_ok=True)
    memory.write_text(agents_md.render_template("Morphogenesis", "Turing", 3, []))
    kept = client.post(
        f"/api/books/{book['id']}/connections",
        json={"note": note["id"], "category": "echoes", "item": ITEM},
    )
    assert kept.status_code == 201, kept.text
    got = kept.json()
    assert got["note"] == note["number"] and got["page"] == 2 and got["category"] == "echoes"
    listed = client.get(f"/api/books/{book['id']}/connections").json()
    assert [c["id"] for c in listed] == [got["id"]] and listed[0]["title"] == ITEM["title"]
    # the memory's card table lists it, and so does the exported notes file
    assert "| echo | A three-dimensional model |" in pathlib.Path(book["agents_md_path"]).read_text()
    notes_file = pathlib.Path(client.post(f"/api/books/{book['id']}/notes.md").json()["path"]).read_text()
    assert "- Echo: [A three-dimensional model](https://doi.org/10.1000/x) · A. B. Smith · 2026 — Quotes the instability." in notes_file
    # its note gone: the connection stays, on no note
    assert client.delete(f"/api/books/{book['id']}/highlights/{note['id']}").status_code == 204
    assert client.get(f"/api/books/{book['id']}/connections").json()[0]["note"] is None
    assert client.delete(f"/api/books/{book['id']}/connections/{got['id']}").status_code == 204
    assert client.get(f"/api/books/{book['id']}/connections").json() == []


def test_a_connection_needs_a_real_note_and_one_of_the_four_groups(book):
    a_note(book)
    url = f"/api/books/{book['id']}/connections"
    assert client.post(url, json={"note": "nope", "category": "echoes", "item": ITEM}).status_code == 404
    assert client.post(url, json={"category": "sideways", "item": ITEM}).status_code == 422
    assert client.post(url, json={"category": "after", "item": {**ITEM, "year": "soon"}}).status_code == 422


def test_a_connection_on_no_note_takes_the_page_the_reader_is_on(book):
    client.post("/api/reader/state", json={"page": 3, "page_count": 3, "zoom": 1, "mode": "single", "title": "t"})
    kept = client.post(
        f"/api/books/{book['id']}/connections", json={"category": "after", "item": ITEM}
    ).json()
    assert kept["page"] == 3 and kept["note"] is None
    # read back from the cards, as a reopen does
    read = library._connections(library.get_book(book["id"]))
    assert [c["id"] for c in read] == [kept["id"]] and read[0]["why"] == ITEM["why"]
