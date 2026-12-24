"""Saved highlights: a note card beside the PDF, its anchor in SQLite, the notes file
they export to. Synthetic PDFs."""

import pymupdf
import pytest
from fastapi.testclient import TestClient

from app import connections, library, transcribe
from app.main import app
from app.routers import providers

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


def test_a_comment_is_put_on_a_kept_note_in_place_of_its_last_one(folder, make_pdf, import_folder):
    make_pdf(folder / "book.pdf", title="Book", pages=5)
    book = import_folder(folder)["added"][0]
    saved = capture(book).json()

    changed = client.put(
        f"/api/books/{book['id']}/highlights/{saved['id']}/thought", json={"thought": "a thought"}
    )
    replaced = client.put(
        f"/api/books/{book['id']}/highlights/{saved['id']}/thought", json={"thought": "a better one"}
    )

    assert changed.json()["thought"] == "a thought"
    assert replaced.json()["thought"] == "a better one"
    assert client.get(f"/api/books/{book['id']}/highlights").json()[0]["thought"] == "a better one"
    assert (folder / "book.r4d" / "cards" / "0001-zygote.md").read_text().endswith("> Zygote\n\na better one\n")
    unknown = client.put(
        f"/api/books/{book['id']}/highlights/{saved['id'][:-1]}x/thought", json={"thought": ""}
    )
    assert unknown.status_code == 404


def test_a_comment_on_an_equation_keeps_its_display_and_quote(folder, make_pdf, import_folder):
    make_pdf(folder / "book.pdf", title="Book")
    book = import_folder(folder)["added"][0]
    saved = capture(book, math=True, latex="x^2").json()

    changed = client.put(
        f"/api/books/{book['id']}/highlights/{saved['id']}/thought", json={"thought": "why?"}
    ).json()
    cleared = client.put(
        f"/api/books/{book['id']}/highlights/{saved['id']}/thought", json={"thought": "  "}
    ).json()

    assert (changed["thought"], changed["quote"], changed["latex"]) == ("why?", "Zygote", "x^2")
    assert (cleared["thought"], cleared["quote"]) == ("", "Zygote")
    assert (folder / "book.r4d" / "cards" / "0001-zygote.md").read_text() == (
        f"---\nid: 1\npage: 1\nkind: capture\nquote: \"Zygote\"\ncreated: {saved['created_at']}\n"
        "math: true\nlatex: \"x^2\"\nlatex_by: layer\n---\n\n$$x^2$$\n\n> Zygote\n"
    )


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


def test_an_equation_is_a_note_of_latex_rendered_not_a_picture(folder, make_pdf, import_folder):
    make_pdf(folder / "book.pdf", title="Book")
    book = import_folder(folder)["added"][0]
    fields = {"quads": [[120.0, 76.0, 75.0, 18.0]], "quote": "E = mc2 (3)"}

    saved = capture(book, **fields, math=True, latex="E = mc^{2}", thought="why?").json()
    assert (saved["math"], saved["latex"], saved["figure"], saved["thought"]) == (
        True, "E = mc^{2}", False, "why?",
    )
    assert saved["card"] == "cards/0001-e-mc2-3.md"
    card = folder / "book.r4d" / saved["card"]
    assert card.read_text() == (
        "---\nid: 1\npage: 1\nkind: capture\nquote: \"E = mc2 (3)\"\n"
        f"created: {saved['created_at']}\nmath: true\nlatex: \"E = mc^{{2}}\"\nlatex_by: layer\n---\n\n"
        "$$E = mc^{2}$$\n\n> E = mc2 (3)\n\nwhy?\n"
    )
    assert client.get(f"/api/books/{book['id']}/highlights").json() == [saved]
    client.post(f"/api/books/{book['id']}/notes.md")
    notes = (folder / "book.r4d" / "book.notes.md").read_text()
    assert "$$ E = mc^{2} $$" in notes and "> E = mc2 (3)" not in notes

    # an equation the layer gave no LaTeX for is kept all the same, without one
    bare = capture(book, quads=fields["quads"], math=True, quote="", thought="").json()
    assert (bare["math"], bare["latex"], bare["quote"]) == (True, None, "[Equation]")
    assert "math: true" in (folder / "book.r4d" / bare["card"]).read_text()
    # LaTeX belongs to an equation's note only; a passage is still its text
    assert capture(book, latex="x").status_code == 422
    assert capture(book, math=True, latex="   ", quads=[[120.0, 100.0, 75.0, 18.0]], quote=fields["quote"]).json()["latex"] is None


def test_an_equations_latex_is_corrected_by_the_agent_before_it_is_saved(
    folder, make_pdf, import_folder, monkeypatch
):
    make_pdf(folder / "book.pdf", title="Book")
    book = import_folder(folder)["added"][0]
    quads = [[120.0, 76.0, 75.0, 18.0]]
    first = r"\frac{\hat{R, R}}{2}"
    url = f"/api/books/{book['id']}/pages/1/equation/check"
    body = {"quads": quads, "latex": first, "text": "r_s = 1"}

    # no agent connected: the answer says so, and gives no LaTeX
    assert providers.get_active_connector() is None
    assert client.post(url, json=body).json() == {
        "latex": None, "checked": False, "detail": "No agent is connected.",
    }

    class Reader:
        def __init__(self, reply):
            self.reply = reply
            self.sent = None

        async def stream(self, messages, tools, system):
            self.sent = messages[0]["content"]
            yield {"type": "text_delta", "text": self.reply}
            yield {"type": "message_end", "stop_reason": "end_turn"}

    # the agent is sent the equation as the page prints it, and the first reading
    reader = Reader("$$\n\\frac{\\hat{R}, R}{2}\n$$")
    monkeypatch.setattr(providers, "get_active_connector", lambda: reader)
    answer = client.post(url, json=body).json()
    assert answer == {"latex": r"\frac{\hat{R}, R}{2}", "checked": True, "detail": ""}
    assert first in reader.sent[0]["text"] and "r_s = 1" in reader.sent[0]["text"]
    assert reader.sent[1]["type"] == "image"

    # an answer that is not one expression of LaTeX is not taken
    monkeypatch.setattr(providers, "get_active_connector", lambda: Reader("I cannot read this image."))
    answer = client.post(url, json=body).json()
    assert (answer["checked"], answer["latex"]) == (False, None)
    assert "not one expression" in answer["detail"]
    assert client.post(url, json={**body, "quads": []}).status_code == 422
    assert client.post(f"/api/books/{book['id']}/pages/99/equation/check", json=body).status_code == 404

    # the note is saved with the LaTeX the capture card showed, and who made it
    kept = capture(book, quads=quads, quote="r_s = 1", math=True, latex=r"\frac{\hat{R}, R}{2}", thought="")
    assert kept.json()["latex_by"] == "layer"
    corrected = capture(
        book, quads=quads, quote="r_s = 1", math=True, latex=r"\frac{\hat{R}, R}{2}",
        latex_by="agent", thought="",
    ).json()
    assert corrected["latex_by"] == "agent"
    card = (folder / "book.r4d" / corrected["card"]).read_text()
    assert 'latex: "\\\\frac{\\\\hat{R}, R}{2}"\nlatex_by: agent\n---\n\n$$\\frac{\\hat{R}, R}{2}$$\n' in card
    assert client.get(f"/api/books/{book['id']}/highlights").json()[0] == corrected
    # who made the LaTeX is said only when there is LaTeX
    assert capture(book, quads=quads, quote="", math=True, latex_by="agent").status_code == 422
    assert capture(book, quads=quads, quote="x", latex_by="agent").status_code == 422
    # the notes file prints the corrected LaTeX
    client.post(f"/api/books/{book['id']}/notes.md")
    assert "$$ \\frac{\\hat{R}, R}{2} $$" in (folder / "book.r4d" / "book.notes.md").read_text()


def test_an_agents_answer_is_taken_as_latex_only_when_it_is_one_expression():
    assert transcribe.clean_latex("  $$ x^{2} + 1 $$  ") == "x^{2} + 1"
    assert transcribe.clean_latex("```latex\n\\frac{a}{b}\n```\nDone.") == "\\frac{a}{b}"
    assert transcribe.clean_latex("\\[\n a \n\\]") == "a"
    assert transcribe.clean_latex("The equation is x = 1") is not None  # bare LaTeX is taken as it is
    assert transcribe.clean_latex("x^{2") is None  # unbalanced
    assert transcribe.clean_latex("a}b{") is None
    assert transcribe.clean_latex("$$x$$ and $$y$$") is None  # two displays
    assert transcribe.clean_latex("") is None
    assert transcribe.clean_latex("I cannot read this image.") is None  # words, not an equation
    assert transcribe.clean_latex(r"X_{valid}, y_{valid}") is not None
    assert transcribe.clean_latex(r"\{a\}") == r"\{a\}"  # escaped braces are not groups


def test_a_quote_carries_no_character_a_font_cannot_draw(folder, make_pdf, import_folder):
    """A pdfTeX text layer maps tall delimiters and the like onto control code points:
    in a note they show as boxes, and a NUL in a card makes it binary to other tools."""
    make_pdf(folder / "book.pdf", title="Book")
    book = import_folder(folder)["added"][0]

    saved = capture(book, quote="s αi −ℓᾱ \x00\x01 πi = Π0 + L").json()
    assert saved["quote"] == "s αi −ℓᾱ πi = Π0 + L"
    card = folder / "book.r4d" / saved["card"]
    assert all(c.isprintable() or c in "\n" for c in card.read_text(encoding="utf-8"))

    # a card written before quotes were cleaned reads clean too
    old = card.read_text(encoding="utf-8").replace("Π0", "\\u0012Π0")  # JSON-escaped, as written
    card.write_text(old, encoding="utf-8")
    assert client.get(f"/api/books/{book['id']}/highlights").json()[0]["quote"] == saved["quote"]


def test_a_notes_crop_is_its_passage_as_the_page_prints_it(folder, make_pdf, import_folder):
    make_pdf(folder / "book.pdf", title="Book", pages=5)
    book = import_folder(folder)["added"][0]
    saved = capture(book, quads=[[40.0, 100.0, 120.0, 11.0]]).json()
    url = f"/api/books/{book['id']}/highlights/{saved['id']}/crop"

    crop = client.get(url)
    assert crop.status_code == 200
    assert crop.headers["content-type"] == "image/png"
    # the box, the margin around it and crop_region's own, at twice the page's size
    pixmap = pymupdf.Pixmap(crop.content)
    assert (pixmap.width, pixmap.height) == ((120 + 12) * 2, (11 + 12) * 2)

    again = client.get(url, headers={"if-none-match": crop.headers["etag"]})
    assert again.status_code == 304
    assert client.get(f"/api/books/{book['id']}/highlights/nope/crop").status_code == 404


def test_an_element_kept_again_is_its_note_already_kept(folder, make_pdf, import_folder):
    make_pdf(folder / "book.pdf", title="Book")
    book = import_folder(folder)["added"][0]

    first = capture(book, thought="").json()
    again = capture(book, quads=[[72.2, 100.4, 120.0, 11.0]], thought="now I see").json()  # the page at another zoom

    assert again["id"] == first["id"] and again["number"] == 1
    assert again["thought"] == "now I see"  # a thought given where there was none is kept
    assert again["content_id"] == first["content_id"] == "p1:72:100:192:112"
    assert len(client.get(f"/api/books/{book['id']}/highlights").json()) == 1
    assert (folder / "book.r4d" / again["card"]).read_text().endswith("\n\n> Zygote\n\nnow I see\n")
    # the same words elsewhere, or other words there, are another note
    assert capture(book, quads=[[72.0, 130.0, 120.0, 11.0]]).json()["number"] == 2
    assert capture(book, quote="another").json()["number"] == 3
    assert capture(book, thought="a third thought").json()["thought"] == "now I see"  # an existing thought stands


def test_the_pdf_is_exported_with_its_notes_marked_on_its_pages(folder, make_pdf, import_folder):
    path = folder / "book.pdf"
    make_pdf(path, title="Book", pages=3)
    with pymupdf.open(path) as doc:  # the third page turned a quarter: its boxes are of the page as displayed
        doc[2].set_rotation(90)
        doc.save(path, incremental=True, encryption=pymupdf.PDF_ENCRYPT_KEEP)
    book = import_folder(folder)["added"][0]
    url = f"/api/books/{book['id']}/annotated.pdf"
    original = path.read_bytes()

    assert client.get(url).status_code == 422  # no notes yet
    capture(book, page=2, quote="Zygote", thought="what is it?")
    worked = capture(book, quads=[[40.0, 60.0, 80.0, 11.0]], quote="MORPHOGENESIS").json()
    capture(book, page=3, quads=[[72.0, 100.0, 60.0, 12.0]], quote="turned")
    note = library.get_highlight(book, worked["id"])
    library.add_answer(book, [note], "what does this mean?", "It is the making of shapes.", 1)
    connections.add_connection(
        book, note, "echoes",
        {"title": "A Later Paper", "year": 1999, "url": "https://doi.org/10.1/later", "why": "quotes it"},
        1,
    )
    assert client.put("/api/preferences", json={"note_color": "#10B981", "worked_color": "#F97316"}).status_code == 204

    exported = client.get(url)

    assert exported.status_code == 200
    assert exported.headers["content-type"] == "application/pdf"
    assert exported.headers["content-disposition"] == 'attachment; filename="book.notes.pdf"'
    assert path.read_bytes() == original  # the reader's own file is not written
    with pymupdf.open(stream=exported.content, filetype="pdf") as doc:
        pages = [doc[at] for at in range(doc.page_count)]
        marks = [
            (annot.vertices, annot.info["content"], annot.colors["stroke"], annot.opacity)
            for page in pages
            for annot in page.annots()
        ]
        assert [(mark[1], mark[3]) for mark in marks] == [
            (
                ("MORPHOGENESIS\n\nwhat does this mean?\n\nIt is the making of shapes.\n\n"
                 "Echo: A Later Paper (1999) — quotes it https://doi.org/10.1/later"),
                pytest.approx(0.32),
            ),
            ("Zygote\n\nwhat is it?", pytest.approx(0.32)),
            ("turned", pytest.approx(0.32)),
        ]
        # each mark lies where its note's boxes are: on the turned page, of the page as displayed
        assert [[tuple(round(c, 1) for c in point) for point in mark[0]] for mark in marks] == [
            [(40.0, 60.0), (120.0, 60.0), (40.0, 71.0), (120.0, 71.0)],
            [(72.0, 100.5), (192.0, 100.5), (72.0, 111.5), (192.0, 111.5)],
            [(100.0, 268.0), (112.0, 268.0), (100.0, 328.0), (112.0, 328.0)],
        ]
        # the note's colour: the agent's where it added to the note, the reader's own where not
        assert [[round(c, 3) for c in mark[2]] for mark in marks] == [
            [round(c / 255, 3) for c in (249, 115, 22)],  # #f97316, the agent's colour as set
            [round(c / 255, 3) for c in (16, 185, 129)],  # #10b981, the note's
            [round(c / 255, 3) for c in (16, 185, 129)],
        ]
        assert pages[2].rotation == 90  # the copy keeps the way the file turns its pages

    assert client.get("/api/books/nope/annotated.pdf").status_code == 404
    path.unlink()
    assert client.get(url).status_code == 410
