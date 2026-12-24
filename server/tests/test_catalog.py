"""The catalog over the library: projects a paper sits in several of, tags, pins, the
year a paper was made, a file that moved (found again, and no resume target until it
is), search over saved notes, a project's bibliography, and what the clipboard adds."""

import sys
from pathlib import Path

import pymupdf
from fastapi.testclient import TestClient

from app import library
from app.main import app

client = TestClient(app)


def _one(folder, make_pdf, import_folder, name="paper.pdf", **what):
    """Import a folder holding the one PDF `make_pdf` made; return it."""
    make_pdf(folder / name, **what)
    return import_folder(folder)["added"][0]


def _added(folder, make_pdf, name, **what):
    """Make one PDF and register it on its own ("Open…")."""
    path = make_pdf(folder / name, **what)
    book = client.post("/api/books", json={"path": str(path)})
    assert book.status_code == 201, book.text
    return book.json()


def _note(book: dict, quote: str, thought: str = "") -> None:
    saved = client.post(
        f"/api/books/{book['id']}/highlights",
        json={"page": 1, "quads": [[10, 10, 120, 16]], "quote": quote, "thought": thought},
    )
    assert saved.status_code == 201, saved.text


def test_a_paper_sits_in_several_projects_and_once_in_the_list(folder, make_pdf, import_folder):
    turing = _one(folder, make_pdf, import_folder, "turing.pdf", title="Morphogenesis")
    sims = _added(folder, make_pdf, "sims.pdf", title="Evolving Virtual Creatures")
    thesis = client.post("/api/projects", json={"name": "Thesis"}).json()
    alife = client.post("/api/projects", json={"name": "ALife", "color": "#8fbf8f"}).json()
    assert (thesis["color"], alife["color"]) == (library.PROJECT_COLORS[0], "#8fbf8f")

    both = client.put(f"/api/books/{turing['id']}/projects", json={"project_ids": [thesis["id"], alife["id"]]})
    assert both.status_code == 200
    assert [p["name"] for p in both.json()["projects"]] == ["Thesis", "ALife"]
    client.put(f"/api/books/{sims['id']}/projects", json={"project_ids": [alife["id"]]})

    books = client.get("/api/books").json()
    assert len(books) == 2  # once each, whatever they are filed under
    by_id = {b["id"]: b for b in books}
    assert {p["name"] for p in by_id[turing["id"]]["projects"]} == {"Thesis", "ALife"}
    assert [p["name"] for p in by_id[sims["id"]]["projects"]] == ["ALife"]
    assert [(p["name"], p["paper_count"], p["note_count"]) for p in client.get("/api/projects").json()] == [
        ("Thesis", 1, 0),
        ("ALife", 2, 0),
    ]
    assert client.put(f"/api/books/{turing['id']}/projects", json={"project_ids": ["nope"]}).status_code == 422
    assert client.put("/api/books/nope/projects", json={"project_ids": []}).status_code == 404


def test_a_project_is_renamed_recoloured_and_deleted_without_its_papers(folder, make_pdf, import_folder):
    paper = _one(folder, make_pdf, import_folder, "paper.pdf", title="Paper")
    project = client.post("/api/projects", json={"name": "  Draft  "}).json()
    assert project["name"] == "Draft"
    client.put(f"/api/books/{paper['id']}/projects", json={"project_ids": [project["id"]]})

    changed = client.patch(f"/api/projects/{project['id']}", json={"name": "Thesis", "color": "#7fa6c9"})
    assert (changed.json()["name"], changed.json()["color"]) == ("Thesis", "#7fa6c9")
    assert [p["name"] for p in client.get(f"/api/books/{paper['id']}").json()["projects"]] == ["Thesis"]
    assert client.post("/api/projects", json={"name": "   "}).status_code == 422
    assert client.post("/api/projects", json={"name": "X", "color": "#ff00ff"}).status_code == 422
    assert client.patch("/api/projects/nope", json={"name": "Y"}).status_code == 404

    assert client.delete(f"/api/projects/{project['id']}").status_code == 204
    assert client.get("/api/projects").json() == []
    kept = client.get(f"/api/books/{paper['id']}").json()
    assert (kept["title"], kept["projects"]) == ("Paper", [])
    assert client.delete(f"/api/projects/{project['id']}").status_code == 404


def test_tags_are_trimmed_shared_and_forgotten_when_no_paper_carries_them(folder, make_pdf, import_folder):
    a = _one(folder, make_pdf, import_folder, "a.pdf", title="A")
    b = _added(folder, make_pdf, "b.pdf", title="B")

    tagged = client.put(f"/api/books/{a['id']}/tags", json={"tags": ["  Methods ", "methods", "", "edge of chaos"]})
    assert tagged.status_code == 200
    assert tagged.json()["tags"] == ["edge of chaos", "Methods"]  # a to z, whatever the case
    assert client.put(f"/api/books/{b['id']}/tags", json={"tags": ["METHODS"]}).json()["tags"] == ["Methods"]

    assert client.put(f"/api/books/{a['id']}/tags", json={"tags": []}).json()["tags"] == []
    assert client.get(f"/api/books/{b['id']}").json()["tags"] == ["Methods"]  # kept where it is carried
    assert client.put(f"/api/books/{a['id']}/tags", json={"tags": ["x" * 41]}).status_code == 422
    client.put(f"/api/books/{b['id']}/tags", json={"tags": []})

    with library._db() as con:
        assert con.execute("SELECT COUNT(*) FROM tags").fetchone()[0] == 0


def test_a_paper_can_be_renamed_edited_and_pinned(folder, make_pdf, import_folder):
    paper = _one(folder, make_pdf, import_folder, "draft.pdf")  # no metadata: titled by its file
    assert paper["title"] == "draft" and paper["pinned"] is False
    _note(paper, "a passage")
    assert client.post(f"/api/books/{paper['id']}/notes.md").status_code == 200
    assert library.notes_path(paper).is_file()  # `<pdf>.r4d/<slug>.notes.md`

    renamed = client.patch(
        f"/api/books/{paper['id']}",
        json={"title": "Anteproyecto de tesis", "author": "A. Perez", "year": 2024, "pinned": True},
    )
    assert renamed.status_code == 200
    book = renamed.json()
    assert (book["title"], book["author"], book["year"], book["pinned"], book["note_count"]) == (
        "Anteproyecto de tesis", "A. Perez", 2024, True, 1,
    )
    assert library.notes_path(book).is_file()  # the notes followed the new name
    assert not library.notes_path(paper).exists()

    assert client.patch(f"/api/books/{paper['id']}", json={"title": "   "}).status_code == 422
    assert client.patch(f"/api/books/{paper['id']}", json={"year": 12345}).status_code == 422
    cleared = client.patch(f"/api/books/{paper['id']}", json={"year": None}).json()
    assert (cleared["year"], cleared["title"], cleared["pinned"]) == (None, "Anteproyecto de tesis", True)
    assert client.patch("/api/books/nope", json={"title": "x"}).status_code == 404


def test_the_year_comes_from_the_file_and_a_library_from_before_gets_it(folder, make_pdf, import_folder):
    named = _one(folder, make_pdf, import_folder, "Turing 1952 - morphogenesis.pdf", title="Morphogenesis")
    assert named["year"] == 1952

    path = make_pdf(folder / "dated.pdf", title="Dated")
    tmp = folder / "dated.tmp"
    with pymupdf.open(path) as doc:
        doc.set_metadata({**doc.metadata, "creationDate": "D:20090301120000Z"})
        doc.save(tmp)
    tmp.replace(path)
    dated = client.post("/api/books", json={"path": str(path)})
    assert dated.status_code == 201
    dated = dated.json()
    plain = _added(folder, make_pdf, "plain.pdf", title="Plain")
    assert (dated["year"], plain["year"]) == (2009, None)  # what the file says comes first

    with library._db() as con:  # a library made before years were kept
        con.execute("UPDATE books SET year = NULL")
    years = {b["title"]: b["year"] for b in client.get("/api/books").json()}
    assert years == {"Morphogenesis": 1952, "Dated": 2009, "Plain": None}
    with library._db() as con:
        stored = dict(con.execute("SELECT title, year FROM books").fetchall())
    assert stored["Plain"] == 0  # looked at once, and not opened again for it


def test_a_missing_file_is_no_resume_target_until_it_is_relinked(folder, make_pdf, import_folder, tmp_path):
    make_pdf(folder / "gone.pdf", title="Gone", pages=10)
    make_pdf(folder / "kept.pdf", title="Kept", pages=4)
    gone, kept = import_folder(folder)["added"]
    client.put(f"/api/books/{gone['id']}/progress", json={"page": 7})
    client.put(f"/api/books/{kept['id']}/progress", json={"page": 2})
    assert client.get("/api/books/current").json()["book"]["title"] == "Kept"  # read most recently

    (folder / "gone.pdf").unlink()
    assert client.get(f"/api/books/{gone['id']}").json()["missing"] is True
    assert client.get(f"/api/books/{gone['id']}/file").status_code == 410
    assert client.get("/api/books/current").json()["book"]["title"] == "Kept"  # gone is no resume target

    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    moved = make_pdf(elsewhere / "moved.pdf", title="", pages=12)
    relink = client.post(f"/api/books/{gone['id']}/relink", json={"path": str(moved)})
    assert relink.status_code == 200
    book = relink.json()
    assert (book["missing"], book["path"], book["title"], book["page_count"], book["last_page"]) == (
        False, str(moved.resolve()), "Gone", 12, 7,
    )
    assert client.get(book["cover_url"]).status_code == 200  # the covers were drawn again

    assert client.post(f"/api/books/{gone['id']}/relink", json={"path": str(tmp_path / "nope.pdf")}).status_code == 404
    (tmp_path / "text.pdf").write_text("nope")
    assert client.post(f"/api/books/{gone['id']}/relink", json={"path": str(tmp_path / "text.pdf")}).status_code == 422
    assert client.post(f"/api/books/{gone['id']}/relink", json={"path": str(kept["path"])}).status_code == 409
    assert client.post("/api/books/nope/relink", json={"path": str(moved)}).status_code == 404

    short = make_pdf(elsewhere / "short.pdf", title="Short", pages=3)
    assert client.post(f"/api/books/{gone['id']}/relink", json={"path": str(short)}).json()["last_page"] == 3


def test_search_reaches_into_saved_notes(folder, make_pdf, import_folder):
    one = _one(folder, make_pdf, import_folder, "one.pdf", title="One")
    two = _added(folder, make_pdf, "two.pdf", title="Two")
    _note(one, "The zygote is the start", thought="why a zygote?")

    assert client.get("/api/books/search", params={"q": "zygote"}).json() == {"ids": [one["id"]]}
    assert client.get("/api/books/search", params={"q": "ZYGOTE why"}).json() == {"ids": [one["id"]]}
    assert client.get("/api/books/search", params={"q": "zygote elsewhere"}).json() == {"ids": []}
    assert client.get("/api/books/search", params={"q": "   "}).json() == {"ids": []}
    assert one["id"] != two["id"]


def test_a_project_exports_its_papers_as_bibtex_and_markdown(folder, make_pdf, import_folder):
    import re

    a = _one(folder, make_pdf, import_folder, "a.pdf", title="Flocks, herds & schools: a 50% account", author="Craig W. Reynolds")
    b = _added(folder, make_pdf, "b.pdf", title="Flocks", author="B. Reynolds")
    c = _added(folder, make_pdf, "c.pdf", title="Untitled thing")
    for book, year in ((a, 1952), (b, 1987), (c, 1987)):
        assert client.patch(f"/api/books/{book['id']}", json={"year": year}).status_code == 200
    project = client.post("/api/projects", json={"name": "Behaviour"}).json()
    client.put(f"/api/books/{a['id']}/projects", json={"project_ids": [project["id"]]})
    client.put(f"/api/books/{b['id']}/projects", json={"project_ids": [project["id"]]})
    client.put(f"/api/books/{c['id']}/projects", json={"project_ids": [project["id"]]})

    bib = client.get(f"/api/projects/{project['id']}/bibliography")
    assert bib.status_code == 200
    assert bib.headers["content-type"].startswith("application/x-bibtex")
    assert "attachment" in bib.headers["content-disposition"] and "Behaviour.bib" in bib.headers["content-disposition"]
    assert "@misc{reynolds1987flocks," in bib.text
    assert "title = {Flocks, herds \\& schools: a 50\\% account}" in bib.text
    assert "author = {Craig W. Reynolds}" in bib.text and "year = {1987}" in bib.text
    assert f"file = {{{a['path']}}}" in bib.text
    keys = re.findall(r"@misc\{([^,]+),", bib.text)
    assert len(keys) == len(set(keys)) == 3  # two Reynolds papers, still distinct keys

    md = client.get(f"/api/projects/{project['id']}/bibliography", params={"format": "md"})
    assert md.status_code == 200
    assert md.text.splitlines()[0] == "# Behaviour"
    assert "- Craig W. Reynolds (1952). *Flocks, herds & schools: a 50% account*." in md.text
    assert f"  `{a['path']}`" in md.text
    assert client.get(f"/api/projects/{project['id']}/bibliography", params={"format": "docx"}).status_code == 422
    assert client.get("/api/projects/nope/bibliography").status_code == 404


def test_the_clipboard_adds_paths_folders_and_arxiv_links(monkeypatch, folder, make_pdf, tmp_path):
    single = make_pdf(tmp_path / "single.pdf", title="Single")
    pile = tmp_path / "pile"
    pile.mkdir()
    make_pdf(pile / "p1.pdf", title="P1")
    (pile / "readme.txt").write_text("not a pdf")
    downloads = tmp_path / "downloads"
    downloads.mkdir()  # the dialog picks an existing folder
    fetched = []

    def fake_fetch(url: str) -> bytes:
        fetched.append(url)
        return make_pdf(tmp_path / "fetched.pdf", pages=5).read_bytes()

    monkeypatch.setattr(library, "_fetch", fake_fetch)
    text = (
        f'"{single}"\n{pile}\n1512.00123\nhttps://arxiv.org/pdf/1706.03762v7\n'
        "10.1145/3292500.3329390\n"
        f"{single}\n\n"
    )
    result = client.post("/api/books/clipboard", json={"text": text, "download_dir": str(downloads)})
    assert result.status_code == 200
    body = result.json()
    assert [b["title"] for b in body["added"]] == ["Single", "P1", "1512.00123", "1706.03762"]
    assert fetched == ["https://arxiv.org/pdf/1512.00123", "https://arxiv.org/pdf/1706.03762"]
    assert (downloads / "1512.00123.pdf").is_file()
    assert [(e["line"], e["reason"]) for e in body["errors"]] == [
        (5, "Not a path on this computer, an arXiv id or a link"),
        (6, "Already in the library"),
    ]

    # a link needs somewhere to land, and what lands has to be a PDF
    no_dir = client.post("/api/books/clipboard", json={"text": "2301.00001"})
    assert no_dir.json() == {"added": [], "errors": [{"line": 1, "reason": "Needs a folder to save downloads into"}]}
    assert client.post(
        "/api/books/clipboard", json={"text": "/x", "download_dir": str(tmp_path / "no-such-dir")}
    ).status_code == 400
    monkeypatch.setattr(library, "_fetch", lambda url: b"<html>not a paper</html>")
    bad = client.post("/api/books/clipboard", json={"text": "2301.00002", "download_dir": str(downloads)})
    assert bad.json()["errors"] == [{"line": 1, "reason": "What came back is not a PDF"}]


def test_removing_a_paper_takes_its_membership_and_tags_with_it(folder, make_pdf, import_folder):
    paper = _one(folder, make_pdf, import_folder, "paper.pdf", title="Paper")
    project = client.post("/api/projects", json={"name": "Thesis"}).json()
    client.put(f"/api/books/{paper['id']}/projects", json={"project_ids": [project["id"]]})
    client.put(f"/api/books/{paper['id']}/tags", json={"tags": ["methods"]})

    assert client.delete(f"/api/books/{paper['id']}").status_code == 204
    assert client.get("/api/projects").json()[0]["paper_count"] == 0
    with library._db() as con:
        assert con.execute("SELECT COUNT(*) FROM book_projects").fetchone()[0] == 0
        assert con.execute("SELECT COUNT(*) FROM tags").fetchone()[0] == 0


def test_the_desktop_is_asked_to_show_a_file_or_open_the_notes(monkeypatch, folder, make_pdf, import_folder):
    if sys.platform == "win32":
        import pytest

        pytest.skip("the test asserts the Unix launcher")
    paper = _one(folder, make_pdf, import_folder, "paper.pdf", title="Paper")
    launched: list[tuple[str, ...]] = []
    monkeypatch.setattr(library, "_launch", lambda *command: launched.append(command))

    assert client.post(f"/api/books/{paper['id']}/reveal").json() == {"ok": True}
    expected = Path(paper["path"]).parent if sys.platform == "linux" else Path(paper["path"])
    assert launched[-1][-1] == str(expected)

    assert client.post(f"/api/books/{paper['id']}/notes.md/open").status_code == 404  # nothing exported yet
    _note(paper, "a passage")
    client.post(f"/api/books/{paper['id']}/notes.md")
    assert client.post(f"/api/books/{paper['id']}/notes.md/open").json() == {"ok": True}
    assert launched[-1][-1] == str(library.notes_path(paper))

    def broken(*command):
        raise RuntimeError("The desktop could not open it (No such file or directory)")

    monkeypatch.setattr(library, "_launch", broken)
    assert client.post(f"/api/books/{paper['id']}/reveal").status_code == 400
    assert client.post("/api/books/nope/reveal").status_code == 404
