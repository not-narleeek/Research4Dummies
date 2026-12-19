"""PDF inspection with PyMuPDF: metadata, page count, the page-1 cover image and the
typographic cover the library shows in its "art" cover mode."""

import zlib
from functools import lru_cache
from pathlib import Path

import pymupdf

# Cards show covers at roughly half this height, so they stay sharp on hi-dpi screens.
COVER_HEIGHT = 440

# the art cover's grounds, picked by title; ink and rules go with all of them

ART_GROUNDS = ("#1f3a5f", "#5a2a2a", "#2a4a3a", "#4a3a5a", "#6b4a1f", "#23343d", "#5c2f4a")
ART_INK = "#f1ead9"
ART_RULE = "#b9a97f"


def _rgb(color: str) -> tuple[float, float, float]:
    """"#rrggbb" as the three 0..1 components PyMuPDF takes."""
    return tuple(int(color[i : i + 2], 16) / 255 for i in (1, 3, 5))  # type: ignore[return-value]


def inspect(path: Path) -> dict | None:
    """Title, author and page count of a readable PDF; None for anything else.

    Title and author are whitespace-normalised and may be empty: the caller decides
    what to show then (the library falls back to the file name).
    """
    try:
        with pymupdf.open(path) as doc:
            if doc.needs_pass or doc.page_count == 0:
                return None
            meta = doc.metadata or {}
            return {
                "title": " ".join((meta.get("title") or "").split()),
                "author": " ".join((meta.get("author") or "").split()),
                "page_count": doc.page_count,
            }
    except (RuntimeError, OSError, ValueError):  # PyMuPDF's own errors are RuntimeErrors
        return None


def write_cover(path: Path, dest: Path, height: int = COVER_HEIGHT) -> bool:
    """Render page 1 of the PDF to `dest` as a PNG `height` pixels tall.

    False when the page cannot be rendered; the library then simply has no cover
    for that book.
    """
    try:
        with pymupdf.open(path) as doc:
            zoom = height / doc[0].rect.height
            doc[0].get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), alpha=False).save(dest)
    except (RuntimeError, OSError, ValueError):
        return False
    return True


def _fit(page: pymupdf.Page, box: pymupdf.Rect, text: str, color: tuple[float, float, float]) -> None:
    """Write `text` into `box` with the largest font size of 34 pt down that fits."""
    for size in range(34, 11, -2):
        if page.insert_textbox(box, text, fontname="tibo", fontsize=size, color=color) >= 0:
            return


def write_art_cover(path: Path, dest: Path, title: str, author: str, height: int = COVER_HEIGHT) -> bool:
    """Render a typographic cover for the PDF to `dest` as a PNG `height` pixels tall:
    the title and author set over a ground picked from the title.

    False when the PDF cannot be opened, or when its title or author use letters the
    built-in fonts do not have (non-Latin scripts); the library then shows page 1.
    """
    try:
        with pymupdf.open(path) as doc:
            ratio = doc[0].rect.width / doc[0].rect.height
            pages = doc.page_count
        (title + author).encode("latin-1")
    except (RuntimeError, OSError, ValueError, UnicodeEncodeError):
        return False
    width = round(height * ratio)
    margin = width * 0.1
    with pymupdf.open() as cover:
        try:
            page = cover.new_page(width=width, height=height)
            page.draw_rect(
                page.rect, color=None, fill=_rgb(ART_GROUNDS[zlib.crc32(title.encode()) % len(ART_GROUNDS)])
            )
            rule = (margin, width - margin)
            page.draw_line((rule[0], height * 0.1), (rule[1], height * 0.1), color=_rgb(ART_RULE), width=0.8)
            if author:
                page.insert_textbox(
                    pymupdf.Rect(margin, height * 0.115, width - margin, height * 0.17),
                    author.upper(), fontname="helv", fontsize=11, color=_rgb(ART_INK),
                )
            _fit(page, pymupdf.Rect(margin, height * 0.3, width - margin, height * 0.74), title, _rgb(ART_INK))
            page.draw_line((rule[0], height * 0.84), (rule[1], height * 0.84), color=_rgb(ART_RULE), width=0.8)
            page.insert_textbox(
                pymupdf.Rect(margin, height * 0.855, width - margin, height * 0.91),
                f"{pages} pages", fontname="helv", fontsize=11, color=_rgb(ART_INK),
            )
            page.get_pixmap(alpha=False).save(dest)
        except (RuntimeError, OSError, ValueError):
            dest.unlink(missing_ok=True)
            return False
    return True

# ---- Page layout: what the pointer can hover, and a region cropped for the agent ----

# parts closer than this (points) belong to one figure
FIGURE_JOIN = 6  # drawings and images
FIGURE_MERGE = 24  # parts of one figure: its panels sit apart
FIGURE_MIN_AREA = 900  # below this (a 30 pt square) strokes are notation, not a figure
TEXT_JOIN = 10  # a figure's drawings and the text that labels or captions it
ROW_JOIN = 12  # pieces of one row of text (points between them)
LEADING = 0.35  # lines stacked closer than this share of their height are one passage
RULE_ASPECT = 20  # a shape this many times longer than thick is a rule, not a drawing
CROP_ZOOM = 2  # the region the agent sees is rendered at twice the page's size


def _rounded(rect: pymupdf.Rect) -> list[float]:
    return [
        round(rect.x0, 1),
        round(rect.y0, 1),
        round(max(rect.width, 0), 1),
        round(max(rect.height, 0), 1),
    ]


def _is_rule(rect: pymupdf.Rect) -> bool:
    return max(rect.width, rect.height) >= RULE_ASPECT * max(min(rect.width, rect.height), 0.1)


def _near(a: pymupdf.Rect, b: pymupdf.Rect, gap: float) -> bool:
    """Whether the shapes touch once each is grown by `gap`."""
    return (
        a.x0 - gap <= b.x1
        and b.x0 - gap <= a.x1
        and a.y0 - gap <= b.y1
        and b.y0 - gap <= a.y1
    )


def _touching(a: pymupdf.Rect, b: pymupdf.Rect, gap: float) -> bool:
    """Whether the shapes touch once each is grown by `gap`."""
    return (
        a.x0 - gap <= b.x1
        and b.x0 - gap <= a.x1
        and a.y0 - gap <= b.y1
        and b.y0 - gap <= a.y1
    )


def _same_passage(a: pymupdf.Rect, b: pymupdf.Rect, _gap: float) -> bool:
    """Whether two pieces of text are of one passage: cut on one row (an equation
    among words), or lines stacked with tight leading. Rows further apart than a
    third of a line's height are left apart: page leading that wide marks
    paragraphs by indent or space, which a gap cannot tell from its line pitch."""
    row = a.y0 < b.y1 and b.y0 < a.y1 and min(a.height, b.height) > 0
    on_one_row = row and (a & b).height >= 0.5 * min(a.height, b.height)
    if on_one_row:
        return a.x0 - ROW_JOIN <= b.x1 and b.x0 - ROW_JOIN <= a.x1
    if a.x1 < b.x0 or b.x1 < a.x0:
        return False  # side by side: two columns, or a label beside its figure
    return (
        abs(a.y0 - b.y1) <= LEADING * min(a.height, b.height)
        or abs(b.y0 - a.y1) <= LEADING * min(a.height, b.height)
    )


def _cluster(shapes: list[pymupdf.Rect], gap: float, together=_touching) -> list[list[int]]:
    """Groups of the shapes' indexes: shapes that are together (grown by `gap`
    where that applies) are in one group."""
    groups: list[list[int]] = []
    member = [-1] * len(shapes)  # shape -> group
    by_left = sorted(range(len(shapes)), key=lambda i: shapes[i].x0)
    for pos, i in enumerate(by_left):
        rect = shapes[i]
        # walking the earlier shapes left to right, none further right reaches this one
        hits = sorted(
            {
                member[j]
                for j in by_left[:pos]
                if shapes[j].x0 <= rect.x1 + gap and together(rect, shapes[j], gap)
            }
        )
        if not hits:
            groups.append([i])
            member[i] = len(groups) - 1
            continue
        kept = hits[0]
        for other in hits[1:]:
            groups[kept].extend(groups[other])
            member = [kept if g == other else g for g in member]
        groups[kept].append(i)
        member[i] = kept
    return groups


def page_blocks(path: Path, number: int) -> dict | None:
    """What page `number` of the PDF holds, for the reader to hover and click:
    every text block with its lines, and every figure (a graph, table, diagram or
    image) with the text inside it. Boxes are [x, y, w, h] in PDF points from the
    top-left of the unrotated page. None when there is no such page.

    A figure is a cluster of drawings and images. Rules alone, and few, are page
    decoration (a heading's underline, a header rule) and make none. The text within
    reach of a figure's box joins it, so axis labels and captions come along.
    """
    try:
        with pymupdf.open(path) as doc:
            if not 1 <= number <= doc.page_count:
                return None
            page = doc[number - 1]
            page.set_rotation(0)  # every box below is in the unrotated page
            shapes: list[pymupdf.Rect] = []
            rules: list[bool] = []
            images: list[bool] = []
            texts: list[tuple[pymupdf.Rect, list[list[float]], str]] = []
            for block in page.get_text("dict")["blocks"]:
                if "lines" not in block:  # an image
                    shapes.append(pymupdf.Rect(block["bbox"]))
                    rules.append(False)
                    images.append(True)
                    continue
                lines = []
                words = []
                for line in block["lines"]:
                    text = "".join(span["text"] for span in line["spans"]).strip()
                    if text:
                        lines.append(_rounded(pymupdf.Rect(line["bbox"])))
                        words.append(text)
                if words:
                    texts.append((pymupdf.Rect(block["bbox"]), lines, " ".join(words)))
            for drawing in page.get_drawings():
                # a line has no thickness as drawn: given some, it is a box like any other
                rect = pymupdf.Rect(drawing["rect"])
                rect = pymupdf.Rect(rect.x0, rect.y0, max(rect.x1, rect.x0 + 0.5), max(rect.y1, rect.y0 + 0.5))
                if rect.get_area() >= 0.9 * page.rect.get_area():
                    continue  # nothing, or the page's own background
                shapes.append(rect)
                rules.append(_is_rule(rect))
                images.append(False)
            size = (page.rect.width, page.rect.height)
    except (RuntimeError, OSError, ValueError):
        return None

    # A figure is what the drawings and images make together; rules alone, and
    # few, are decoration (a heading's underline, a header rule); strokes of no
    # extent are notation (a fraction's bar, a glyph drawn as a path).
    drawn: list[pymupdf.Rect] = []
    for group in _cluster(shapes, FIGURE_JOIN):
        box = pymupdf.Rect(shapes[group[0]])
        for i in group[1:]:
            box |= shapes[i]
        if not any(images[i] for i in group):
            if box.get_area() < FIGURE_MIN_AREA:
                continue
            if all(rules[i] for i in group) and len(group) < 4:
                continue
        drawn.append(box)

    def captioned(sketch: pymupdf.Rect) -> pymupdf.Rect:
        """The drawings' box grown by the text within reach of them: labels, captions.
        Measured from the drawings alone, so that a caption does not reach on to
        the paragraph under it, and that one to the next."""
        near = pymupdf.Rect(
            sketch.x0 - TEXT_JOIN, sketch.y0 - TEXT_JOIN,
            sketch.x1 + TEXT_JOIN, sketch.y1 + TEXT_JOIN,
        )
        box = pymupdf.Rect(sketch)
        for text_box, _, _ in texts:
            if near.intersects(text_box):
                box |= text_box
        return box

    # a figure's panels sit apart: parts close once their labels are in are one figure
    sketches: list[pymupdf.Rect] = []
    for group in _cluster([captioned(box) for box in drawn], FIGURE_MERGE):
        sketch = pymupdf.Rect(drawn[group[0]])
        for i in group[1:]:
            sketch |= drawn[i]
        sketches.append(sketch)
    # labels and captions overlap neighbouring panels: one that lies inside another
    # is the larger one's part, and rests under the pointer as that one
    largest: list[tuple[pymupdf.Rect, pymupdf.Rect]] = []
    for sketch in sorted(sketches, key=lambda box: -box.get_area()):
        box = captioned(sketch)
        if any(
            box.intersects(inside) and (box & inside).get_area() < 0.8 * box.get_area()
            for _, inside in largest
        ):
            continue
        largest.append((sketch, box))

    blocks: list[dict] = []
    used: set[int] = set()
    for sketch, box in sorted(largest, key=lambda pair: (pair[1].y0, pair[1].x0)):
        near = pymupdf.Rect(
            sketch.x0 - TEXT_JOIN, sketch.y0 - TEXT_JOIN, sketch.x1 + TEXT_JOIN, sketch.y1 + TEXT_JOIN
        )
        inside = {
            i for i, (text_box, _, _) in enumerate(texts) if i not in used and near.intersects(text_box)
        }
        used |= inside
        blocks.append(
            {
                "kind": "figure",
                "bbox": _rounded(box),
                "lines": [],
                "text": " ".join(texts[i][2] for i in sorted(inside)),
            }
        )

    # pieces of one passage, whatever the page's extractor cut them into
    passages = [i for i in range(len(texts)) if i not in used]
    boxes = [texts[i][0] for i in passages]
    for group in _cluster(boxes, 0, _same_passage):
        parts = sorted(
            (texts[passages[i]] for i in group),
            key=lambda part: (round(part[0].y0), part[0].x0),
        )
        box = pymupdf.Rect(parts[0][0])
        for part_box, _, _ in parts:
            box |= part_box
        blocks.append(
            {
                "kind": "text",
                "bbox": _rounded(box),
                "lines": [line for _, lines, _ in parts for line in lines],
                "text": " ".join(text for _, _, text in parts),
            }
        )
    return {"page": number, "width": size[0], "height": size[1], "blocks": blocks}


def outline(path: Path) -> list[dict]:
    """The document's table of contents as the file has it: level, title and 1-based page
    of each entry, in order; empty for a document without one."""
    try:
        with pymupdf.open(path) as doc:
            return [
                {"level": level, "title": title.strip(), "page": number}
                for level, title, number, *_ in doc.get_toc()
                if title.strip() and 1 <= number <= doc.page_count
            ]
    except (RuntimeError, OSError, ValueError):
        return []


@lru_cache(maxsize=64)
def _cached_blocks(path: str, stamp: tuple[int, int], number: int) -> dict | None:
    return page_blocks(Path(path), number)


def cached_page_blocks(path: Path, number: int) -> dict | None:
    """`page_blocks`, kept for the last pages looked at; a file changed on disk is read again."""
    try:
        stat = path.stat()
        stamp = (stat.st_mtime_ns, stat.st_size)
    except OSError:
        return None
    return _cached_blocks(str(path), stamp, number)


def to_pdf_rect(
    rect: tuple[float, float, float, float], rotation: int, width: float, height: float
) -> pymupdf.Rect:
    """A box of the page as it is displayed (`width` × `height`, `/Rotate` applied)
    as a box of the unrotated page."""
    x, y, w, h = rect
    if rotation == 90:
        return pymupdf.Rect(y, width - x - w, y + h, width - x)
    if rotation == 180:
        return pymupdf.Rect(width - x - w, height - y - h, width - x, height - y)
    if rotation == 270:
        return pymupdf.Rect(height - y - h, x, height - y, x + w)
    return pymupdf.Rect(x, y, x + w, y + h)


def crop_region(path: Path, number: int, rect: tuple[float, float, float, float]) -> bytes | None:
    """One region of page `number` as PNG at `CROP_ZOOM`, for a vision model to read.

    `rect` is a box of the page as displayed (PDF points from its top-left, the
    page's rotation applied); it is clipped to the page. None when the page or
    the region does not exist.
    """
    try:
        with pymupdf.open(path) as doc:
            if not 1 <= number <= doc.page_count:
                return None
            page = doc[number - 1]
            rotation = page.rotation
            page.set_rotation(0)
            box = page.rect
            if rotation in (90, 270):
                box = pymupdf.Rect(0, 0, box.height, box.width)  # the page as displayed
            clip = to_pdf_rect(rect, rotation, box.width, box.height) & page.rect
            clip = pymupdf.Rect(clip.x0 - 2, clip.y0 - 2, clip.x1 + 2, clip.y1 + 2) & page.rect
            if clip.is_empty:
                return None
            pixmap = page.get_pixmap(
                clip=clip, matrix=pymupdf.Matrix(CROP_ZOOM, CROP_ZOOM), alpha=False
            )
            return pixmap.tobytes("png")
    except (RuntimeError, OSError, ValueError):
        return None
