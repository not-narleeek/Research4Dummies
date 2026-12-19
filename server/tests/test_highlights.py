"""Saved highlights: a note card beside the PDF, its anchor in SQLite, the notes file
they export to. Synthetic PDFs."""

from fastapi.testclient import TestClient

from app import library
from app.main import app

client = TestClient(app)


def capture(book, **fields):
    body = {"page": 1, "quads": [[72.0, 100.5, 120.0, 11.0]], "quote": "Zygote", "thought": ""}
    return client.post(f"/api/books/{book['id']}/highlights", json={**body, **fields})


def test_a_saved_highlight_is_a_card_beside_the_pdf_and_an_anchor(folder, make_pdf, import_folder):
    make_pdf(folder / "book.pdf", title="Book", pages=5)
    book = import_folder(folder)["added"][0]

    resp = capture(
        book,
        page=2,
        quads=[[72.0, 100.5, 120.0, 11.0], [72.0, 114.0, 80.0, 11.0]],
        quote="MORPHOGENESIS",
        thought="what does this mean?",
    )

    assert resp.status_code == 201
    saved = resp.json()
    assert saved["number"] == 1
    assert saved["card"] == "cards/0001-morphogenesis.md"
    card = folder / "book.r4d" / "cards" / "0001-morphogenesis.md"
    assert card.read_text() == (
        "---\nid: 1\npage: 2\nkind: capture\nquote: \"MORPHOGENESIS\"\n"
        f"created: {saved['created_at']}\n---\n\n> MORPHOGENESIS\n\nwhat does this mean?\n"
    )

    assert client.get(f"/api/books/{book['id']}/highlights").json() == [saved]
    assert (saved["page"], saved["quads"], saved["quote"], saved["thought"]) == (
        2,
        [[72.0, 100.5, 120.0, 11.0], [72.0, 114.0, 80.0, 11.0]],
        "MORPHOGENESIS",
        "what does this mean?",
    )


def test_cards_are_numbered_in_order_and_keep_awkward_quotes(folder, make_pdf, import_folder):
    make_pdf(folder / "book.pdf", title="Book")
    book = import_folder(folder)["added"][0]
    awkward = 'She said: "it\'s\nbroken" — really'

    assert capture(book, quote=awkward, thought="why?").status_code == 201
    assert capture(book, quote="hello").status_code == 201

    listed = client.get(f"/api/books/{book['id']}/highlights").json()
    assert [(h["number"], h["card"], h["thought"]) for h in listed] == [
        (2, "cards/0002-hello.md", ""),
        (1, "cards/0001-she-said-it-s.md", "why?"),
    ]
    # the note is read back from the card, so the reader may edit it there
    assert listed[1]["quote"] == awkward


def test_the_card_is_the_source_of_the_note(folder, make_pdf, import_folder):
    make_pdf(folder / "book.pdf", title="Book")
    book = import_folder(folder)["added"][0]
    saved = capture(book, thought="first thought").json()

    card = folder / "book.r4d" / saved["card"]
    card.write_text(card.read_text().replace("first thought", "a better thought"))

    assert client.get(f"/api/books/{book['id']}/highlights").json()[0]["thought"] == "a better thought"


def test_invalid_highlights_are_rejected(folder, make_pdf, import_folder):
    make_pdf(folder / "book.pdf", title="Book", pages=5)
    book = import_folder(folder)["added"][0]

    assert capture(book, page=6).status_code == 422  # beyond the end of the book
    assert capture(book, quads=[]).status_code == 422
    assert capture(book, quads=[[1.0, 2.0, 3.0]]).status_code == 422
    assert capture(book, quote="   ").status_code == 422
    assert capture({"id": "nope"}).status_code == 404


def test_removing_a_highlight_deletes_its_card(folder, make_pdf, import_folder):
    make_pdf(folder / "book.pdf", title="Book")
    book = import_folder(folder)["added"][0]
    saved = capture(book).json()
    card = folder / "book.r4d" / saved["card"]
    assert card.is_file()

    assert client.delete(f"/api/books/{book['id']}/highlights/{saved['id']}").status_code == 204

    assert not card.exists()
    assert client.get(f"/api/books/{book['id']}/highlights").json() == []
    assert client.delete(f"/api/books/{book['id']}/highlights/{saved['id']}").status_code == 404


def test_removing_a_book_forgets_its_anchors_but_keeps_the_note_cards(folder, make_pdf, import_folder):
    make_pdf(folder / "book.pdf", title="Book")
    book = import_folder(folder)["added"][0]
    saved = capture(book).json()
    card = folder / "book.r4d" / saved["card"]

    assert client.delete(f"/api/books/{book['id']}").status_code == 204

    # the notes belong to the reader, not to the library: they stay with the PDF
    assert card.is_file()
    # ... and a later import keeps numbering after them instead of overwriting
    again = import_folder(folder)["added"][0]
    assert capture(again).json()["number"] == 2
    assert card.read_text().startswith("---\nid: 1\n")


def test_notes_are_exported_into_one_file_beside_the_pdf(
    folder, make_pdf, import_folder, monkeypatch
):
    title = "Flocks, Herds, and Schools: A Distributed Behavioral Model"
    make_pdf(folder / "book.pdf", title=title, author="Craig W. Reynolds", pages=5)
    book = import_folder(folder)["added"][0]
    notes_file = folder / "book.r4d" / "flocks-herds-and-schools-a-distributed-behavioral-model.notes.md"
    monkeypatch.setattr(library, "_now", lambda: "2026-12-19T10:00:00.000000Z")

    # nothing to export yet, and nothing to download
    assert client.post(f"/api/books/{book['id']}/notes.md").status_code == 422
    assert client.get(f"/api/books/{book['id']}/notes.md").status_code == 404
    assert client.get("/api/books").json()[0]["notes_file"] is None

    capture(book, page=2, quote="first\nline two", thought="why?")
    capture(book, page=2, quote="later")
    capture(book, page=1, quote="earlier")

    assert client.post(f"/api/books/{book['id']}/notes.md").json() == {
        "path": str(notes_file),
        "file": notes_file.name,
        "notes": 3,
        "answers": 0,
    }
    # reading order: by page, then by note number
    assert notes_file.read_text() == (
        f"# {title}\n\n*Craig W. Reynolds*\n\n3 notes · exported 2026-12-19\n\n"
        "## No. 3 · p. 1\n\n> earlier\n\n---\n\n"
        "## No. 1 · p. 2\n\n> first\n> line two\n\nwhy?\n\n---\n\n"
        "## No. 2 · p. 2\n\n> later\n"
    )
    assert client.get("/api/books").json()[0]["notes_file"] == notes_file.name

    download = client.get(f"/api/books/{book['id']}/notes.md")
    assert download.status_code == 200
    assert download.content == notes_file.read_bytes()
    assert download.headers["content-disposition"] == f'attachment; filename="{notes_file.name}"'

    # a note deleted afterwards leaves the file on the next export
    gone = next(h for h in client.get(f"/api/books/{book['id']}/highlights").json() if h["quote"] == "later")
    client.delete(f"/api/books/{book['id']}/highlights/{gone['id']}")
    assert client.post(f"/api/books/{book['id']}/notes.md").json()["notes"] == 2
    assert "> later" not in notes_file.read_text()


def test_a_figure_is_captured_by_its_box_and_the_text_inside_it(folder, make_pdf, import_folder):
    make_pdf(folder / "book.pdf", title="Book")
    book = import_folder(folder)["added"][0]

    resp = capture(book, quads=[[40.0, 200.0, 260.0, 140.0]], quote="Figure 1: a wave", figure=True)
    assert resp.status_code == 201
    saved = resp.json()
    assert saved["figure"] is True
    assert saved["card"] == "cards/0001-figure-1-a-wave.md"
    assert client.get(f"/api/books/{book['id']}/highlights").json() == [saved]

    # a figure without words is still a note; a passage without words is not a note
    assert capture(book, quote="", figure=True, quads=[[40, 300, 50, 50]]).json()["quote"] == "[Figure]"
    assert capture(book, quote="").status_code == 422
    assert capture(book, quads=[[40, 300, 0, 50]]).status_code == 422
