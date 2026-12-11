from datetime import date
from pathlib import Path

from docx import Document
from docx.enum.section import WD_SECTION
from docx.enum.table import WD_ALIGN_VERTICAL
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Inches, Pt, RGBColor


OUTPUT_PATH = Path(__file__).resolve().parents[1] / "reports" / "QBank_AI_Completion_Report.docx"

NAVY = "0B1F3A"
TEAL = "16A6A1"
SKY = "EAF5F5"
PALE_BLUE = "F4F8FC"
MID_GRAY = "536579"
LIGHT_GRAY = "D9E2EC"
WHITE = "FFFFFF"
BLACK = "000000"


def set_cell_shading(cell, fill: str) -> None:
    tc_pr = cell._tc.get_or_add_tcPr()
    shading = tc_pr.find(qn("w:shd"))
    if shading is None:
        shading = OxmlElement("w:shd")
        tc_pr.append(shading)
    shading.set(qn("w:fill"), fill)


def set_cell_border(cell, color: str = LIGHT_GRAY) -> None:
    tc_pr = cell._tc.get_or_add_tcPr()
    borders = tc_pr.first_child_found_in("w:tcBorders")
    if borders is None:
        borders = OxmlElement("w:tcBorders")
        tc_pr.append(borders)
    for edge_name in ("top", "left", "bottom", "right"):
        edge = borders.find(qn(f"w:{edge_name}"))
        if edge is None:
            edge = OxmlElement(f"w:{edge_name}")
            borders.append(edge)
        edge.set(qn("w:val"), "single")
        edge.set(qn("w:sz"), "6")
        edge.set(qn("w:color"), color)


def set_cell_margins(cell, top: int = 100, start: int = 140, bottom: int = 100, end: int = 140) -> None:
    tc = cell._tc
    tc_pr = tc.get_or_add_tcPr()
    tc_mar = tc_pr.first_child_found_in("w:tcMar")
    if tc_mar is None:
        tc_mar = OxmlElement("w:tcMar")
        tc_pr.append(tc_mar)
    for margin_name, value in (("top", top), ("start", start), ("bottom", bottom), ("end", end)):
        node = tc_mar.find(qn(f"w:{margin_name}"))
        if node is None:
            node = OxmlElement(f"w:{margin_name}")
            tc_mar.append(node)
        node.set(qn("w:w"), str(value))
        node.set(qn("w:type"), "dxa")


def set_repeat_table_header(row) -> None:
    tr_pr = row._tr.get_or_add_trPr()
    header = OxmlElement("w:tblHeader")
    header.set(qn("w:val"), "true")
    tr_pr.append(header)


def style_run(run, size: float = 10.5, color: str = NAVY, bold: bool = False) -> None:
    run.font.name = "Aptos"
    run._element.rPr.rFonts.set(qn("w:ascii"), "Aptos")
    run._element.rPr.rFonts.set(qn("w:hAnsi"), "Aptos")
    run.font.size = Pt(size)
    run.font.color.rgb = RGBColor.from_string(color)
    run.bold = bold


def add_body_paragraph(document: Document, text: str, bold_lead: str | None = None) -> None:
    paragraph = document.add_paragraph()
    paragraph.paragraph_format.space_after = Pt(7)
    paragraph.paragraph_format.line_spacing = 1.14
    if bold_lead and text.startswith(bold_lead):
        style_run(paragraph.add_run(bold_lead), bold=True)
        style_run(paragraph.add_run(text[len(bold_lead) :]))
    else:
        style_run(paragraph.add_run(text))


def add_heading(document: Document, text: str) -> None:
    heading = document.add_heading(text, level=1)
    heading.paragraph_format.space_before = Pt(14)
    heading.paragraph_format.space_after = Pt(6)
    for run in heading.runs:
        style_run(run, size=15, color=BLACK, bold=True)


def add_bullets(document: Document, items: list[str]) -> None:
    for item in items:
        paragraph = document.add_paragraph(style="List Bullet")
        paragraph.paragraph_format.space_after = Pt(3)
        paragraph.paragraph_format.left_indent = Inches(0.2)
        paragraph.paragraph_format.first_line_indent = Inches(-0.16)
        style_run(paragraph.add_run(item))


def add_status_table(document: Document, rows: list[tuple[str, str, str]]) -> None:
    table = document.add_table(rows=1, cols=3)
    table.autofit = False
    table.columns[0].width = Inches(2.1)
    table.columns[1].width = Inches(3.4)
    table.columns[2].width = Inches(1.15)
    headers = ["Workstream", "Completed capability", "Status"]
    for cell, heading in zip(table.rows[0].cells, headers, strict=True):
        set_cell_shading(cell, NAVY)
        set_cell_border(cell, NAVY)
        set_cell_margins(cell)
        cell.vertical_alignment = WD_ALIGN_VERTICAL.CENTER
        paragraph = cell.paragraphs[0]
        paragraph.alignment = WD_ALIGN_PARAGRAPH.LEFT
        style_run(paragraph.add_run(heading), size=9.5, color=WHITE, bold=True)
    set_repeat_table_header(table.rows[0])
    for index, values in enumerate(rows):
        cells = table.add_row().cells
        for position, (cell, value) in enumerate(zip(cells, values, strict=True)):
            set_cell_shading(cell, WHITE if index % 2 == 0 else PALE_BLUE)
            set_cell_border(cell)
            set_cell_margins(cell)
            cell.vertical_alignment = WD_ALIGN_VERTICAL.CENTER
            paragraph = cell.paragraphs[0]
            paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER if position == 2 else WD_ALIGN_PARAGRAPH.LEFT
            style_run(
                paragraph.add_run(value),
                size=9.5,
                color=TEAL if position == 2 else NAVY,
                bold=position == 2,
            )
    document.add_paragraph().paragraph_format.space_after = Pt(1)


def add_metrics(document: Document) -> None:
    table = document.add_table(rows=1, cols=4)
    table.autofit = False
    labels = [("23", "Automated tests passing"), ("39", "Generator Python files"), ("18", "Generator data files"), ("4", "Core workspace pages")]
    for cell, (number, label) in zip(table.rows[0].cells, labels, strict=True):
        set_cell_shading(cell, SKY)
        set_cell_border(cell, "C6E5E3")
        set_cell_margins(cell, top=150, bottom=150)
        cell.vertical_alignment = WD_ALIGN_VERTICAL.CENTER
        paragraph = cell.paragraphs[0]
        paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
        style_run(paragraph.add_run(number), size=21, color=TEAL, bold=True)
        description = cell.add_paragraph()
        description.alignment = WD_ALIGN_PARAGRAPH.CENTER
        style_run(description.add_run(label), size=8.5, color=MID_GRAY)


def add_flow_table(document: Document) -> None:
    steps = [
        ("1", "Upload source", "PDF is sent from Streamlit to FastAPI."),
        ("2", "Backend validation", "FastAPI verifies file type, signature, size, and name."),
        ("3", "Backend storage", "Validated PDF is stored in question_banks_cbse/pdfs."),
        ("4", "Generation ready", "The PDF can be selected for the legacy CBSE generator service."),
    ]
    table = document.add_table(rows=1, cols=3)
    table.autofit = False
    for cell, heading in zip(table.rows[0].cells, ["Step", "Flow", "Outcome"], strict=True):
        set_cell_shading(cell, NAVY)
        set_cell_border(cell, NAVY)
        set_cell_margins(cell)
        style_run(cell.paragraphs[0].add_run(heading), size=9.5, color=WHITE, bold=True)
    set_repeat_table_header(table.rows[0])
    for index, values in enumerate(steps):
        cells = table.add_row().cells
        for position, (cell, value) in enumerate(zip(cells, values, strict=True)):
            set_cell_shading(cell, WHITE if index % 2 == 0 else PALE_BLUE)
            set_cell_border(cell)
            set_cell_margins(cell)
            cell.vertical_alignment = WD_ALIGN_VERTICAL.CENTER
            cell.paragraphs[0].alignment = WD_ALIGN_PARAGRAPH.CENTER if position == 0 else WD_ALIGN_PARAGRAPH.LEFT
            style_run(cell.paragraphs[0].add_run(value), size=9.25, color=TEAL if position == 0 else NAVY, bold=position == 0)


def set_document_styles(document: Document) -> None:
    section = document.sections[0]
    section.top_margin = Inches(0.65)
    section.bottom_margin = Inches(0.62)
    section.left_margin = Inches(0.72)
    section.right_margin = Inches(0.72)

    normal = document.styles["Normal"]
    normal.font.name = "Aptos"
    normal._element.rPr.rFonts.set(qn("w:ascii"), "Aptos")
    normal._element.rPr.rFonts.set(qn("w:hAnsi"), "Aptos")
    normal.font.size = Pt(10.5)
    normal.font.color.rgb = RGBColor.from_string(NAVY)

    footer = section.footer
    footer_paragraph = footer.paragraphs[0]
    footer_paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
    style_run(footer_paragraph.add_run("QBank AI Completion Report | October 2026"), size=8.5, color=MID_GRAY)


def build_report() -> None:
    document = Document()
    set_document_styles(document)

    title = document.add_paragraph(style="Title")
    title.paragraph_format.space_after = Pt(2)
    title.alignment = WD_ALIGN_PARAGRAPH.LEFT
    style_run(title.add_run("QBank AI Completion Report"), size=27, color=BLACK, bold=True)

    subtitle = document.add_paragraph()
    subtitle.paragraph_format.space_after = Pt(14)
    style_run(subtitle.add_run("CBSE curriculum and question bank platform | Project update"), size=11, color=TEAL, bold=True)

    add_body_paragraph(
        document,
        "QBank AI now has a working local foundation for curriculum management, question-bank operations, "
        "and an integrated question-generator workspace. The system is built with Python and provides a "
        "FastAPI backend, SQLite persistence, Alembic migrations, and a Streamlit interface.",
    )

    add_metrics(document)

    add_heading(document, "Completed implementation")
    add_status_table(
        document,
        [
            ("Platform foundation", "Python FastAPI service, SQLAlchemy models, SQLite database, Alembic migrations, environment configuration, and API documentation.", "Complete"),
            ("Curriculum management", "Create and browse sources, chapters, and topics with source-to-chapter-to-topic relationships.", "Complete"),
            ("Question management", "Create, list, search, filter, view, edit, and delete MCQ, VSA, SA, and LA questions.", "Complete"),
            ("MCQ support", "Store answer options, validate correct answers, and retain marks, difficulty, explanations, and curriculum links.", "Complete"),
            ("Dashboard", "Visual cards and progress views for sources, chapters, topics, questions, difficulty, type, and curriculum coverage.", "Complete"),
            ("Source management", "Improved source browser with academic metadata, curriculum mapping, chapter overview, and topic listing.", "Complete"),
            ("Question generator workspace", "Curriculum selection, MCQ/VSA/SA/LA planning, Bloom distribution, difficulty distribution, and generator request preparation.", "Complete"),
            ("Generator backend module", "Supplied CBSE generator source added to the codebase with Python modules, grammar rules, tests, data files, and PDF storage.", "Complete"),
            ("PDF ingestion", "Streamlit-to-FastAPI upload path with PDF signature, file-size, filename, checksum, duplicate, and storage handling.", "Complete"),
            ("Quality checks", "Automated API, persistence, frontend HTTP, generator integration, and PDF-storage tests. Ruff linting passes.", "Complete"),
        ],
    )

    add_heading(document, "Technical delivery")
    add_bullets(
        document,
        [
            "Backend: FastAPI, SQLAlchemy, Pydantic, Alembic, Uvicorn, and SQLite for local development.",
            "Frontend: Streamlit with a redesigned sidebar and Dashboard, Source Management, Question Bank, and Question Generator pages.",
            "API architecture: Streamlit uses HTTP requests to FastAPI and does not access the database directly.",
            "Persistence: curriculum and question-bank data are stored using SQLAlchemy models and versioned Alembic migrations.",
            "Generator integration: QBank maps selected curriculum data into the attached CBSE generator payload and exposes a controlled FastAPI bridge.",
        ],
    )

    add_heading(document, "PDF upload flow")
    add_flow_table(document)

    add_heading(document, "Verification result")
    add_body_paragraph(document, "Automated verification was run after the backend module and upload endpoint were added.")
    add_bullets(
        document,
        [
            "23 automated tests passed.",
            "Ruff code-quality checks passed for the QBank application, frontend, tests, migrations, and the new storage module.",
            "The generator upload endpoint is covered by API tests, and the Streamlit API client upload is covered by integration-style client tests.",
        ],
    )

    add_heading(document, "Current completion boundary")
    add_body_paragraph(
        document,
        "The platform-facing question-generator workflow is complete up to backend integration. The supplied legacy generator source is now present in the repository, but running its AI generation route independently still requires the original shared modules, AI-provider credentials, and legacy MySQL configuration. These are the next backend integration items, not missing frontend work.",
    )

    add_heading(document, "Recommended next implementation")
    add_bullets(
        document,
        [
            "Configure the legacy generator service dependencies and AI-provider credentials in a protected environment file.",
            "Connect generated MCQ, VSA, SA, and LA output into the QBank question database after generation review.",
            "Add teacher review and publishing workflow after generation output is stable.",
            "Add authentication and role-based access only when multiple users need separate access.",
        ],
    )

    document.core_properties.title = "QBank AI Completion Report"
    document.core_properties.subject = "Project implementation update"
    document.core_properties.author = "QBank AI Project Team"
    document.core_properties.comments = f"Generated on {date.today().isoformat()}"
    OUTPUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    document.save(OUTPUT_PATH)


if __name__ == "__main__":
    build_report()
