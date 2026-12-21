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


def equation_page(folder):
    """A page with a sentence, an equation set apart (its exponent raised, its index
    lowered, its number at the margin) and another sentence."""
    path = folder / "equation.pdf"
    with pymupdf.open() as doc:
        page = doc.new_page(width=300, height=200)
        page.insert_text((36, 50), "The energy follows from the mass, as in", fontsize=10)
        page.insert_text((120, 90), "E = mc", fontsize=12)
        page.insert_text((155, 85), "2", fontsize=8)
        page.insert_text((180, 90), "(3)", fontsize=12)
        page.insert_text((120, 140), "lim", fontsize=12, fontname="tiro")
        page.insert_text((140, 140), "a", fontsize=12)
        page.insert_text((146, 144), "i", fontsize=8)
        page.insert_text((155, 140), "= 0", fontsize=12)
        page.insert_text((36, 180), "where E is the energy.", fontsize=10)
        doc.save(path)
    return path


def test_an_equation_on_its_own_is_a_block_to_click_whole(folder):
    path = equation_page(folder)
    blocks = sorted(pdfs.page_blocks(path, 1)["blocks"], key=lambda b: b["bbox"][1])
    assert [(b["kind"], b["text"]) for b in blocks] == [
        ("text", "The energy follows from the mass, as in"),
        ("math", "E = mc2 (3)"),
        ("math", "lim ai = 0"),
        ("text", "where E is the energy."),
    ]
    assert pdfs.looks_like_math("x = 0 holds") and pdfs.looks_like_math("∀ε > 0")
    assert not pdfs.looks_like_math("1. Introduction")
    assert not pdfs.looks_like_math("The speed of light squared, as follows:")


def test_an_equation_is_transcribed_to_latex_from_the_layer(folder):
    path = equation_page(folder)
    energy, limit = sorted(
        (b for b in pdfs.page_blocks(path, 1)["blocks"] if b["kind"] == "math"),
        key=lambda b: b["bbox"][1],
    )
    x, y, w, h = energy["bbox"]
    assert pdfs.equation_latex(path, 1, (x, y, w, h)) == {"text": "E = mc 2 (3)", "latex": "E = mc^{2}"}
    x, y, w, h = limit["bbox"]
    found = pdfs.equation_latex(path, 1, (x, y, w, h))
    assert found["text"] == "lim a i = 0" and found["latex"].replace(" ", "") == r"\mathrm{lim}a_{i}=0"
    # two equations in one region are two lines of one display
    both = pdfs.equation_latex(path, 1, (100, 70, 120, 90))
    assert both["latex"].startswith(r"\begin{gathered}E = mc^{2} \\ \mathrm{lim}")
    assert both["latex"].endswith(r"\end{gathered}")
    # nothing to transcribe, a missing page, a missing file
    assert pdfs.equation_latex(path, 1, (0, 0, 20, 20)) == {"text": "", "latex": None}
    assert pdfs.equation_latex(path, 9, (0, 0, 20, 20)) is None
    assert pdfs.equation_latex(folder / "gone.pdf", 1, (0, 0, 20, 20)) is None
    assert pdfs.latex_atoms("αx⃗ ≤ 100% {a} −5 \x00") == [
        r"\alpha ", r"\vec{x}", " ", r"\leq ", " ", "1", "0", "0", r"\%", " ", r"\{", "a", r"\}",
        " ", "-", "5", " ",
    ]


def test_a_fraction_is_its_bar_and_the_type_above_and_below_it(folder):
    """A fraction in the page is a thin rule with the numerator above and the
    denominator below; in LaTeX it is one `\\frac`."""
    path = folder / "fraction.pdf"
    with pymupdf.open() as doc:
        page = doc.new_page(width=300, height=200)
        page.insert_text((100, 80), "x + 1", fontsize=12)
        page.draw_line((98, 84), (124, 84))
        page.insert_text((104, 98), "x", fontsize=12)
        page.insert_text((130, 90), "= 0", fontsize=12)
        doc.save(path)
    found = pdfs.equation_latex(path, 1, (90, 60, 70, 45))
    assert (found["text"], found["latex"]) == ("x + 1 x = 0", r"\frac{x + 1}{x}= 0")
    # a rule with type on one side of it only is not a fraction
    with pymupdf.open(path) as doc:
        page = doc[0]
        page.draw_rect(pymupdf.Rect(40, 40, 60, 41))
        page.insert_text((40, 36), "a", fontsize=12)
        doc.save(folder / "rule.pdf")
    found = pdfs.equation_latex(folder / "rule.pdf", 1, (30, 20, 100, 30))
    assert found == {"text": "a", "latex": "a"}


def test_the_text_of_a_selection_is_its_words_in_reading_order(folder):
    path = equation_page(folder)
    assert pdfs.text_in(path, 1, [(36, 40, 110, 14)]) == "The energy follows from"
    # two boxes on two lines: one quote, the lines in order
    assert pdfs.text_in(path, 1, [(36, 40, 110, 14), (36, 170, 28, 14)]) == "The energy follows from where"
    assert pdfs.text_in(path, 1, [(0, 190, 300, 10)]) == ""
    assert pdfs.text_in(path, 9, [(0, 0, 300, 200)]) == ""
    assert pdfs.text_in(folder / "gone.pdf", 1, [(0, 0, 300, 200)]) == ""


def test_an_equation_is_found_and_transcribed_through_the_api(book, folder):
    path = equation_page(folder)
    client.post("/api/books", json={"path": str(path)})
    added = client.get("/api/books").json()[0]
    blocks = client.get(f"/api/books/{added['id']}/pages/1/blocks").json()["blocks"]
    energy = next(b for b in blocks if b["kind"] == "math")
    x, y, w, h = energy["bbox"]
    found = client.post(f"/api/books/{added['id']}/pages/1/equation", json={"quads": [[x, y, w, h]]})
    assert found.status_code == 200 and found.json()["latex"] == "E = mc^{2}"
    text = client.post(f"/api/books/{added['id']}/pages/1/text", json={"quads": [[36, 40, 110, 14]]})
    assert text.json() == {"text": "The energy follows from"}
    # a page that is not, and a box without size
    assert client.post(
        f"/api/books/{added['id']}/pages/9/text", json={"quads": [[0, 0, 10, 10]]}
    ).status_code == 404
    assert client.post(
        f"/api/books/{added['id']}/pages/1/text", json={"quads": [[0, 0, 0, 10]]}
    ).status_code == 422
    assert client.post(
        f"/api/books/{added['id']}/pages/9/equation", json={"quads": [[0, 0, 10, 10]]}
    ).status_code == 404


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
