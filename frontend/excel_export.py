"""Excel downloads of question lists: a generated set, or a search of the Question Bank."""

import re
from collections.abc import Callable
from datetime import datetime
from io import BytesIO
from typing import Any

from openpyxl import Workbook
from openpyxl.drawing.image import Image as ExcelImage
from openpyxl.drawing.spreadsheet_drawing import AnchorMarker, OneCellAnchor
from openpyxl.drawing.xdr import XDRPositiveSize2D
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.utils.units import pixels_to_EMU

FORMAT_NAMES = {
    "MCQ": "MCQ",
    "AR": "Assertion-Reason",
    "VSA": "Very short answer",
    "SA_2": "Short answer (2 marks)",
    "SA_3": "Short answer (3 marks)",
    "SA_4": "Short answer (4 marks)",
    "LA_5": "Long answer (5 marks)",
    "LA_6": "Long answer (6 marks)",
    "LA_8": "Long answer (8 marks)",
    "CASE": "Case / Source based",
}
LEVELS = ("EASY", "MEDIUM", "HARD")
XLSX_MIME = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"

# Column title, width, and the field it shows.
COLUMNS = [
    ("No.", 6),
    ("Subject", 18),
    ("Chapter", 26),
    ("Topic", 26),
    ("Type", 20),
    ("Marks", 7),
    ("Difficulty", 11),
    ("Bloom level", 13),
    ("Question", 60),
    ("Figure", 42),
    ("Options", 34),
    ("Answer", 50),
    ("Marking scheme", 44),
    ("Explanation", 44),
    ("Word limit", 10),
]

_HEADER_FILL = PatternFill("solid", fgColor="1E2A4A")
_LEVEL_FILLS = {
    "EASY": PatternFill("solid", fgColor="DDF3E4"),
    "MEDIUM": PatternFill("solid", fgColor="FCEFD6"),
    "HARD": PatternFill("solid", fgColor="F9DCDC"),
}
_THIN = Side(style="thin", color="D5DAE3")
_BORDER = Border(left=_THIN, right=_THIN, top=_THIN, bottom=_THIN)
_WRAP = Alignment(wrap_text=True, vertical="top")

# Simple LaTeX the model writes inside $...$, turned into text a spreadsheet can show.
_LATEX_REPLACEMENTS = [
    (re.compile(r"\\[dt]?frac\{([^{}]*)\}\{([^{}]*)\}"), r"(\1)/(\2)"),
    (re.compile(r"\\sqrt\{([^{}]*)\}"), r"√(\1)"),
    (re.compile(r"\^\{([^{}]*)\}"), r"^\1"),
    (re.compile(r"_\{([^{}]*)\}"), r"_\1"),
    (re.compile(r"\\(left|right)\s*"), ""),
    (re.compile(r"\\times"), "×"),
    (re.compile(r"\\cdot"), "·"),
    (re.compile(r"\\div"), "÷"),
    (re.compile(r"\\pm"), "±"),
    (re.compile(r"\\(leq|le)\b"), "≤"),
    (re.compile(r"\\(geq|ge)\b"), "≥"),
    (re.compile(r"\\neq"), "≠"),
    (re.compile(r"\\pi"), "π"),
    (re.compile(r"\\theta"), "θ"),
    (re.compile(r"\\angle"), "∠"),
    (re.compile(r"\\degree|\^\\circ|\^\{\\circ\}"), "°"),
    (re.compile(r"\\text\{([^{}]*)\}"), r"\1"),
    (re.compile(r"\\[,;! ]"), " "),
]
_MATH = re.compile(r"\$([^$]+)\$")
# Characters Excel refuses inside a cell.
_ILLEGAL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")


def _plain_math(match: re.Match[str]) -> str:
    text = match.group(1)
    # Repeat so nested forms such as \sqrt{x^{2} + 16} unwrap from the inside out.
    for _round in range(4):
        before = text
        for pattern, replacement in _LATEX_REPLACEMENTS:
            text = pattern.sub(replacement, text)
        if text == before:
            break
    return text.replace("{", "").replace("}", "").strip()


def plain_text(value: Any) -> str:
    """Cell text: maths written as LaTeX becomes readable text, and Markdown bold goes."""
    if value is None:
        return ""
    text = _MATH.sub(_plain_math, str(value))
    text = text.replace("**", "")
    return _ILLEGAL.sub("", text).strip()


def _marks(value: Any) -> str:
    return f"{float(value):g}" if isinstance(value, int | float) else ""


def _option_lines(options: list[str]) -> str:
    return "\n".join(
        f"{chr(65 + index)}. {plain_text(option)}" for index, option in enumerate(options)
    )


def _keyed_answer(options: list[str] | None, answer: Any) -> str:
    """An MCQ answer is stored as the option's text; show it with its letter."""
    if options and answer in options:
        return f"{chr(65 + options.index(answer))}. {plain_text(answer)}"
    return plain_text(answer)


def question_row(number: int, question: dict[str, Any], defaults: dict[str, str]) -> list[Any]:
    code = str(question.get("question_type") or "")
    options = question.get("options") or None
    text = plain_text(question.get("question_text"))
    answer = _keyed_answer(options, question.get("answer"))
    option_text = _option_lines(options) if options else ""

    parts = question.get("sub_parts") or []
    if parts:
        part_lines, answer_lines = [text], []
        for part in parts:
            label = str(part.get("label") or "").strip()
            marks = _marks(part.get("marks"))
            suffix = f" [{marks} mark{'' if marks == '1' else 's'}]" if marks else ""
            part_options = part.get("options") or None
            part_lines.append(f"{label} {plain_text(part.get('text'))}{suffix}".strip())
            if part_options:
                part_lines.append(_option_lines(part_options))
            answer_lines.append(
                f"{label} {_keyed_answer(part_options, part.get('answer'))}".strip()
            )
        text = "\n".join(part_lines)
        answer = "\n".join(answer_lines)

    scheme = "\n".join(
        f"[{_marks(point.get('marks'))}] {plain_text(point.get('point'))}"
        if _marks(point.get("marks"))
        else f"• {plain_text(point.get('point'))}"
        for point in question.get("marking_scheme") or []
    )
    bloom = str(question.get("cognitive_level") or "").title().replace("Analyzing", "Analysing")
    # Where the figure came from; the picture itself is placed over this cell.
    figure = "\n".join(
        " · ".join(
            part
            for part in (
                image.get("figure_label") or "Figure",
                f"p. {image['page_no']}" if image.get("page_no") else "",
            )
            if part
        )
        for image in question.get("images") or []
    )
    return [
        number,
        question.get("subject_label") or defaults.get("subject_label", ""),
        question.get("chapter_name") or defaults.get("chapter_name", ""),
        question.get("topic_name") or defaults.get("topic_name", ""),
        FORMAT_NAMES.get(code, code),
        question.get("marks"),
        str(question.get("difficulty") or "").title(),
        bloom,
        text,
        figure,
        option_text,
        answer,
        scheme,
        plain_text(question.get("explanation")),
        question.get("word_limit") or "",
    ]


def _header(sheet: Any, row: int, titles: list[str]) -> None:
    for column, title in enumerate(titles, start=1):
        cell = sheet.cell(row=row, column=column, value=title)
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = _HEADER_FILL
        cell.alignment = Alignment(vertical="center", wrap_text=True)
        cell.border = _BORDER


def _summary_sheet(
    workbook: Workbook, questions: list[dict[str, Any]], title: str, details: list[str]
) -> None:
    sheet = workbook.create_sheet("Summary")
    sheet.column_dimensions["A"].width = 28
    for column in "BCDEF":
        sheet.column_dimensions[column].width = 12
    sheet["A1"] = title
    sheet["A1"].font = Font(bold=True, size=14)
    row = 2
    for line in [
        *(line for line in details if line),
        f"Exported {datetime.now():%d %b %Y, %I:%M %p}",
    ]:
        sheet.cell(row=row, column=1, value=line).font = Font(color="5B6475")
        row += 1

    row += 1
    total_marks = sum(float(item.get("marks") or 0) for item in questions)
    sheet.cell(row=row, column=1, value="Questions").font = Font(bold=True)
    sheet.cell(row=row, column=2, value=len(questions))
    sheet.cell(row=row + 1, column=1, value="Total marks").font = Font(bold=True)
    sheet.cell(row=row + 1, column=2, value=float(f"{total_marks:g}"))
    row += 3

    # Questions by type and difficulty, with marks.
    _header(sheet, row, ["Question type", "Easy", "Medium", "Hard", "Total", "Marks"])
    table: dict[str, dict[str, float]] = {}
    for item in questions:
        code = str(item.get("question_type") or "")
        level = str(item.get("difficulty") or "").upper()
        entry = table.setdefault(code, {"EASY": 0, "MEDIUM": 0, "HARD": 0, "marks": 0})
        if level in LEVELS:
            entry[level] += 1
        entry["marks"] += float(item.get("marks") or 0)
    order = list(FORMAT_NAMES)
    for code in sorted(table, key=lambda key: order.index(key) if key in order else len(order)):
        row += 1
        entry = table[code]
        values = [
            FORMAT_NAMES.get(code, code),
            *(int(entry[level]) for level in LEVELS),
            int(sum(entry[level] for level in LEVELS)),
            float(f"{entry['marks']:g}"),
        ]
        for column, value in enumerate(values, start=1):
            sheet.cell(row=row, column=column, value=value).border = _BORDER
    row += 1
    level_totals = [
        sum(1 for item in questions if str(item.get("difficulty") or "").upper() == level)
        for level in LEVELS
    ]
    totals = ["Total", *level_totals, len(questions), float(f"{total_marks:g}")]
    for column, value in enumerate(totals, start=1):
        cell = sheet.cell(row=row, column=column, value=value)
        cell.font = Font(bold=True)
        cell.border = _BORDER
    row += 1
    if questions:
        shares = ["Share", *(f"{count / len(questions):.0%}" for count in level_totals)]
        for column, value in enumerate(shares, start=1):
            sheet.cell(row=row, column=column, value=value).font = Font(italic=True, color="5B6475")


FIGURE_MAX_WIDTH_PX = 290
FIGURE_MAX_HEIGHT_PX = 260
POINTS_PER_PIXEL = 0.75


def _place_figures(
    sheet: Any,
    row: int,
    column: int,
    question: dict[str, Any],
    image_loader: Callable[[str], bytes | None],
) -> None:
    """Put a question's figures in its Figure cell, scaled to fit, and make the row tall enough."""
    top = 18  # pixels left for the cell's own text, which names the figure
    for image in question.get("images") or []:
        data = image_loader(image["sha256"])
        if not data:
            continue
        picture = ExcelImage(BytesIO(data))
        scale = min(
            1.0,
            FIGURE_MAX_WIDTH_PX / max(picture.width, 1),
            FIGURE_MAX_HEIGHT_PX / max(picture.height, 1),
        )
        picture.width, picture.height = int(picture.width * scale), int(picture.height * scale)
        anchor = OneCellAnchor(
            _from=AnchorMarker(
                col=column - 1, colOff=pixels_to_EMU(4), row=row - 1, rowOff=pixels_to_EMU(top)
            ),
            ext=XDRPositiveSize2D(pixels_to_EMU(picture.width), pixels_to_EMU(picture.height)),
        )
        picture.anchor = anchor
        sheet.add_image(picture)
        top += picture.height + 6
    if top > 18:
        current = sheet.row_dimensions[row].height or 0
        sheet.row_dimensions[row].height = max(current, (top + 4) * POINTS_PER_PIXEL)


def questions_workbook(
    questions: list[dict[str, Any]],
    *,
    title: str,
    details: list[str] | None = None,
    defaults: dict[str, str] | None = None,
    image_loader: Callable[[str], bytes | None] | None = None,
) -> bytes:
    """An .xlsx file with every question on one sheet and a difficulty summary on another.

    `defaults` fills subject, chapter and topic for generated questions, which do not carry
    them; questions from the bank have their own. `image_loader` fetches the PNG of an
    image-based question's figure, which is then shown in its Figure cell.
    """
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Questions"
    names = [name for name, _width in COLUMNS]
    _header(sheet, 1, names)
    for column, (_name, width) in enumerate(COLUMNS, start=1):
        sheet.column_dimensions[get_column_letter(column)].width = width
    difficulty_column = names.index("Difficulty") + 1
    figure_column = names.index("Figure") + 1
    for number, question in enumerate(questions, start=1):
        row = question_row(number, question, defaults or {})
        for column, value in enumerate(row, start=1):
            cell = sheet.cell(row=number + 1, column=column, value=value)
            cell.alignment = _WRAP
            cell.border = _BORDER
        level = str(question.get("difficulty") or "").upper()
        if level in _LEVEL_FILLS:
            sheet.cell(row=number + 1, column=difficulty_column).fill = _LEVEL_FILLS[level]
        if image_loader and question.get("images"):
            _place_figures(sheet, number + 1, figure_column, question, image_loader)
    sheet.freeze_panes = "B2"
    if questions:
        sheet.auto_filter.ref = f"A1:{get_column_letter(len(COLUMNS))}{len(questions) + 1}"
    _summary_sheet(workbook, questions, title, details or [])

    buffer = BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


def file_name(*parts: Any) -> str:
    """A safe file name such as "class-10-maths-coordinate-geometry-questions.xlsx"."""
    words = "-".join(str(part) for part in parts if part)
    slug = re.sub(r"[^a-z0-9]+", "-", words.lower()).strip("-")[:90] or "questions"
    return f"{slug}.xlsx"
