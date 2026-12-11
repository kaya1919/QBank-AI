"""Figures cut out of source PDFs, for image-based questions.

A textbook page is not a set of tidy pictures. NCERT pages carry a full-page background
picture and a watermark, and draw activity boxes, tables and rules as vector lines, so taking
"every picture on the page" finds nothing useful. A figure is found from its caption instead
("Figure 11.2", "Fig. 7.1"): the drawings and pictures just above or beside a caption are the
figure. Figures without a caption are left out, because nothing says what they show.

Each figure is saved once as a PNG named by the SHA-256 of its bytes, and the list of figures
in a PDF is cached by the PDF's own hash, like its text.
"""

import hashlib
import json
import logging
import re
import threading
from collections import Counter
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

import pymupdf

from backend.question_banks_cbse.source_text import SourceDocument

logger = logging.getLogger(__name__)

BACKEND_ROOT = Path(__file__).resolve().parent
FIGURE_CACHE_DIR = BACKEND_ROOT / "cache" / "figures"
IMAGE_STORAGE_DIR = BACKEND_ROOT / "images"
# Bump when the way figures are found changes, so cached lists are made again.
FIGURE_CACHE_VERSION = 2  # 2: symbols drawn in tables

# "Figure 11.2", "Fig. 7.1", "Fig 3.4 (a)". A body sentence that starts with the label
# ("Figure 11.7 shows a combination of resistors") is a reference, not a caption.
_CAPTION = re.compile(r"^\s*(Fig(?:ure)?\.?\s*(\d{1,2}(?:\.\d{1,2}){0,2}))\b", re.IGNORECASE)
_REFERENCE_VERBS = re.compile(
    r"^(?:shows?|is|are|was|were|gives?|represents?|illustrates?|depicts?|has|have|indicates?|"
    r"below|above|we|here|also|and|in|on)\b",
    re.IGNORECASE,
)
_CAPTION_ANYWHERE = re.compile(r"\bFig(?:ure)?\.?\s*\d", re.IGNORECASE)
CAPTION_MAX_WORDS = 45

# Sizes are in PDF points (1/72 inch) and fractions of the page.
BACKGROUND_SHARE = 0.3  # an image box on this share of pages is page decoration
BACKGROUND_AREA = 0.5  # an image this large is a page background or a scan
FRAME_AREA = 0.08  # a bare rectangle this large is a box around text, not a figure
PANEL_AREA = 0.02  # a filled shape this large with no outline is a shaded panel
RULE_WIDTH = 0.6  # a line this wide and flat is a rule between sections
CLUSTER_GAP = 6
MIN_SIDE = 25
MIN_AREA = 2500
ABOVE_GAP = 90  # a caption sits at most this far below its figure
BESIDE_GAP = 40
BELOW_GAP = 40
LABEL_REACH = 12  # labels written as text just outside the drawn lines
LABEL_MAX_CHARS = 25
LABEL_MAX_WIDTH = 120
MAX_SENTENCES_IN_FIGURE = 3
PADDING = 4
# Render at up to 200 dpi, with the longer side at most this many pixels: sharp enough to
# read labels, and about one 768-pixel tile, which Gemini counts as 258 input tokens.
RENDER_DPI = 200
MAX_SIDE_PX = 1000
TOKENS_PER_TILE = 258
TILE_PX = 768

_SHA = re.compile(r"^[0-9a-f]{64}$")


@dataclass(frozen=True)
class Figure:
    source_id: int | str
    page: int  # counted from 1, as printed in page labels
    label: str  # "Figure 11.2"
    caption: str  # what the book says it shows, without the label
    sha256: str  # of the PNG
    width: int
    height: int

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @property
    def input_tokens(self) -> int:
        """What Gemini charges to read it: 258 tokens per 768-pixel tile."""
        tiles = -(-self.width // TILE_PX) * -(-self.height // TILE_PX)
        return TOKENS_PER_TILE * max(tiles, 1)


def image_path(sha256: str) -> Path | None:
    """Where a stored figure lives, or None for a name that is not a SHA-256."""
    if not _SHA.fullmatch(sha256 or ""):
        return None
    return IMAGE_STORAGE_DIR / f"{sha256}.png"


def image_bytes(sha256: str) -> bytes | None:
    path = image_path(sha256)
    if path is None or not path.is_file():
        return None
    return path.read_bytes()


def _cache_path(pdf_sha256: str) -> Path:
    return FIGURE_CACHE_DIR / f"{pdf_sha256}.json"


def remove_cached_figures(pdf_sha256: str) -> None:
    """Forget a PDF's figure list. The PNGs stay: saved questions may still show them."""
    _cache_path(pdf_sha256).unlink(missing_ok=True)


def cached_figures(document: SourceDocument) -> list[Figure] | None:
    """The figures already found in a PDF, or None when it has not been searched yet."""
    cache = _cache_path(document.sha256)
    if not cache.is_file():
        return None
    try:
        data = json.loads(cache.read_text(encoding="utf-8"))
        if data.get("version") != FIGURE_CACHE_VERSION:
            return None
        figures = [Figure(source_id=document.source_id, **item) for item in data["figures"]]
    except (ValueError, KeyError, TypeError, OSError):
        logger.warning("Ignoring an unreadable figure cache for %s", document.file_name)
        return None
    if not all((image_path(item.sha256) or Path()).is_file() for item in figures):
        return None
    return figures


# One search per PDF at a time: a second caller waits for the first instead of repeating it.
_locks: dict[str, threading.Lock] = {}
_locks_guard = threading.Lock()


def _lock_for(pdf_sha256: str) -> threading.Lock:
    with _locks_guard:
        return _locks.setdefault(pdf_sha256, threading.Lock())


def read_figures(document: SourceDocument) -> list[Figure]:
    """The captioned figures in a PDF, cut out and stored on the first call, then cached.

    The first search takes a few seconds for a chapter, and over a minute for a large
    scanned-quality PDF, so the upload starts it in the background (see search_in_background)."""
    found = cached_figures(document)
    if found is not None:
        return found
    with _lock_for(document.sha256):
        found = cached_figures(document)
        if found is not None:
            return found
        try:
            items = _extract(document.path)
        except Exception:  # PyMuPDF raises several unrelated error types; figures are optional.
            logger.warning("Could not read figures from %s", document.file_name, exc_info=True)
            items = []
        FIGURE_CACHE_DIR.mkdir(parents=True, exist_ok=True)
        _cache_path(document.sha256).write_text(
            json.dumps({"version": FIGURE_CACHE_VERSION, "figures": items}, ensure_ascii=False),
            encoding="utf-8",
        )
        return [Figure(source_id=document.source_id, **item) for item in items]


def is_searching(document: SourceDocument) -> bool:
    return _lock_for(document.sha256).locked()


def search_in_background(document: SourceDocument) -> None:
    """Start looking for a PDF's figures without waiting, unless that is done or under way."""
    if cached_figures(document) is not None or is_searching(document):
        return
    threading.Thread(target=read_figures, args=(document,), daemon=True).start()


# --- Finding figures ------------------------------------------------------------------------


def _box_key(rect: pymupdf.Rect) -> tuple[int, int, int, int]:
    return (round(rect.x0), round(rect.y0), round(rect.x1), round(rect.y1))


def _background_boxes(pdf: pymupdf.Document) -> set[tuple[int, int, int, int]]:
    """Image boxes repeated on many pages: page backgrounds, watermarks and logos."""
    counts: Counter[tuple[int, int, int, int]] = Counter()
    for page in pdf:
        counts.update({_box_key(pymupdf.Rect(info["bbox"])) for info in page.get_image_info()})
    threshold = max(2, BACKGROUND_SHARE * pdf.page_count)
    return {box for box, count in counts.items() if count >= threshold}


def _is_background(rect: pymupdf.Rect, page_area: float, background: set) -> bool:
    return _box_key(rect) in background or rect.get_area() >= BACKGROUND_AREA * page_area


Box = tuple[float, float, float, float]


def _figure_drawings(page: pymupdf.Page, sentences: list[Box]) -> list[Box]:
    """Boxes of the vector paths that can belong to a figure: not frames, panels or rules.

    `sentences` are the boxes of long text lines; a plain box around two of them is a frame
    (a question box, a heading bar), however small. Plain tuples, not PyMuPDF rectangles:
    a page can have thousands of paths, and rectangle objects made this take half a minute."""
    page_width, page_height = page.rect.width, page.rect.height
    page_area = page.rect.get_area()
    kept = []
    # The raw form: get_drawings() builds a point object for every corner, which took over a
    # minute on a 25-page biology chapter.
    for drawing in page.get_cdrawings():
        x0, y0, x1, y1 = drawing["rect"]
        if not (x1 > 0 and y1 > 0 and x0 < page_width and y0 < page_height):
            continue  # off the page, such as printer's crop marks
        # Some paths report enormous coordinates; only the part on the page matters.
        x0, y0 = max(x0, 0.0), max(y0, 0.0)
        x1, y1 = min(x1, page_width), min(y1, page_height)
        width, height = x1 - x0, y1 - y0
        if width < 0 or height < 0:
            continue
        area = width * height
        if area >= 0.4 * page_area:
            continue
        plain_box = all(item[0] in ("re", "qu") for item in drawing["items"])
        if plain_box and area >= FRAME_AREA * page_area:
            continue
        if plain_box and area >= MIN_AREA:
            inside = sum(
                1 for a, b, c, d in sentences if a >= x0 and b >= y0 and c <= x1 and d <= y1
            )
            if inside >= 2:
                continue
        if drawing.get("fill") is not None and drawing.get("color") is None:
            if area >= PANEL_AREA * page_area:
                continue
        if width >= RULE_WIDTH * page_width and height < 3:
            continue
        kept.append((x0, y0, x1, y1))
    return kept


MERGE_CELL = 2.0  # points per cell of the occupancy grid


def _components(boxes: list[Box], gap: float, width: float, height: float) -> list[Box]:
    """Group boxes lying within `gap` of each other, and return each group's outline.

    The boxes, grown by half the gap, are marked on a coarse grid of the page, and connected
    marked cells form a group. Comparing every box with every other took minutes on a
    chemistry page drawn with thousands of small paths."""
    columns = int(width / MERGE_CELL) + 2
    rows = int(height / MERGE_CELL) + 2
    marked = bytearray(columns * rows)
    half = gap / 2
    first_cell: list[int] = []
    for x0, y0, x1, y1 in boxes:
        c0 = max(0, int((x0 - half) / MERGE_CELL))
        c1 = min(columns - 1, int((x1 + half) / MERGE_CELL))
        r0 = max(0, int((y0 - half) / MERGE_CELL))
        r1 = min(rows - 1, int((y1 + half) / MERGE_CELL))
        span = b"\x01" * (c1 - c0 + 1)
        for row in range(r0, r1 + 1):
            marked[row * columns + c0 : row * columns + c1 + 1] = span
        first_cell.append(r0 * columns + c0)
    label = [0] * (columns * rows)
    count = 0
    for start in first_cell:
        if label[start]:
            continue
        count += 1
        label[start] = count
        stack = [start]
        while stack:
            cell = stack.pop()
            row, column = divmod(cell, columns)
            for neighbour, inside in (
                (cell - 1, column > 0),
                (cell + 1, column < columns - 1),
                (cell - columns, row > 0),
                (cell + columns, row < rows - 1),
            ):
                if inside and marked[neighbour] and not label[neighbour]:
                    label[neighbour] = count
                    stack.append(neighbour)
    groups: dict[int, list[float]] = {}
    for (x0, y0, x1, y1), cell in zip(boxes, first_cell, strict=True):
        group = groups.setdefault(label[cell], [x0, y0, x1, y1])
        group[0], group[1] = min(group[0], x0), min(group[1], y0)
        group[2], group[3] = max(group[2], x1), max(group[3], y1)
    return [tuple(group) for group in groups.values()]


def _merge(boxes: list[Box], gap: float, width: float, height: float) -> list[pymupdf.Rect]:
    """Join boxes that touch or lie within `gap` of each other. The outlines of two groups can
    overlap where none of their parts do, so outlines are joined again until none overlap."""
    merged = _components(boxes, gap, width, height)
    changed = True
    while changed:
        changed = False
        result: list[list[float]] = []
        for x0, y0, x1, y1 in merged:
            for other in result:
                if other[0] <= x1 and other[2] >= x0 and other[1] <= y1 and other[3] >= y0:
                    other[0], other[1] = min(other[0], x0), min(other[1], y0)
                    other[2], other[3] = max(other[2], x1), max(other[3], y1)
                    changed = True
                    break
            else:
                result.append([x0, y0, x1, y1])
        merged = [tuple(box) for box in result]
    return [pymupdf.Rect(box) for box in merged]


def _caption_blocks(blocks: list[dict[str, Any]]) -> list[tuple[pymupdf.Rect, str, str]]:
    """(box, label, caption text) for every caption that starts a text block on the page."""
    found = []
    for block in blocks:
        if block.get("type") != 0:
            continue
        text = " ".join("".join(span["text"] for span in line["spans"]) for line in block["lines"])
        text = re.sub(r"\s+", " ", text).strip()
        match = _CAPTION.match(text)
        if not match:
            continue
        number = match.group(2)
        # Some books print a bold caption by overprinting it, so the label repeats.
        same_label = re.compile(rf"Fig(?:ure)?\.?\s*{re.escape(number)}\b", re.IGNORECASE)
        rest = re.sub(r"\s+", " ", same_label.sub(" ", text)).strip(" .:-–")
        if _REFERENCE_VERBS.match(rest) or len(rest.split()) > CAPTION_MAX_WORDS:
            continue
        label_word = "Figure" if match.group(1).casefold().startswith("figure") else "Fig."
        found.append((pymupdf.Rect(block["bbox"]), f"{label_word} {number}", rest))
    return found


def _x_overlap(a: pymupdf.Rect, b: pymupdf.Rect) -> float:
    return min(a.x1, b.x1) - max(a.x0, b.x0)


def _y_overlap(a: pymupdf.Rect, b: pymupdf.Rect) -> float:
    return min(a.y1, b.y1) - max(a.y0, b.y0)


def _figure_for_caption(
    caption: pymupdf.Rect, regions: list[pymupdf.Rect], taken: set[int]
) -> int | None:
    """The region a caption describes: just above it, else beside it, else just below."""
    best: tuple[float, int] | None = None
    for index, region in enumerate(regions):
        if index in taken:
            continue
        score = None
        if region.y1 <= caption.y0 + 4 and _x_overlap(region, caption) > 0:
            gap = caption.y0 - region.y1
            score = gap if gap <= ABOVE_GAP else None
        elif _y_overlap(region, caption) > 0:
            gap = max(caption.x0 - region.x1, region.x0 - caption.x1)
            score = gap + 10 if gap <= BESIDE_GAP else None
        elif region.y0 >= caption.y1 - 4 and _x_overlap(region, caption) > 0:
            gap = region.y0 - caption.y1
            score = gap + 20 if gap <= BELOW_GAP else None
        if score is not None and (best is None or score < best[0]):
            best = (score, index)
    return best[1] if best else None


_NUMBERED_HEADING = re.compile(r"^\s*\d+(?:\.\d+)+\s+\S")
LABEL_BLOCK_MAX_LINES = 5
LABEL_LINE_MAX_CHARS = 40


@dataclass
class _TextLine:
    box: pymupdf.Rect
    text: str
    size: float
    in_label_block: bool  # a short block of short lines, as labels are
    in_caption: bool


def _text_lines(blocks: list[dict[str, Any]]) -> tuple[list[_TextLine], float]:
    """Every text line on the page, and the body text size (the size most characters use)."""
    sizes: Counter[float] = Counter()
    lines: list[_TextLine] = []
    for block in blocks:
        if block.get("type") != 0:
            continue
        texts = ["".join(span["text"] for span in line["spans"]).strip() for line in block["lines"]]
        block_text = " ".join(texts)
        short_block = len(block["lines"]) <= LABEL_BLOCK_MAX_LINES and all(
            len(text) <= LABEL_LINE_MAX_CHARS for text in texts
        )
        caption = bool(_CAPTION.match(block_text))
        for line, text in zip(block["lines"], texts, strict=True):
            if not text:
                continue
            size = max((span["size"] for span in line["spans"]), default=0.0)
            for span in line["spans"]:
                sizes[round(span["size"], 1)] += len(span["text"])
            lines.append(_TextLine(pymupdf.Rect(line["bbox"]), text, size, short_block, caption))
    body_size = sizes.most_common(1)[0][0] if sizes else 10.0
    return lines, body_size


def _is_label(line: _TextLine, body_size: float) -> bool:
    """Labels are short lines in short blocks, no larger than body text, and not headings."""
    return (
        line.in_label_block
        and not line.in_caption
        and len(line.text) <= LABEL_MAX_CHARS
        and line.box.width <= LABEL_MAX_WIDTH
        and line.size <= body_size + 0.5
        and not _NUMBERED_HEADING.match(line.text)
        and not _CAPTION.match(line.text)
    )


def _grow(rect: pymupdf.Rect, by: float) -> pymupdf.Rect:
    return pymupdf.Rect(rect.x0 - by, rect.y0 - by, rect.x1 + by, rect.y1 + by)


def _regions(page: pymupdf.Page, background: set, lines: list[_TextLine]) -> list[pymupdf.Rect]:
    page_area = page.rect.get_area()
    width, height = page.rect.width, page.rect.height
    sentences = [tuple(line.box) for line in lines if len(line.text) > LABEL_LINE_MAX_CHARS]
    boxes = _figure_drawings(page, sentences)
    boxes += [
        tuple(pymupdf.Rect(info["bbox"]) & page.rect)
        for info in page.get_image_info()
        if not _is_background(pymupdf.Rect(info["bbox"]), page_area, background)
    ]
    # A straight wire or axis has no width or no height. Kept as it is, such a box counts as
    # empty and never joins the rest of its figure: a circuit came out in halves. Paths drawn
    # off the page (printer's crop marks) are dropped.
    boxes = [
        (x0 - 0.5, y0 - 0.5, x1 + 0.5, y1 + 0.5)
        for x0, y0, x1, y1 in boxes
        if x1 >= x0 and y1 >= y0 and x1 > 0 and y1 > 0 and x0 < width and y0 < height
    ]
    return _merge(boxes, CLUSTER_GAP, width, height)


def _render(page: pymupdf.Page, clip: pymupdf.Rect) -> pymupdf.Pixmap:
    scale = min(RENDER_DPI / 72, MAX_SIDE_PX / max(clip.width, clip.height))
    return page.get_pixmap(matrix=pymupdf.Matrix(scale, scale), clip=clip, alpha=False)


def _store_png(png: bytes) -> str:
    digest = hashlib.sha256(png).hexdigest()
    IMAGE_STORAGE_DIR.mkdir(parents=True, exist_ok=True)
    target = IMAGE_STORAGE_DIR / f"{digest}.png"
    if not target.exists():
        target.write_bytes(png)
    return digest


# --- Symbols in a table ----------------------------------------------------------------------
# A table such as "Table 11.1 Symbols of some commonly used components" draws one symbol per
# numbered row, beside the row's name, and has no figure captions. Each row's drawing becomes
# its own figure, labelled "Table 11.1 (9)", with the row's name as its caption. The table may
# run on to the next page, where its rows keep counting.

_TABLE_CAPTION = re.compile(r"^\s*Table\s+(\d{1,2}(?:\.\d{1,2})?)\b", re.IGNORECASE)
_TABLE_ANYWHERE = re.compile(r"\bTable\s+\d", re.IGNORECASE)
_ROW_NUMBER = re.compile(r"\d{1,2}")
ROW_NAME_REACH = 80  # the row's name starts this close to the right of its number
ROW_REACH = 32  # a symbol's centre lies this close, up or down, to its row number's centre
CELL_FILL_AREA = 1500  # a filled shape without outline this large is a cell's shading
SYMBOL_MAX_SIDE = 260
SYMBOL_MIN_SIDE = 12


@dataclass
class _OpenTable:
    label: str  # "Table 11.1"
    last_row: int


def _table_caption(lines: list[_TextLine]) -> tuple[str, float, float] | None:
    """The last table caption on the page: its label, where it ends and where it starts.
    The last one, because only it can run on to the next page."""
    found = None
    for line in sorted(lines, key=lambda line: line.box.y0):
        match = _TABLE_CAPTION.match(line.text)
        if match and not _REFERENCE_VERBS.match(line.text[match.end() :].strip()):
            found = (f"Table {match.group(1)}", line.box.y1, line.box.y0)
    return found
    return None


def _table_symbols(
    page: pymupdf.Page, lines: list[_TextLine], table: _OpenTable, top: float
) -> tuple[list[tuple[pymupdf.Rect, str, str]], list[pymupdf.Rect]]:
    """Crops of the symbols drawn in a table's numbered rows below `top`, with the text kept
    inside them (+ and − marks, "A", "or"). Rows must count on from table.last_row."""
    width = page.rect.width
    numbers = sorted(
        (line for line in lines
         if _ROW_NUMBER.fullmatch(line.text) and line.box.y0 >= top and line.box.x0 < 0.3 * width),
        key=lambda line: line.box.y0,
    )
    rows: list[tuple[int, _TextLine]] = []
    for line in numbers:
        if int(line.text) == table.last_row + len(rows) + 1:
            rows.append((int(line.text), line))
    if not rows:
        return [], []
    def centre(box: pymupdf.Rect) -> float:
        return (box.y0 + box.y1) / 2

    def nearest_row(box: pymupdf.Rect) -> tuple[int, _TextLine]:
        return min(rows, key=lambda item: abs(centre(item[1].box) - centre(box)))

    # Each name line belongs to the row whose number is level with it.
    parts_of: dict[int, list[_TextLine]] = {}
    left = min(row.box.x1 for _, row in rows)
    for line in lines:
        if not left < line.box.x0 <= left + ROW_NAME_REACH:
            continue
        number, row = nearest_row(line.box)
        if abs(centre(row.box) - centre(line.box)) <= ROW_REACH:
            parts_of.setdefault(number, []).append(line)
    names = {
        number: " ".join(part.text for part in sorted(parts, key=lambda p: p.box.y0))
        for number, parts in parts_of.items()
    }
    name_right = max((part.box.x1 for parts in parts_of.values() for part in parts), default=0.0)
    if not name_right:
        return [], []
    first_top = rows[0][1].box.y0 - ROW_REACH
    last_bottom = rows[-1][1].box.y1 + ROW_REACH
    boxes: list[Box] = []
    for drawing in page.get_cdrawings():
        x0, y0, x1, y1 = drawing["rect"]
        if x0 <= name_right + 2 or y0 < first_top or y1 > last_bottom or x1 > width:
            continue
        w, h = x1 - x0, y1 - y0
        if drawing.get("color") is None and w * h >= CELL_FILL_AREA:
            continue  # a cell's shading
        if max(w, h) > SYMBOL_MAX_SIDE:
            continue  # a ruling line of the table
        stroke = drawing.get("color")
        if stroke is not None and drawing.get("fill") is None and min(stroke) >= 0.9:
            continue  # white lines between the cells
        if len(drawing["items"]) == 1 and drawing["items"][0][0] == "l" and h > 2 * ROW_REACH:
            continue  # a column divider
        boxes.append((x0 - 0.5, y0 - 0.5, x1 + 0.5, y1 + 0.5))
    clusters = _merge(boxes, CLUSTER_GAP, width, page.rect.height) if boxes else []
    per_row: dict[int, pymupdf.Rect] = {}
    for cluster in clusters:
        number, row = nearest_row(cluster)
        if abs(centre(row.box) - centre(cluster)) > ROW_REACH + cluster.height / 2:
            continue
        if number in per_row:
            per_row[number].include_rect(cluster)
        else:
            per_row[number] = pymupdf.Rect(cluster)
    table.last_row = rows[-1][0]
    crops: list[tuple[pymupdf.Rect, str, str]] = []
    keep: list[pymupdf.Rect] = []
    for number, body in sorted(per_row.items()):
        if max(body.width, body.height) < SYMBOL_MIN_SIDE or not names.get(number):
            continue
        # Text inside the symbol's cell: polarity marks, a meter's letter, "or" between two
        # versions of a symbol.
        inside = [
            line.box for line in lines
            if line.box.x0 > name_right and line.box.intersects(_grow(body, LABEL_REACH))
            and len(line.text) <= 4
        ]
        for box in inside:
            body.include_rect(box)
        keep.extend(inside)
        crop = _grow(body, PADDING + 2) & page.rect
        crops.append((crop, f"{table.label} ({number})", names[number]))
    return crops, keep


def _extract(path: Path) -> list[dict[str, Any]]:
    figures: list[dict[str, Any]] = []
    labels_seen: set[str] = set()
    open_table: _OpenTable | None = None
    with pymupdf.open(path) as pdf:
        background = _background_boxes(pdf)
        for page in pdf:
            # Most pages have no caption; a plain text search finds those cheaply.
            plain = page.get_text()
            has_figure = bool(_CAPTION_ANYWHERE.search(plain))
            if not has_figure and open_table is None and not _TABLE_ANYWHERE.search(plain):
                continue
            blocks = page.get_text("dict")["blocks"]
            lines, body_size = _text_lines(blocks)
            table_crops: list[tuple[pymupdf.Rect, str, str]] = []
            keep_text: list[pymupdf.Rect] = []
            found_table = _table_caption(lines)
            if open_table is not None:
                # Rows of the previous page's table, above any new table's caption.
                bottom = found_table[2] if found_table else page.rect.height
                before = open_table.last_row
                above = [line for line in lines if line.box.y1 <= bottom]
                table_crops, keep_text = _table_symbols(page, above, open_table, 0.0)
                if open_table.last_row == before:
                    open_table = None  # the table did not go on to this page
            if found_table is not None:
                open_table = _OpenTable(found_table[0], 0)
                crops_here, keep_here = _table_symbols(page, lines, open_table, found_table[1])
                table_crops += crops_here
                keep_text += keep_here
            captions = [
                item for item in _caption_blocks(blocks) if item[1].casefold() not in labels_seen
            ] if has_figure else []
            if not captions and not table_crops:
                continue
            page_area = page.rect.get_area()
            regions = _regions(page, background, lines) if captions else []
            big = [
                index
                for index, region in enumerate(regions)
                if min(region.width, region.height) >= MIN_SIDE and region.get_area() >= MIN_AREA
            ]
            taken: set[int] = set(range(len(regions))) - set(big)
            crops = [crop for crop in table_crops if crop[1].casefold() not in labels_seen]
            labels_seen.update(label.casefold() for _, label, _ in crops)
            for caption_box, label, caption in captions:
                index = _figure_for_caption(caption_box, regions, taken)
                if index is None:
                    continue
                taken.add(index)
                body = pymupdf.Rect(regions[index])
                # Small separate pieces inside or touching the figure: arrows, label marks.
                # A long thin piece is a rule between sections, not part of the figure.
                for other, region in enumerate(regions):
                    if (
                        other not in big
                        and max(region.width, region.height) <= 60
                        and region.intersects(_grow(body, 15))
                    ):
                        body.include_rect(region)
                # Labels written as text on or just outside the drawn lines.
                labels = [
                    line.box
                    for line in lines
                    if _is_label(line, body_size) and line.box.intersects(_grow(body, LABEL_REACH))
                ]
                for box in labels:
                    body.include_rect(box)
                keep_text.extend(labels)
                crop = _grow(body, PADDING) & page.rect
                # The caption is never shown: it can give the answer away.
                if crop.intersects(caption_box):
                    if caption_box.y0 + caption_box.y1 >= crop.y0 + crop.y1:
                        crop.y1 = min(crop.y1, caption_box.y0 - 1)
                    else:
                        crop.y0 = max(crop.y0, caption_box.y1 + 1)
                if crop.is_empty or crop.get_area() < MIN_AREA or crop.get_area() > 0.8 * page_area:
                    continue
                # Sentences inside the crop mean it swallowed a text box: better no figure
                # than a figure with a blank question box beside it.
                sentences = sum(
                    1
                    for line in lines
                    if len(line.text) > LABEL_LINE_MAX_CHARS
                    and not line.in_caption
                    and pymupdf.Point(
                        (line.box.x0 + line.box.x1) / 2, (line.box.y0 + line.box.y1) / 2
                    )
                    in crop
                )
                if sentences >= MAX_SENTENCES_IN_FIGURE:
                    continue
                crops.append((crop, label, caption))
                labels_seen.add(label.casefold())
            if not crops:
                continue
            # In memory only, never saved: hide the page background and watermark, and remove
            # text that is not a label (body text beside the figure, headings, the caption).
            for image in page.get_images(full=True):
                xref = image[0]
                for rect in page.get_image_rects(xref):
                    if _is_background(rect, page_area, background):
                        page.delete_image(xref)
                        break
            redacted = False
            for line in lines:
                if not any(line.box.intersects(crop) for crop, _, _ in crops):
                    continue
                if any(line.box == box for box in keep_text):
                    continue
                page.add_redact_annot(line.box, fill=False, cross_out=False)
                redacted = True
            if redacted:
                page.apply_redactions(
                    images=pymupdf.PDF_REDACT_IMAGE_NONE,
                    graphics=pymupdf.PDF_REDACT_LINE_ART_NONE,
                    text=pymupdf.PDF_REDACT_TEXT_REMOVE,
                )
            for crop, label, caption in crops:
                pixmap = _render(page, crop)
                if pixmap.is_unicolor:
                    continue
                figures.append(
                    {
                        "page": page.number + 1,
                        "label": label,
                        "caption": caption,
                        "sha256": _store_png(pixmap.tobytes("png")),
                        "width": pixmap.width,
                        "height": pixmap.height,
                    }
                )
    return figures
