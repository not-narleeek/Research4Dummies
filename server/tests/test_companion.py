"""The proactive companion: one offer on a page the map says is hard, or one left
with an open question; none on a straight read, none without a memory file."""

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import agents_md, companion
from app.main import app
from tests.test_agent import ANSWER_TURN, chat, use_connector

HOTSPOTS = """p. 8: Proposition 1 is the core result; everything downstream follows from it.
  pp. 10, 19: automation is a dominant strategy.
  pp. 36-53 (Section A): proofs.
  No page named here: not an entry.
"""


client = TestClient(app)


@pytest.fixture(autouse=True)
def forget_offers():
    companion._offered.clear()


def book_with_memory(folder, make_pdf, import_folder, *, hotspots: str = HOTSPOTS, threads: str = "", where="") -> dict:
    root = folder / where if where else folder
    root.mkdir(exist_ok=True)
    path = root / "book.pdf"
    make_pdf(path, title="The trap", author="Falk", pages=40)
    book = import_folder(root)["added"][0]
    (root / "book.r4d").mkdir()
    text = agents_md.render_template("The trap", "Falk", 40, [])
    text = agents_md.replace_map_key(text, "hotspots", hotspots)
    text = agents_md.replace_section(text, "Open threads", threads)
    (root / "book.r4d" / "AGENTS.md").write_text(text)
    return book


def offer(book: dict, page: int) -> dict | None:
    response = client.get(f"/api/books/{book['id']}/companion", params={"page": page})
    assert response.status_code == 200
    return response.json()


def the_threads(book: dict) -> list[str]:
    return [line for line in agents_md.read(Path(book["agents_md_path"])).split("## Open threads")[1].splitlines() if line.strip()]


def test_a_page_the_map_names_is_offered_with_its_reason(folder, make_pdf, import_folder):
    book = book_with_memory(folder, make_pdf, import_folder)
    got = offer(book, 8)
    assert got["kind"] == "hotspot" and got["page"] == 8
    assert "Proposition 1" in got["text"]
    assert got["message"] == (
        "Explain page 8: Proposition 1 is the core result; everything downstream follows from it. "
        "Read the page first; the intuition before the detail."
    )
    # what the map names, entry by entry: a listed page, a range, and a line with no page
    assert companion.hotspots(agents_md.read(Path(book["agents_md_path"]))) == [
        ({8}, "Proposition 1 is the core result; everything downstream follows from it."),
        ({10, 19}, "automation is a dominant strategy."),
        (set(range(36, 54)), "(Section A): proofs."),
    ]


def test_the_narrowest_entry_wins(folder, make_pdf, import_folder):
    book = book_with_memory(folder, make_pdf, import_folder)
    # two minutes apart: the gap rule does not decide this one
    companion._offered.clear()
    assert "Proposition 1" in offer(book, 8)["text"]


def test_a_plain_page_is_no_offer_and_costs_nothing(folder, make_pdf, import_folder):
    book = book_with_memory(folder, make_pdf, import_folder)
    assert offer(book, 9) is None
    assert offer(book, 5) is None
    # a page never offered does not use up the gap
    assert offer(book, 10) is not None


def test_one_offer_every_two_minutes_however_many_hard_pages(folder, monkeypatch, make_pdf, import_folder):
    book = book_with_memory(folder, make_pdf, import_folder)
    clock = [1000.0]
    monkeypatch.setattr(companion.time, "monotonic", lambda: clock[0])
    assert offer(book, 8) is not None
    assert offer(book, 10) is None  # 0 s later
    clock[0] += companion.MIN_GAP - 1
    assert offer(book, 10) is None
    clock[0] += 1
    assert "Explain page 10: automation is a dominant strategy. Read the page first;" in offer(book, 10)[
        "message"
    ]
    # another document is not held back by this one's offer
    other = book_with_memory(folder, make_pdf, import_folder, where="other")
    assert offer(other, 8) is not None


def test_no_memory_file_no_offer(folder, make_pdf, import_folder):
    make_pdf(folder / "book.pdf", title="The trap", author="", pages=40)
    book = import_folder(folder)["added"][0]
    assert offer(book, 8) is None
    # a file whose hotspots were never mapped
    mapped = book_with_memory(folder, make_pdf, import_folder, where="mapped", hotspots="not mapped yet")
    assert offer(mapped, 8) is None


def test_an_open_question_on_the_page_comes_first(folder, make_pdf, import_folder):
    book = book_with_memory(folder, make_pdf, import_folder, threads="- p. 8: why is the loss diluted?\n")
    got = offer(book, 8)
    assert got == {
        "kind": "thread",
        "page": 8,
        "text": "why is the loss diluted?",
        "message": "why is the loss diluted?",
    }


def test_a_typed_question_is_an_open_thread_until_its_answer_is_kept(folder, monkeypatch, make_pdf, import_folder):
    make_pdf(folder / "book.pdf", title="The trap", author="", pages=40)
    book = import_folder(folder)["added"][0]
    assert not companion.open_thread(book, 3, "why?")  # no memory file yet
    (folder / "book.r4d").mkdir()
    (folder / "book.r4d" / "AGENTS.md").write_text(agents_md.render_template("The trap", "", 40, []))
    use_connector(monkeypatch, ANSWER_TURN, ANSWER_TURN)
    client.post("/api/reader/state", json={"page": 3, "page_count": 40, "zoom": 1, "mode": "single", "title": "t"})
    chat("why does it hold?", book=book["id"], thread=True)
    chat("and now?", book=book["id"])  # a button's prefilled question: not a thread
    assert the_threads(book) == ["- p. 3: why does it hold?"]
    # asked again, or in other words: still the one thread
    assert not companion.open_thread(book, 3, "why does it hold?")
    assert not companion.open_thread(book, 3, "@No.2   ")
    assert the_threads(book) == ["- p. 3: why does it hold?"]

    kept = client.post(
        "/api/agent/answers",
        json={"book": book["id"], "question": "why does it hold?", "answer": "because."},
    )
    assert kept.status_code == 201
    assert the_threads(book) == []
    assert not companion.close_thread(book, "never asked")


def test_old_threads_give_way_beyond_twelve(folder, make_pdf, import_folder):
    book = book_with_memory(folder, make_pdf, import_folder)
    before = agents_md.read(Path(book["agents_md_path"]))
    for n in range(1, 15):
        companion.open_thread(book, n, f"q{n}")
    lines = the_threads(book)
    assert lines == [f"- p. {n}: q{n}" for n in range(3, 15)]
    # only that section changed
    after = agents_md.read(Path(book["agents_md_path"]))
    assert after.split("## Open threads")[0] == before.split("## Open threads")[0]
