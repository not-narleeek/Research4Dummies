"""What a page holds for the reader to hover: text blocks and figures, with the
region cropped for the agent. Synthetic PDFs."""

import sqlite3

import pymupdf
import pytest
from fastapi.testclient import TestClient

from app import config_store, library, pdfs
from app.main import app

client = TestClient(app)

# the page of the layout tests: two paragraphs, a plot with its label and caption,
# a ruled table, a heading rule across the top
PAGE_W, PAGE_H = 400, 600


def draw_page(page: pymupdf.Page) -> None:
    page.insert_text((36, 36), "1. Introduction", fontsize=14)
    page.draw_line((36, 44), (364, 44))  # the heading's rule: decoration
    page.insert_textbox(pymupdf.Rect(36, 60, 190, 110), "First paragraph of the\nintroduction.", fontsize=10)
    page.insert_textbox(pymupdf.Rect(210, 60, 364, 110), "Second paragraph,\nbeside the first.", fontsize=10)
    # a plot: two axes and a curve, a label just above, a caption just below
    page.draw_line((40, 200), (40, 320))
    page.draw_line((40, 320), (300, 320))
    page.draw_bezier((40, 260), (120, 150), (220, 370), (300, 260))
    page.insert_text((150, 196), "y = sin x", fontsize=9)
    page.insert_text((40, 334), "Figure 1: a wave", fontsize=9)
    # a table: rules and the cells between them
    for y in (400, 420, 440):
        page.draw_line((40, y), (300, y))
    for x in (40, 170, 300):
        page.draw_line((x, 400), (x, 440))
    page.insert_text((50, 414), "D_u", fontsize=9)
    page.insert_text((180, 414), "D_v", fontsize=9)
    page.insert_text((50, 434), "0.5", fontsize=9)
    page.insert_text((180, 434), "1.0", fontsize=9)


@pytest.fixture
def book(folder, import_folder):
    with pymupdf.open() as doc:
        doc.new_page(width=PAGE_W, height=PAGE_H)
        doc.new_page(width=PAGE_W, height=PAGE_H)
        draw_page(doc[1])
        doc.save(folder / "paper.pdf")
    return import_folder(folder)["added"][0]


def blocks_of(book: dict, page: int = 2) -> list[dict]:
    resp = client.get(f"/api/books/{book['id']}/pages/{page}/blocks")
    assert resp.status_code == 200
    return resp.json()["blocks"]


def test_a_page_is_text_blocks_and_figures(book):
    body = client.get(f"/api/books/{book['id']}/pages/2/blocks").json()
    assert (body["page"], body["width"], body["height"]) == (2, 400, 600)

    figures = [b for b in body["blocks"] if b["kind"] == "figure"]
    texts = [b for b in body["blocks"] if b["kind"] == "text"]
    assert [b["text"] for b in figures] == ["y = sin x Figure 1: a wave", "D_u D_v 0.5 1.0"]
    plot, table = figures
    # the plot's box runs from its label down to its caption, around the drawing
    assert plot["bbox"][0] <= 40 and plot["bbox"][1] < 196
    assert plot["bbox"][0] + plot["bbox"][2] >= 300 and plot["bbox"][1] + plot["bbox"][3] > 334
    assert table["bbox"] == [40.0, 400.0, 260.5, 40.5]  # half a point: the rules' thickness

    # every line of a text block is its own box, and the heading's rule made no figure
    assert [b["text"] for b in texts] == [
        "1. Introduction",
        "First paragraph of the introduction.",
        "Second paragraph, beside the first.",
    ]
    first = texts[1]
    assert len(first["lines"]) == 2
    assert [round(v, 1) for v in first["bbox"]] == [
        round(min(line[0] for line in first["lines"]), 1),
        round(min(line[1] for line in first["lines"]), 1),
        round(max(line[0] + line[2] for line in first["lines"]) - min(line[0] for line in first["lines"]), 1),
        round(max(line[1] + line[3] for line in first["lines"]) - min(line[1] for line in first["lines"]), 1),
    ]


def test_a_blank_page_has_nothing_to_rest_on(book):
    assert blocks_of(book, page=1) == []
    assert client.get(f"/api/books/{book['id']}/pages/3/blocks").status_code == 404
    assert client.get("/api/books/none/pages/1/blocks").status_code == 404


def test_a_page_read_again_after_the_file_changed(book, folder):
    assert blocks_of(book)
    with pymupdf.open(folder / "paper.pdf") as doc:
        doc[0].insert_text((36, 36), "Added later", fontsize=12)
        doc.save(folder / "paper.pdf", incremental=True, encryption=pymupdf.PDF_ENCRYPT_KEEP)
    assert [b["text"] for b in blocks_of(book, page=1)] == ["Added later"]


def _ink_box(pixmap: pymupdf.Pixmap) -> tuple[int, int, int, int]:
    """The bounds of the non-white pixels of a pixmap (white ground, no alpha)."""
    n = pixmap.n
    rows = pixmap.samples
    dark = []
    for y in range(pixmap.height):
        row = rows[y * pixmap.width * n : (y + 1) * pixmap.width * n]
        xs = [x for x in range(pixmap.width) if min(row[x * n : x * n + n]) < 200]
        if xs:
            dark.append((y, min(xs), max(xs)))
    top = dark[0][0]
    bottom = dark[-1][0]
    return (min(d[1] for d in dark), top, max(d[2] for d in dark) + 1, bottom + 1)


@pytest.mark.parametrize("rotation", [0, 90, 180, 270])
def test_a_crop_is_the_displayed_region_whatever_the_page_rotation(tmp_path, rotation):
    """A word sits at a known place on the page; the box it occupies as the page is
    displayed crops to the word and nothing else."""
    path = tmp_path / "turned.pdf"
    with pymupdf.open() as doc:
        page = doc.new_page(width=300, height=200)
        page.insert_text((40, 60), "Word", fontsize=20)
        page.set_rotation(rotation)
        doc.save(path)
    w, h = 300, 200
    # the word's box on the unrotated page, and where that box is shown once turned
    pdf_box = (40, 38.5, 47.8, 27.5)
    x, y, bw, bh = pdf_box
    shown = {
        0: (x, y, bw, bh),
        90: (h - y - bh, x, bh, bw),
        180: (w - x - bw, h - y - bh, bw, bh),
        270: (y, w - x - bw, bh, bw),
    }[rotation]

    to_pdf = pdfs.to_pdf_rect(shown, rotation, *((h, w) if rotation in (90, 270) else (w, h)))
    assert [round(v, 3) for v in to_pdf] == [40, 38.5, 87.8, 66]

    with pymupdf.open(path) as doc:
        page_box = _ink_box(doc[0].get_pixmap())  # the page as displayed
    # the word lies inside its box, and the box is the word's, give or take the
    # ascender's empty space above the glyphs
    for side in range(4):
        assert shown[side % 2] - 8 <= page_box[side] <= shown[side % 2] + shown[2 + side % 2] + 8, (
            rotation,
            page_box,
            shown,
        )

    crop = pymupdf.Pixmap(pdfs.crop_region(path, 1, shown))
    # the crop is the box in the page's own frame, with two points of margin, at the zoom
    box = pdfs.to_pdf_rect(shown, rotation, *((h, w) if rotation in (90, 270) else (w, h)))
    assert abs(crop.width - (box.width + 4) * pdfs.CROP_ZOOM) <= 2
    assert abs(crop.height - (box.height + 4) * pdfs.CROP_ZOOM) <= 2
    crop_box = _ink_box(crop)
    assert crop_box[0] > 0 and crop_box[1] > 0  # the word, with margin all round
    assert crop_box[0] < crop_box[2] <= crop.width and crop_box[1] < crop_box[3] <= crop.height


def test_a_crop_outside_the_page_or_of_a_missing_page_is_nothing(book, folder):
    assert pdfs.crop_region(folder / "paper.pdf", 1, (380, 580, 100, 100)) is not None  # clipped
    assert pdfs.crop_region(folder / "paper.pdf", 1, (500, 500, 10, 10)) is None
    assert pdfs.crop_region(folder / "paper.pdf", 9, (0, 0, 10, 10)) is None
    assert pdfs.crop_region(folder / "gone.pdf", 1, (0, 0, 10, 10)) is None


def test_a_library_from_before_figures_still_reads_its_notes(folder, make_pdf, import_folder):
    make_pdf(folder / "book.pdf", title="Book")
    import_folder(folder)
    with sqlite3.connect(config_store.DATA_DIR / "library.db") as con:
        con.execute("ALTER TABLE highlights DROP COLUMN figure")  # the schema of the first release
    book = library.list_books()[0]
    saved = library.add_highlight(book, 1, [[10, 10, 20, 5]], "Before", "")
    assert library.list_highlights(book)[0]["figure"] is False
    assert saved["figure"] is False
