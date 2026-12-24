"""Library: folder import, metadata, covers, cover modes, progress and resume, on synthetic PDFs."""

import struct

import pymupdf
from fastapi.testclient import TestClient

from app import config_store, research
from app.main import app

client = TestClient(app)


def test_import_registers_each_pdf_with_what_the_file_says_about_itself(folder, make_pdf, import_folder):
    make_pdf(
        folder / "morphogenesis.pdf",
        title="The Chemical Basis of\nMorphogenesis",
        author="Alan  M. Turing",
        pages=37,
    )
    make_pdf(folder / "flocks.pdf", title="Flocks, Herds, and Schools", author="Craig W. Reynolds", pages=19)
    make_pdf(folder / "untitled.pdf", pages=4)  # no metadata: the file name is the title
    (folder / "notes.txt").write_text("not a pdf")

    result = import_folder(folder)

    assert result["unreadable"] == []
    assert [(b["title"], b["author"], b["page_count"]) for b in result["added"]] == [
        ("Flocks, Herds, and Schools", "Craig W. Reynolds", 19),
        ("The Chemical Basis of Morphogenesis", "Alan M. Turing", 37),
        ("untitled", "", 4),
    ]


def test_unreadable_files_are_reported_and_left_out(folder, make_pdf, import_folder):
    make_pdf(folder / "good.pdf", title="Good")
    (folder / "broken.pdf").write_bytes(b"this is not a pdf")

    result = import_folder(folder)

    assert [b["title"] for b in result["added"]] == ["Good"]
    assert result["unreadable"] == ["broken.pdf"]


def test_unread_books_are_alphabetical_and_read_ones_come_first(folder, make_pdf, import_folder):
    make_pdf(folder / "b.pdf", title="Zebra")
    make_pdf(folder / "a.pdf", title="Aardvark")
    make_pdf(folder / "c.pdf", title="Moose")
    import_folder(folder)
    ids = {b["title"]: b["id"] for b in client.get("/api/books").json()}
    assert list(ids) == ["Aardvark", "Moose", "Zebra"]

    assert client.put(f"/api/books/{ids['Zebra']}/progress", json={"page": 2}).status_code == 204
    assert [b["title"] for b in client.get("/api/books").json()] == [
        "Zebra",
        "Aardvark",
        "Moose",
    ]


def test_the_pdf_and_its_cover_are_served(folder, make_pdf, import_folder):
    make_pdf(folder / "book.pdf", title="Book", pages=2)
    book = import_folder(folder)["added"][0]

    pdf = client.get(book["file_url"])
    assert pdf.status_code == 200
    assert pdf.headers["content-type"] == "application/pdf"
    assert pdf.headers["accept-ranges"] == "bytes"
    assert pdf.content[:5] == b"%PDF-"

    cover = client.get(book["cover_url"])
    assert cover.status_code == 200
    assert cover.headers["content-type"] == "image/png"
    # PNG signature, then the IHDR chunk's width and height: page 1 at 440 px tall
    assert cover.content[:8] == b"\x89PNG\r\n\x1a\n"
    assert struct.unpack(">II", cover.content[16:24]) == (330, 440)


def test_progress_is_saved_clamped_and_used_to_resume(folder, make_pdf, import_folder):
    make_pdf(folder / "book.pdf", title="Book", pages=10)
    book = import_folder(folder)["added"][0]
    assert client.get("/api/books/current").json() == {"book": None}

    progress = client.put(f"/api/books/{book['id']}/progress", json={"page": 3})
    assert progress.status_code == 204
    current = client.get("/api/books/current").json()["book"]
    assert current["last_page"] == 3
    assert current["last_read_at"]

    # a page past the end (stale tab, replaced file) cannot become the resume position
    assert client.put(f"/api/books/{book['id']}/progress", json={"page": 99}).status_code == 204
    assert client.get(f"/api/books/{book['id']}").json()["last_page"] == 10
    assert client.put(f"/api/books/{book['id']}/progress", json={"page": 0}).status_code == 422


def test_the_book_read_most_recently_is_the_one_to_resume(folder, make_pdf, import_folder):
    make_pdf(folder / "one.pdf", title="One")
    make_pdf(folder / "two.pdf", title="Two")
    one, two = import_folder(folder)["added"]

    client.put(f"/api/books/{one['id']}/progress", json={"page": 2})
    client.put(f"/api/books/{two['id']}/progress", json={"page": 5})
    assert client.get("/api/books/current").json()["book"]["title"] == "Two"

    client.put(f"/api/books/{one['id']}/progress", json={"page": 3})
    assert client.get("/api/books/current").json()["book"]["title"] == "One"


def test_opening_a_file_registers_it_once(folder, make_pdf, import_folder):
    path = make_pdf(folder / "single.pdf", title="Single")

    first = client.post("/api/books", json={"path": str(path)})
    assert first.status_code == 201
    again = client.post("/api/books", json={"path": str(path)})
    assert again.status_code == 200
    assert again.json() == first.json()

    # importing its folder afterwards adds nothing
    assert import_folder(folder)["added"] == []


def test_what_is_not_a_readable_pdf_or_a_folder_is_rejected(folder, make_pdf, tmp_path):
    (folder / "broken.pdf").write_bytes(b"nope")

    assert client.post("/api/books", json={"path": str(folder / "broken.pdf")}).status_code == 400
    assert client.post("/api/books", json={"path": str(tmp_path / "missing.pdf")}).status_code == 400
    assert client.post("/api/books/import", json={"path": str(tmp_path / "no-such-dir")}).status_code == 400


def test_removing_a_book_forgets_it_and_leaves_the_file_alone(folder, make_pdf, import_folder):
    path = make_pdf(folder / "gone.pdf", title="Gone")
    book = import_folder(folder)["added"][0]
    covers = config_store.DATA_DIR / "covers"
    assert len(list(covers.iterdir())) == 1

    assert client.delete(f"/api/books/{book['id']}").status_code == 204

    assert client.get("/api/books").json() == []
    assert path.is_file()
    assert list(covers.iterdir()) == []
    assert client.delete(f"/api/books/{book['id']}").status_code == 404


def test_a_file_that_moved_or_was_deleted_is_reported(folder, make_pdf, import_folder):
    path = make_pdf(folder / "moved.pdf", title="Moved")
    book = import_folder(folder)["added"][0]

    path.unlink()

    assert client.get("/api/books").json()[0]["missing"] is True
    assert client.get(f"/api/books/{book['id']}/file").status_code == 410


def test_unknown_books_are_not_found():
    assert client.get("/api/books/nope").status_code == 404
    assert client.get("/api/books/nope/file").status_code == 404
    assert client.put("/api/books/nope/progress", json={"page": 1}).status_code == 404


def test_art_covers_are_typographic_and_cached_apart_from_page_1(folder, make_pdf, import_folder):
    make_pdf(folder / "book.pdf", title="Flocks, Herds, and Schools", author="Craig W. Reynolds")
    book = import_folder(folder)["added"][0]
    page1 = client.get(book["cover_url"]).content
    art_url = book["cover_url"] + "?style=art"

    art = client.get(art_url)

    assert art.status_code == 200
    assert art.headers["content-type"] == "image/png"
    assert struct.unpack(">II", art.content[16:24]) == (330, 440)  # the page's own shape
    assert art.content != page1
    # drawn, not scanned: all four corners are the same flat ground, and it is not paper white
    with pymupdf.open(stream=art.content, filetype="png") as image:
        pix = image[0].get_pixmap()
        corners = {pix.pixel(x, y) for x, y in ((0, 0), (pix.width - 1, 0), (0, pix.height - 1), (pix.width - 1, pix.height - 1))}
        assert len(corners) == 1 and (255, 255, 255) not in corners
    # served again from the cache, and removed with the book
    assert client.get(art_url).content == art.content
    assert client.get(book["cover_url"]).content == page1
    client.delete(f"/api/books/{book['id']}")
    assert client.get(art_url).status_code == 404


def test_art_covers_fall_back_to_page_1_for_titles_the_fonts_cannot_set(folder, make_pdf, import_folder):
    make_pdf(folder / "book.pdf", title="形态発生論", author="チューリング")
    book = import_folder(folder)["added"][0]
    page1 = client.get(book["cover_url"]).content

    assert client.get(book["cover_url"] + "?style=art").content == page1


DEFAULT_PREFERENCES = {
    "cover_style": "page1",
    "companion": True,
    "companion_gap": 120,
    "page_mode": "single",
    "note_color": "#facc15",
    "worked_color": "#0078c7",
    "explain_style": "",
    "s2_key_set": False,
}


def test_the_cover_mode_is_remembered():
    assert client.get("/api/preferences").json() == DEFAULT_PREFERENCES

    assert client.put("/api/preferences", json={"cover_style": "art"}).status_code == 204
    assert client.get("/api/preferences").json() == {**DEFAULT_PREFERENCES, "cover_style": "art"}
    assert client.put("/api/preferences", json={"cover_style": "collage"}).status_code == 422
    assert client.put("/api/preferences", json={}).status_code == 204
    assert client.get("/api/preferences").json() == {**DEFAULT_PREFERENCES, "cover_style": "art"}


def test_reading_preferences_are_checked_and_trimmed():
    for bad in (
        {"companion_gap": 45}, {"page_mode": "spread"}, {"explain_style": "x" * 601},
        {"note_color": "yellow"}, {"worked_color": "#12345"}, {"note_color": "#ffffffff"},
    ):
        assert client.put("/api/preferences", json=bad).status_code == 422
    changed = client.put(
        "/api/preferences", json={"companion_gap": 300, "page_mode": "continuous", "note_color": " #10B981 "}
    )
    assert changed.status_code == 204
    assert client.put("/api/preferences", json={"explain_style": "  intuition first  "}).status_code == 204
    stored = client.get("/api/preferences").json()
    assert (
        stored["companion_gap"], stored["page_mode"], stored["note_color"], stored["explain_style"],
    ) == (300, "continuous", "#10b981", "intuition first")
    assert stored["worked_color"] == DEFAULT_PREFERENCES["worked_color"]  # not named: as it was


def test_the_semantic_scholar_key_is_kept_in_the_keychain_and_never_returned(isolated_app_state):
    config_store.write_config({})  # no preference file of an earlier test
    assert client.get("/api/preferences").json()["s2_key_set"] is False

    resp = client.put("/api/preferences/semantic-scholar-key", json={"api_key": " s2-key "})
    assert resp.status_code == 204
    assert research.api_key() == "s2-key"
    assert isolated_app_state.store == {"semantic-scholar:api-key": "s2-key"}
    assert client.get("/api/preferences").json()["s2_key_set"] is True
    assert "s2-key" not in client.get("/api/preferences").text
    assert "s2-key" not in config_store.CONFIG_FILE.read_text()

    assert client.delete("/api/preferences/semantic-scholar-key").status_code == 204
    assert research.api_key() is None
    assert client.get("/api/preferences").json()["s2_key_set"] is False
    assert client.put("/api/preferences/semantic-scholar-key", json={"api_key": ""}).status_code == 422
