"""Saved highlights: a note card beside the PDF, its anchor in SQLite. Synthetic PDFs."""

from fastapi.testclient import TestClient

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
