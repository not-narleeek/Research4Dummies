"""PDF inspection with PyMuPDF: metadata, page count, the page-1 cover image and the
typographic cover the library shows in its "art" cover mode."""

import re
import zlib
from datetime import datetime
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
    """Title, author, year and page count of a readable PDF; None for anything else.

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
                "year": _year(meta, path.name),
            }
    except (RuntimeError, OSError, ValueError):  # PyMuPDF's own errors are RuntimeErrors
        return None


# a year on its own in a file name ("Turing 1952 - morphogenesis", not "CS20201"), and
# where a PDF's own date keeps its year ("D:19520320120000")
_YEAR_IN_NAME = re.compile(r"(?<!\d)((?:19|20)\d{2})(?!\d)")
_YEAR_IN_DATE = re.compile(r"D\s*:\s*((?:19|20)\d{2})")


def _year(meta: dict, name: str) -> int | None:
    """The year a PDF was made: what its own date says, else a year in its file name;
    None when neither says one that can be (no paper is from the future)."""
    limit = datetime.now().year + 1
    made = _YEAR_IN_DATE.match(meta.get("creationDate") or "")
    named = _YEAR_IN_NAME.search(name)
    for found in (made.group(1) if made else "", named.group(1) if named else ""):
        if 1900 <= int(found or 0) <= limit:
            return int(found)
    return None


def year_of(path: Path) -> int | None:
    """The year of a PDF on disk (see `_year`); None when it cannot be opened or says none."""
    try:
        with pymupdf.open(path) as doc:
            return _year(doc.metadata or {}, path.name)
    except (RuntimeError, OSError, ValueError):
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
MATH_LINES = 12  # more lines than this set in math fonts is a passage of formulas, or a table
MATH_CHARS = 400
MATH_SHARE = 0.25  # the share of a line's characters set in math fonts that makes it an equation's
EQUATION_PIECE_GAP = 3.5  # in line heights: how far a fraction's parts lie from the rest
EQUATION_NUMBER_GAP = 120  # points between an equation and its number at the margin
SCRIPT_RATIO = 0.8  # a span this much smaller than its line's type is a subscript
# the fonts TeX, Word and the like set mathematics in: variables, symbols, extensible signs
MATH_FONT = re.compile(
    r"CM(?:MI|SY|EX|BSY|MIB)|MSAM|MSBM|RSFS|WASY|Math|Symbol|STIX|txsy|ntxmia|psyr", re.IGNORECASE
)
# an equation's number as the page prints it: (3), 3.2, (3.2a)
EQUATION_NUMBER = re.compile(r"^\(?\d+(?:\.\d+)*[a-z]?\)?\.?$")
# what a line of an equation holds, as a table's dot leaders do not
EQUATION_INK = re.compile(r"[A-Za-z0-9=<>+\-\u2212\[\]()]")
# words an equation may hold: functions, and the few that join its clauses
MATH_WORDS = frozenset(
    ["sin", "cos", "tan", "cot", "sec", "csc", "sinh", "cosh", "tanh", "arcsin", "arccos", "arctan", "log", "ln", "lim", "exp", "max", "min", "sup", "inf", "det", "dim", "deg", "gcd", "mod", "arg", "ker", "hom", "sgn", "im", "re", "dx", "dt", "and", "or", "not", "if", "then", "for", "all", "any", "where", "otherwise", "else", "const"]
)
# what marks a passage as an equation: a relation or an operator, or a Greek letter
MATH_SIGN = re.compile(r"[=<>≈≡≤≥≠≪≫∼~^|∈∉⊂⊆∪∩∫∮∑∏∂∇√±∓×·⊕⊗∝]|[\u0370-\u03ff]")
MATH_ITALIC = re.compile(r"CMMI|CMBSY|MSBM|Italic|Oblique|It-")  # the fonts of math variables
# accents the layer prints before the letter they sit on ("ˆR" is \hat{R})
LATEX_PREFIX_ACCENTS = {
    "\u02c6": "hat", "\u00af": "bar", "\u02dc": "tilde", "\u02d9": "dot", "\u00a8": "ddot",
    "\u00b4": "acute", "\u0060": "grave", "\u02da": "mathring",
}
# the big signs an extensible-sign font holds at the letters they were typed as
BIG_SIGNS = {"P": "sum", "X": "prod", "[": "cap", "]": "cup", "R": "coprod", "p": "surd"}


def printable(text: str) -> str:
    """`text` without the characters no font draws. A pdfTeX text layer maps tall
    delimiters and other built-up notation onto control code points (U+0000,
    U+0012, …); kept, they reach the note cards as boxes, and as NUL bytes in
    the cards' files. The gaps they leave are closed: a line's runs of spaces
    are one, and its ends are bare."""
    kept = "".join(c for c in text if c.isprintable() or c in "\n\t")
    return "\n".join(" ".join(line.split()) for line in kept.split("\n"))


def looks_like_math(text: str) -> bool:
    """Whether a passage is a displayed equation rather than a sentence: it holds at
    most one word that is not a function's name, and a sign of mathematics (a relation,
    an operator, a Greek letter). Its number at the end is not looked at."""
    body = re.sub(r"\s*\(\d+[a-z]?\)\s*$", "", text.strip())
    words = [w for w in re.findall(r"[A-Za-z]{2,}", body) if w.lower() not in MATH_WORDS]
    return len(words) <= 1 and bool(MATH_SIGN.search(body))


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
    reaches of a figure's box joins it, so axis labels and captions come along.
    Text carries no control characters (`printable`).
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
            # the same text line by line: each line's box, its text, and the share of
            # its characters set in math fonts
            lined: list[list[tuple[pymupdf.Rect, str, float]]] = []
            for block in page.get_text("dict")["blocks"]:
                if "lines" not in block:  # an image
                    shapes.append(pymupdf.Rect(block["bbox"]))
                    rules.append(False)
                    images.append(True)
                    continue
                lines = []
                words = []
                block_lines = []
                for line in block["lines"]:
                    text = printable("".join(span["text"] for span in line["spans"]))
                    text = text.strip()
                    if text:
                        lines.append(_rounded(pymupdf.Rect(line["bbox"])))
                        words.append(text)
                        block_lines.append(
                            (pymupdf.Rect(line["bbox"]), text, _math_share(line), _inline_runs(line))
                        )
                if words:
                    texts.append((pymupdf.Rect(block["bbox"]), lines, " ".join(words)))
                    lined.append(block_lines)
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

    # the displayed equations: lines set in math fonts, with the pieces of their
    # fractions and their number at the margin; each is kept whole, as the text layer
    # mangles it too much to select a part of
    free = [i for i in range(len(texts)) if i not in used]
    lines_of = {i: list(lined[i]) for i in free}
    for equation in _equations([line for i in free for line in lines_of[i]]):
        box, equation_lines, text = equation
        kept = {id(line) for line in equation_lines}
        for i in free:
            lines_of[i] = [line for line in lines_of[i] if id(line) not in kept]
        blocks.append(
            {
                "kind": "math",
                "mathKind": "block",
                "bbox": _rounded(box),
                "lines": [_rounded(line[0]) for line in equation_lines],
                "text": text,
            }
        )

    runs_of = {i: [run for line in lines_of[i] for run in line[3]] for i in free}

    # pieces of one passage, whatever the page's extractor cut them into
    parts = []
    for i in free:
        rest = lines_of[i]
        if not rest:
            continue
        box = pymupdf.Rect(rest[0][0])
        for line in rest[1:]:
            box |= line[0]
        parts.append(
            (
                i,
                box,
                [_rounded(line[0]) for line in rest],
                " ".join(line[1] for line in rest),
            )
        )
    for group in _cluster([part[1] for part in parts], 0, _same_passage):
        passage = sorted((parts[i] for i in group), key=lambda part: (round(part[1].y0), part[1].x0))
        box = pymupdf.Rect(passage[0][1])
        for _, part_box, _, _ in passage:
            box |= part_box
        lines = [line for _, _, part_lines, _ in passage for line in part_lines]
        text = " ".join(text for _, _, _, text in passage)
        # an equation set in the text's own fonts (no math font tells it) is kept whole too
        equation = looks_like_math(text) and len(lines) <= MATH_LINES and len(text) <= MATH_CHARS
        kept = {"kind": "math" if equation else "text", "bbox": _rounded(box), "lines": lines, "text": text}
        if equation:
            kept["mathKind"] = "block"
        else:
            # the formulas set in its sentences: each one to act on by itself
            # `group` holds indexes into `parts`; a part's first field is its free
            # block's index, which is what `runs_of` is keyed by
            kept["inline"] = [
                run for i in group for run in runs_of[parts[i][0]]
            ]
        blocks.append(kept)
    return {"page": number, "width": size[0], "height": size[1], "blocks": blocks}


INLINE_JOIN = 1.2  # in line heights: how far two pieces set in math fonts may lie apart to be one formula
INLINE_NAME_JOIN = 3.5  # ... when a short name is set between them (`= Rev`, `= tax`)
INLINE_MIN_CHARS = 3  # a lone variable is not a formula to act on by itself
# the words that only say things in prose: a formula's pieces do not lie on both sides
PROSE_JOINERS = frozenset(
    ["is", "are", "was", "be", "been", "the", "a", "an", "of", "for", "and", "or", "to", "in", "on", "by", "with", "where", "when", "if", "then", "that", "this", "as", "at", "from", "its", "their", "we", "let", "has", "have", "not", "into", "over", "under", "than", "such", "which", "each", "all", "any", "so", "but", "also"]
)
# the words a formula may hold: its functions' names, not the words that join clauses
INLINE_WORDS = MATH_WORDS - PROSE_JOINERS
JOINER = re.compile(
    rf"^[^\w\s]|[\s=+\-\u2212<>\u2264\u2265()\[\]/0-9%]|(?:(?:{'|'.join(sorted(INLINE_WORDS))})\b)",
    re.IGNORECASE,
)
INLINE_END = " ,;."  # what the sentence puts after a formula


def _joiner(text: str) -> bool:
    """Whether a piece set in the text's fonts is part of a formula beside it: only
    signs, brackets and digits, or a function's name (`= 0`, `(1`, `= min (`)."""
    word = "".join(text.split())
    return bool(word) and not re.sub(JOINER, "", word)


def _name(word: str) -> bool:
    """Whether a word set between two pieces of a formula is a name of it (`Rev`,
    `CO`, `FE`), not a word of the sentence (`both`, `Since`, `then`)."""
    return len(word) <= 4 and word[0].isupper()


def _inline_run(spans: list[dict]) -> list | None:
    """One formula from its spans: their box and text, or None when it is too short
    to be a formula (a single variable, a lone index)."""
    text = "".join(span["text"] for span in spans).strip().strip(INLINE_END).strip()
    if len("".join(text.split())) < INLINE_MIN_CHARS:
        return None
    box = pymupdf.Rect(spans[0]["bbox"])
    for span in spans[1:]:
        box |= pymupdf.Rect(span["bbox"])
    return [_rounded(box), printable(text)]


def _inline_runs(line: dict) -> list[list]:
    """The formulas set inside a line of prose: each a run of what is set in math
    fonts, with the text-font pieces that are part of it (`=`, brackets, a function's
    name, one short name such as a subscript's `Rev`), as `[x, y, w, h]` and its
    text. A line of an equation's has none: it is kept whole. A lone variable
    (`Firm i's`) is no formula."""
    height = line["bbox"][3] - line["bbox"][1]
    runs = []
    held: list[dict] = []  # the formula being read: its spans in order
    said: list[dict] = []  # the text-font spans since the last one set in math fonts
    # left to right: the layer lists a subscript after the rest of the line
    for span in sorted(line["spans"], key=lambda span: (round(span["bbox"][0], 1), span["bbox"][1])):
        if not span["text"].strip():
            if held and not said:
                held.append(span)
            continue
        if not MATH_FONT.search(span["font"]):
            said.append(span)
            continue
        if held:
            gap = span["bbox"][0] - held[-1]["bbox"][2]
            between = "".join(s["text"] for s in said)
            words = [w for w in re.findall(r"[A-Za-z]+", between) if w.lower() not in INLINE_WORDS]
            # one short name may be set between the pieces (`= Rev`), but no
            # punctuation of the sentence: `N. Let` is a sentence, not a formula
            named = len(words) == 1 and _name(words[0]) and not re.search(r"[.,;:]", between)
            if (words and not named) or gap > (INLINE_NAME_JOIN if named or not words else INLINE_JOIN) * height:
                runs.append(_inline_run(held))
                held = []
                said = []
            else:
                held.extend(said)
                said = []
        else:
            # a formula opens with what lies right before it only when that is its own (`(`)
            while said and _joiner(said[-1]["text"]):
                held.insert(0, said.pop())
            said = []
        held.append(span)
    if held:
        while said and _joiner(said[0]["text"]):
            held.append(said.pop(0))
        runs.append(_inline_run(held))
    return [run for run in runs if run]


def _math_share(line: dict) -> float:
    """The share of a line's characters that are set in a math font."""
    total = math_set = 0
    for span in line["spans"]:
        count = sum(1 for ch in span["text"] if not ch.isspace())
        total += count
        if MATH_FONT.search(span["font"]):
            math_set += count
    return math_set / total if total else 0.0


def _is_equation_line(line: tuple[pymupdf.Rect, str, float]) -> bool:
    """Whether a line is an equation's: set in math fonts, and not a sentence. A line
    of prose with a formula in it keeps its words; an equation's are functions' names."""
    return (
        line[2] >= MATH_SHARE
        and len(_prose_words(line[1])) < 4
        and bool(EQUATION_INK.search(line[1]))
    )


def _is_fragment(line: tuple[pymupdf.Rect, str, float]) -> bool:
    """Whether a line is a piece of an equation set in the text's own font: a bracket,
    `= 0`, the end of a fraction. Short, and no word of prose in it."""
    text = "".join(line[1].split())
    return (
        0 < len(text) <= 12
        and not _prose_words(line[1])
        and bool(EQUATION_INK.search(line[1]))
    )


def _prose_words(text: str) -> list[str]:
    """The words of `text` that are not a function's name: the words of a sentence."""
    return [w for w in re.findall(r"[A-Za-z]{3,}", text) if w.lower() not in MATH_WORDS]


def _equations(lines: list[tuple[pymupdf.Rect, str, float]]) -> list[tuple[pymupdf.Rect, list, str]]:
    """The displayed equations among the page's `lines` (box, text, math share), each
    as its box, its lines in reading order and its text.

    Two lines are of one equation when they share a row and lie within a few line
    heights of each other (the parts of a fraction, the side of an equality), or when
    they are stacked that close and overlap sideways (the lines of one display); an
    equation's number joins the row it stands beside. A group holds at least one line
    set in math fonts, or it is nothing: a number alone is not an equation."""
    # by their boxes, which are what the clustering hands back
    math = {id(line[0]) for line in lines if _is_equation_line(line)}
    piece = {id(line[0]) for line in lines if _is_fragment(line)}
    number = {id(line[0]) for line in lines if EQUATION_NUMBER.match(line[1]) and id(line[0]) not in math}

    def together(a: pymupdf.Rect, b: pymupdf.Rect, _gap: float) -> bool:
        height = max(a.height, b.height)
        if (a & b).height < 0.4 * min(a.height, b.height):  # stacked, not one row
            # the lines of one display: both equations', close, and overlapping sideways
            return (
                id(a) in math and id(b) in math
                and max(a.y0, b.y0) - min(a.y1, b.y1) <= 0.8 * height
                and max(a.x0, b.x0) - min(a.x1, b.x1) <= EQUATION_PIECE_GAP * height
            )
        gap = max(a.x0, b.x0) - min(a.x1, b.x1)  # one row
        if id(a) in number or id(b) in number:
            return gap <= EQUATION_NUMBER_GAP and (id(a) in math or id(b) in math)
        return (
            id(a) in math | piece and id(b) in math | piece and gap <= EQUATION_PIECE_GAP * height
        )

    found = []
    for group in _cluster([line[0] for line in lines], EQUATION_NUMBER_GAP, together):
        members = [lines[i] for i in group]
        if not any(id(line[0]) in math for line in members) or len(members) > MATH_LINES * 2:
            continue
        members.sort(key=lambda line: (round(line[0].y0), line[0].x0))
        box = pymupdf.Rect(members[0][0])
        for line in members[1:]:
            box |= line[0]
        found.append((box, members, " ".join(line[1] for line in members)))
    return found


# the tall delimiters of an extensible font, at the control characters the layer maps
# them onto (CMEX's 0x00 is the big parenthesis, and so on)
TALL_DELIMITERS = {  # (the others the layer cuts in halves, which are dropped)
    "\x00": r"\left(", "\x01": r"\right)", "\x08": r"\left\{", "\x09": r"\right\}",
}
# the parts that span a line without sitting on a baseline of their own: the tall
# delimiters, and the big signs
STANDING_LATEX = frozenset(TALL_DELIMITERS.values()) | {
    "\\" + name + " " for name in (*BIG_SIGNS.values(), "int", "iint", "oint")
}

LATEX_PLAIN = str.maketrans({  # characters the layer prints that LaTeX writes with others
    "\u2032": "'", "\u2033": "''", "\u2034": "'''", "\u00a0": " ", "\u2212": "-",
})
LATEX_SYMBOLS = {  # a character of the text layer -> the name LaTeX knows it by
    **dict(zip(
        "αβγδεϵζηθικλμνξπρστυφϕχψω",
        ["alpha", "beta", "gamma", "delta", "epsilon", "varepsilon", "zeta", "eta", "theta", "iota", "kappa", "lambda", "mu", "nu", "xi", "pi", "rho", "sigma", "tau", "upsilon", "phi", "varphi", "chi", "psi", "omega"],
    )),
    **dict(zip("ΓΔΘΛΞΠΣΦΨΩ", ["Gamma", "Delta", "Theta", "Lambda", "Xi", "Pi", "Sigma", "Phi", "Psi", "Omega"])),
    **dict(zip(
        "∓±×·⋅∗∘÷⊕⊗⊖⊙⊎∖",
        ["mp", "pm", "times", "cdot", "cdot", "ast", "circ", "div", "oplus", "otimes", "ominus", "odot", "uplus", "setminus"],
    )),
    **dict(zip(
        "≠≤≥≪≫≡≈≃≅∼∝∈∉∋⊂⊆⊃⊇∪∩∅∀∃∇∂√∫∬∮∑∏",
        ["neq", "leq", "geq", "ll", "gg", "equiv", "approx", "simeq", "cong", "sim", "propto", "in", "notin", "ni", "subset", "subseteq", "supset", "supseteq", "cup", "cap", "emptyset", "forall", "exists", "nabla", "partial", "sqrt", "int", "iint", "oint", "sum", "prod"],
    )),
    **dict(zip(
        "→←↔⇒⇐⇔↦⟶⟹↑↓↗↘⇀⇌",
        ["to", "gets", "leftrightarrow", "Rightarrow", "Leftarrow", "Leftrightarrow", "mapsto", "longrightarrow", "Longrightarrow", "uparrow", "downarrow", "nearrow", "searrow", "rightharpoonup", "rightleftharpoons"],
    )),
    **dict(zip(
        "∧∨¬⊥⊤∥∠⌈⌉⌊⌋⟨⟩‖°ℏℓℂℝℕℤℚℙıȷ",
        ["wedge", "vee", "neg", "perp", "top", "parallel", "angle", "lceil", "rceil", "lfloor", "rfloor", "langle", "rangle", "Vert", "degree", "hbar", "ell", "mathbb{C}", "mathbb{R}", "mathbb{N}", "mathbb{Z}", "mathbb{Q}", "mathbb{P}", "imath", "jmath"],
    )),
    "⋯": "cdots", "…": "ldots", "⋮": "vdots", "⋱": "ddots", "∞": "infty", "ℵ": "aleph",
    "□": "square", "▮": "blacksquare",
}
LATEX_ACCENTS = {  # a combining mark -> the accent it puts on the character before it
    "\u0300": "grave", "\u0301": "acute", "\u0302": "hat", "\u0303": "tilde", "\u0304": "bar",
    "\u0306": "breve", "\u0307": "dot", "\u0308": "ddot", "\u030c": "check", "\u20d7": "vec",
}
LATEX_ESCAPED = {
    "#": r"\#", "%": r"\%", "&": r"\&", "_": r"\_", "{": r"\{", "}": r"\}",
    "~": r"\~{}", "^": r"\^{}", "\\": r"\backslash ",
}


def latex_atoms(text: str, font: str = "") -> list[str]:
    """`text` as LaTeX atoms: one per character (a symbol's name is one atom); an accent
    mark is put on the atom it belongs to, before or after it. Characters no font
    draws are dropped."""
    atoms: list[str] = []
    big = bool(re.match(r"CMEX|MAEX|.*EX\d", font.upper()))  # an extensible-sign font
    for raw in text:
        if big and raw in TALL_DELIMITERS:
            atoms.append(TALL_DELIMITERS[raw])
            continue
        ch = raw.translate(LATEX_PLAIN)
        if not ch.isprintable():
            continue
        if ch.isspace():
            atoms.append(" ")
        elif ch in LATEX_PREFIX_ACCENTS:
            atoms.append(rf"\{LATEX_PREFIX_ACCENTS[ch]}{{}}")  # closed on the next atom
        elif ch in LATEX_ACCENTS and atoms and atoms[-1] != " ":
            atoms[-1] = rf"\{LATEX_ACCENTS[ch]}{{{atoms[-1]}}}"
        elif big and ch in BIG_SIGNS:
            atoms.append("\\" + BIG_SIGNS[ch] + " ")  # a space after the name: `\\inA` is no command
        elif ch in LATEX_SYMBOLS:
            atoms.append("\\" + LATEX_SYMBOLS[ch] + " ")
        elif ch in LATEX_ESCAPED:
            atoms.append(LATEX_ESCAPED[ch])
        else:
            atoms.append(ch)
    # an accent printed before its letter closes on it
    out: list[str] = []
    for atom in atoms:
        if out and out[-1].endswith("{}") and atom != " ":
            out[-1] = out[-1][:-2] + "{" + atom + "}"
        else:
            out.append(atom)
    return out


def _latex_run(text: str, italic: bool, font: str = "") -> str:
    """A span's text in LaTeX. Letters set upright that name a function (`lim`, `sin`,
    `max`) are set as its name: `\\mathrm{lim}`. Italic letters are variables, left as
    they are."""
    atoms = latex_atoms(text, font)
    if italic:
        return "".join(atoms)
    out: list[str] = []
    word: list[str] = []
    for atom in [*atoms, None]:
        if atom is not None and len(atom) == 1 and atom.isascii() and atom.isalpha():
            word.append(atom)
            continue
        if word:
            joined = "".join(word)
            out.append(rf"\mathrm{{{joined}}}" if joined.lower() in MATH_WORDS else joined)
            word = []
        if atom is not None:
            out.append(atom)
    return "".join(out)


FRACTION_BAR_HEIGHT = 1.5  # points: a rule this thin inside an equation is a fraction's bar
SCRIPT_RAISE = 0.25  # of the type size: a small part this far above its line's baseline is raised


def _token(span: dict, order: tuple[int, int, int]) -> dict:
    """A piece of the equation at its place on the page: a span as written, or (made
    later) a fraction standing for the parts a bar divides. `order` is where the
    layer has it: block, line and span, the order it was typeset in."""
    italic = bool(span["flags"] & 2) or bool(MATH_ITALIC.search(span["font"]))
    return {
        "box": pymupdf.Rect(span["bbox"]),
        "y": span["origin"][1],  # its baseline (a fraction's: the middle of its bar)
        "size": span["size"],
        "raised": bool(span["flags"] & 1),
        "order": order,
        "latex": _latex_run(span["text"], italic, span["font"]),
        "text": span["text"].strip(),
    }


def _dominant(tokens: list[dict]) -> float:
    """The type size most of `tokens` are set in: the equation's own."""
    weight: dict[float, int] = {}
    for t in tokens:
        weight[round(t["size"], 1)] = weight.get(round(t["size"], 1), 0) + len(t["text"]) + 1
    return max(weight, key=weight.get) if weight else 0.0


def _accented(tokens: list[dict]) -> list[dict]:
    """`tokens` in the order the layer has them (the order they were typeset in),
    each accent printed before its letter closed on it: the layer sets "ˆR" as two
    parts, the accent first, wherever their boxes lie."""
    tokens = sorted(tokens, key=lambda t: t["order"])
    merged: list[dict] = []
    for t in tokens:
        if merged and re.search(r"\\[a-zA-Z]+\{\}\}*$", merged[-1]["latex"]):
            last = merged[-1]
            last["latex"] = last["latex"][:-1] + t["latex"].lstrip() + "}"
            last["box"] |= t["box"]
            last["text"] += t["text"]
        else:
            merged.append(dict(t))
    # an accent whose letter is not in this line is nothing here
    return [t for t in merged if not re.fullmatch(r"\s*(\\[a-zA-Z]+\{\})+", t["latex"])]


def _closed(latex: str) -> str:
    """`latex` without the accents and scripts left empty: an accent whose letter the
    layer did not print, a script group with nothing in it. Inside out, so that an
    accent that was a letter's only content takes its script group with it."""
    while (cleaner := re.sub(r"\\[a-zA-Z]+\{\}|[\^_]\{\}", "", latex)) != latex:
        latex = cleaner
    return latex


LIMITS_BEFORE_SIGN = re.compile(r"(\^\{[^{}]*\}|_\{[^{}]*\})(\\(?:sum|prod|coprod|int|iint|oint) )")


def _signs_first(latex: str) -> str:
    """`latex` with a tall sign before the limits the layer typeset ahead of it
    (a line that opens with `^{X}\\prod` reads `\\prod^{X}`)."""
    while m := LIMITS_BEFORE_SIGN.match(latex):
        latex = m.group(2) + m.group(1) + latex[m.end() :]
    return latex


def _linear(tokens: list[dict], main: float) -> str:
    """`tokens`, left to right, in LaTeX: a run of parts set smaller that sit above
    the line's baseline is a superscript (`^{..}`), one on or below it a subscript
    (`_{..}`); the rest is written as it is."""
    tokens = _accented(tokens)
    full = [t for t in tokens if t["size"] >= SCRIPT_RATIO * main]
    # the line's baseline: where most of its full-size parts sit (a fraction's, a tall
    # sign's middle is elsewhere)
    weight: dict[float, int] = {}
    for t in full:
        weight[round(t["y"], 1)] = weight.get(round(t["y"], 1), 0) + len(t["text"]) + 1
    base = max(weight, key=weight.get) if weight else sum(t["y"] for t in tokens) / len(tokens)
    pieces: list[str] = []
    script = ""  # the kind of the run being written: "", "^" or "_"
    run: list[str] = []
    for t in tokens:
        small = t["size"] < SCRIPT_RATIO * main
        raised = t["y"] < base - SCRIPT_RAISE * main
        # a full-size part set a line's height or more above the baseline is an exponent
        # on something tall (a parenthesis), whatever its size
        kind = ("^" if raised else "_") if small or (t["raised"] and raised) else ""
        if not small and t["y"] < base - 0.6 * main:
            kind = "^"
        if t["latex"] in STANDING_LATEX:
            kind = ""  # a tall delimiter or a big sign is neither raised nor lowered
        if kind != script:
            if joined := "".join(run):
                pieces.append(f"{script}{{{joined}}}" if script else joined)
            run = []
            script = kind
        run.append(t["latex"])
    if joined := "".join(run):
        pieces.append(f"{script}{{{joined}}}" if script else joined)
    return _signs_first(_closed("".join(pieces)))


def _centred(token: dict, left: float, right: float) -> bool:
    """Whether a part of the equation lies sideways within `left`..`right`."""
    return left <= (token["box"].x0 + token["box"].x1) / 2 <= right


def _fractions(tokens: list[dict], bars: list[pymupdf.Rect], main: float) -> list[dict]:
    """`tokens` with each bar's numerator and denominator made one fraction. The
    narrowest bars go first, so a fraction inside a fraction is one part of the
    outer one."""
    for bar in bars:
        left, right = bar.x0 - 2, bar.x1 + 2  # the bar's reach, a little grown
        # by baseline: a tall sign (a sum) reaches below the bar its numerator stands on
        above = [t for t in tokens if t["y"] <= bar.y0 + 1 and _centred(t, left, right)]
        below = [t for t in tokens if t["y"] >= bar.y1 - 1 and _centred(t, left, right)]
        if not above or not below:
            continue
        members = above + below
        box = pymupdf.Rect(bar)
        for t in members:
            box |= t["box"]
        tokens = [t for t in tokens if t not in members]
        # a fraction set wholly smaller than the line is read at its own size
        own = main if any(t["size"] >= SCRIPT_RATIO * main for t in members) else (_dominant(members) or main)
        tokens.append(
            {
                "box": box,
                "y": (bar.y0 + bar.y1) / 2,
                "size": main,
                "raised": False,
                "order": min(t["order"] for t in members),
                "latex": rf"\frac{{{_linear(above, own)}}}{{{_linear(below, own)}}}",
                "text": " ".join(t["text"] for t in members),
            }
        )
    return tokens


def equation_latex(path: Path, number: int, rect: tuple[float, float, float, float]) -> dict | None:
    """The equation printed in `rect` of page `number`: `{"text": its text as the
    layer has it, "latex": its LaTeX, or None when none could be made}`. None when
    the page or the region does not exist.

    The transcription reads the layer's layout, not only its characters: a part set
    smaller above its line's baseline is a superscript (`^{}`), one on or below it a
    subscript (`_{}`); a thin rule with type above and below it is a fraction
    (`\\frac{}{}`); the big signs an extensible font holds at letters are read as
    themselves (`\\sum`); lines are kept apart. Tall delimiters, which the layer maps
    onto control characters, are lost: the LaTeX is a reading of the equation, to be
    checked against the page by the agent, which is sent the crop. `rect` is a box of
    the page as displayed, as `crop_region` takes it.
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
            if clip.is_empty:
                return None
            spans = [
                _token(span, (b, i, s))
                for b, block in enumerate(page.get_text("dict", clip=clip)["blocks"])
                for i, line in enumerate(block.get("lines", []))
                for s, span in enumerate(line["spans"])
                if span["text"].strip()
            ]
            # the rules of the page inside the region: a fraction's bar is among them
            rules = [
                pymupdf.Rect(drawing["rect"])
                for drawing in page.get_drawings()
                if clip.contains(pymupdf.Rect(drawing["rect"]))
            ]
    except (RuntimeError, OSError, ValueError):
        return None
    if not spans:
        return {"text": "", "latex": None}
    tokens = spans
    main = _dominant(tokens)
    # a fraction: a thin rule with type above it and type below, within its reach
    bars = sorted(
        (bar for bar in rules if bar.height <= FRACTION_BAR_HEIGHT and 3 <= bar.width <= clip.width),
        key=lambda bar: bar.width,
    )
    tokens = _fractions(tokens, bars, main)
    # the tokens into lines by the baseline of the full-size ones; a superscript, a
    # subscript or a fraction sits at the nearest line's baseline
    bases: list[float] = []
    # a tall delimiter spans the line and does not sit on a baseline of its own
    for y in sorted(
        t["y"] for t in tokens
        if t["size"] >= SCRIPT_RATIO * main and t["latex"] not in STANDING_LATEX
    ):
        if not bases or y - bases[-1] > 0.6 * main:
            bases.append(y)
    if not bases:
        bases = [sum(t["y"] for t in tokens) / len(tokens)]
    rows: list[list[dict]] = [[] for _ in bases]
    for t in tokens:
        rows[min(range(len(bases)), key=lambda i: abs(bases[i] - t["y"]))].append(t)
    # a short part alone in its row, high or low, that stands over the row before
    # (the exponent of a tall parenthesis, a denominator without a bar) is that row's
    lone = [row for row in rows if len(row) == 1 and len(row[0]["text"]) <= 3]
    rest = [row for row in rows if row not in lone]
    for row in lone:
        # over the row's extent, grown past a tall parenthesis the layer drops
        over = [
            other
            for other in rest
            if min(t["box"].x0 for t in other) - main <= row[0]["box"].x0
            and row[0]["box"].x1 <= max(t["box"].x1 for t in other) + 1.5 * main
        ]
        if over:
            min(over, key=lambda other: abs(other[0]["y"] - row[0]["y"])).append(row[0])
        else:
            rest.append(row)
    rows = sorted(rest, key=lambda row: min(t["y"] for t in row))
    # the equation's number at the end of a line is the page's, not the equation's
    latex_lines = [
        re.sub(r"\s*\(\d+(?:\.\d+)*[a-z]?\)$", "", _linear(row, main)).strip() for row in rows
    ]
    latex_lines = [line for line in latex_lines if line]
    text = printable(
        " ".join(" ".join(t["text"] for t in sorted(row, key=lambda t: t["order"])) for row in rows)
    ).strip()
    if not latex_lines:
        return {"text": text, "latex": None}
    body = latex_lines[0] if len(latex_lines) == 1 else (
        "\\begin{gathered}" + " \\\\ ".join(latex_lines) + "\\end{gathered}"
    )
    return {"text": text, "latex": body or None}


def text_in(path: Path, number: int, quads: list[tuple[float, float, float, float]]) -> str:
    """The words printed inside the boxes `quads` of page `number` (boxes of the page
    as displayed), in reading order: the text of what the reader selected. Empty when
    the page cannot be read or holds no word there."""
    try:
        with pymupdf.open(path) as doc:
            if not 1 <= number <= doc.page_count:
                return ""
            page = doc[number - 1]
            rotation = page.rotation
            page.set_rotation(0)
            box = page.rect
            if rotation in (90, 270):
                box = pymupdf.Rect(0, 0, box.height, box.width)  # the page as displayed
            boxes = [to_pdf_rect(q, rotation, box.width, box.height) for q in quads]
            words = page.get_text("words")  # x0, y0, x1, y1, word, block, line, number
    except (RuntimeError, OSError, ValueError):
        return ""
    kept = sorted(
        (
            w for w in words
            if any(b.contains(pymupdf.Point((w[0] + w[2]) / 2, (w[1] + w[3]) / 2)) for b in boxes)
        ),
        key=lambda w: (w[5], w[6], w[7]),
    )
    out: list[str] = []
    row = None
    for w in kept:
        # a word the line's end broke in two is one word again
        if out and (w[5], w[6]) != row and w[4][:1].islower() and out[-1].endswith("-"):
            out[-1] = out[-1][:-1] + w[4]
            continue
        out.append(w[4])
        row = (w[5], w[6])
    return " ".join(out)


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


def crop_region(
    path: Path, number: int, rect: tuple[float, float, float, float], zoom: float = CROP_ZOOM
) -> bytes | None:
    """One region of page `number` as PNG at `zoom` times the page's size, for a
    vision model to read.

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
                clip=clip, matrix=pymupdf.Matrix(zoom, zoom), alpha=False
            )
            return pixmap.tobytes("png")
    except (RuntimeError, OSError, ValueError):
        return None


ANNOT_OPACITY = 0.32  # a highlight's, as the app shades a kept passage on the page


def annotated(path: Path, marks: list[dict]) -> bytes:
    """A copy of the PDF with a highlight on each mark: its `page`, the note's boxes of
    the page as displayed, its `color` ("#rrggbb") and the `words` the highlight
    carries, read wherever a PDF reader opens its annotations. Each page keeps the way
    the file turns it. Raises what PyMuPDF raises when the file cannot be read."""
    with pymupdf.open(path) as doc:
        for mark in marks:
            if mark["page"] > doc.page_count:
                continue
            page = doc[mark["page"] - 1]
            rotation = page.rotation
            page.set_rotation(0)
            box = page.rect
            if rotation in (90, 270):
                box = pymupdf.Rect(0, 0, box.height, box.width)  # the page as displayed
            boxes = [to_pdf_rect(q, rotation, box.width, box.height) & page.rect for q in mark["quads"]]
            boxes = [b for b in boxes if not b.is_empty]
            if boxes:
                annot = page.add_highlight_annot(boxes)
                annot.set_colors(stroke=_rgb(mark["color"]))
                annot.set_opacity(ANNOT_OPACITY)
                annot.set_info(content=mark["words"])
                annot.update()
            page.set_rotation(rotation)
        return doc.tobytes(garbage=3, deflate=True)
