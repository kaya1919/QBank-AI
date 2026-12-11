from pathlib import Path

from docx import Document
from docx.enum.section import WD_SECTION
from docx.enum.style import WD_STYLE_TYPE
from docx.enum.table import WD_ALIGN_VERTICAL, WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Inches, Pt, RGBColor


ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / "reports" / "QBank_AI_Today_Implementation_Report_2026-10-29.docx"
IMAGES = {
    "Dashboard": Path(r"C:\Users\DELL\AppData\Local\Temp\codex-clipboard-99ba6e25-76bc-4cbb-9fe3-9526a8e3ea92.png"),
    "Source management": Path(r"C:\Users\DELL\AppData\Local\Temp\codex-clipboard-3436dcc4-c66f-49b4-a9cf-6863d602ac78.png"),
    "Generator setup": Path(r"C:\Users\DELL\AppData\Local\Temp\codex-clipboard-91555698-82b0-4b9c-8707-44cbca249622.png"),
    "Generator distribution": Path(r"C:\Users\DELL\AppData\Local\Temp\codex-clipboard-b9a2e704-c5a7-449d-bc5b-9a2fb2bef573.png"),
}

NAVY = "0D1730"
MINT = "2FBF89"
MUTED = "667085"
LIGHT_BLUE = "EDF6FA"
BORDER = "D9E0E9"


def shade(cell, fill: str) -> None:
    properties = cell._tc.get_or_add_tcPr()
    shading = OxmlElement("w:shd")
    shading.set(qn("w:fill"), fill)
    properties.append(shading)


def set_cell_margins(cell, top=100, start=120, bottom=100, end=120) -> None:
    tc = cell._tc
    tc_pr = tc.get_or_add_tcPr()
    tc_mar = tc_pr.first_child_found_in("w:tcMar")
    if tc_mar is None:
        tc_mar = OxmlElement("w:tcMar")
        tc_pr.append(tc_mar)
    for margin, value in (("top", top), ("start", start), ("bottom", bottom), ("end", end)):
        node = tc_mar.find(qn(f"w:{margin}"))
        if node is None:
            node = OxmlElement(f"w:{margin}")
            tc_mar.append(node)
        node.set(qn("w:w"), str(value))
        node.set(qn("w:type"), "dxa")


def style_run(run, size=10.5, bold=False, color=NAVY) -> None:
    run.font.name = "Aptos"
    run._element.rPr.rFonts.set(qn("w:ascii"), "Aptos")
    run._element.rPr.rFonts.set(qn("w:hAnsi"), "Aptos")
    run.font.size = Pt(size)
    run.font.bold = bold
    run.font.color.rgb = RGBColor.from_string(color)


def add_body(doc, text: str, bold_lead: str | None = None) -> None:
    paragraph = doc.add_paragraph()
    paragraph.paragraph_format.space_after = Pt(7)
    paragraph.paragraph_format.line_spacing = 1.15
    if bold_lead:
        style_run(paragraph.add_run(bold_lead), bold=True)
    style_run(paragraph.add_run(text), color="29364D")


def add_bullets(doc, items: list[str]) -> None:
    for item in items:
        paragraph = doc.add_paragraph(style="List Bullet")
        paragraph.paragraph_format.space_after = Pt(3)
        style_run(paragraph.add_run(item), color="29364D")


def add_heading(doc, text: str, level: int = 1) -> None:
    paragraph = doc.add_paragraph(style=f"Heading {level}")
    paragraph.paragraph_format.space_before = Pt(13 if level == 1 else 8)
    paragraph.paragraph_format.space_after = Pt(5)
    run = paragraph.add_run(text)
    style_run(run, size=15 if level == 1 else 11.5, bold=True, color="000000")


def add_evidence_image(doc, caption: str, alt_text: str, image: Path) -> None:
    if not image.exists():
        return
    paragraph = doc.add_paragraph()
    paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
    paragraph.paragraph_format.space_before = Pt(4)
    paragraph.paragraph_format.space_after = Pt(3)
    picture_run = paragraph.add_run()
    picture_run.add_picture(str(image), width=Inches(6.6))
    picture_run._r.xpath(".//wp:docPr")[0].set("descr", alt_text)
    cap = doc.add_paragraph()
    cap.alignment = WD_ALIGN_PARAGRAPH.CENTER
    cap.paragraph_format.space_after = Pt(10)
    run = cap.add_run(caption)
    style_run(run, size=8.5, color=MUTED)
    run.font.italic = True


def build() -> None:
    document = Document()
    section = document.sections[0]
    section.top_margin = Inches(0.65)
    section.bottom_margin = Inches(0.65)
    section.left_margin = Inches(0.72)
    section.right_margin = Inches(0.72)

    normal = document.styles["Normal"]
    normal.font.name = "Aptos"
    normal._element.rPr.rFonts.set(qn("w:ascii"), "Aptos")
    normal._element.rPr.rFonts.set(qn("w:hAnsi"), "Aptos")
    normal.font.size = Pt(10.5)
    for style_name in ("Title", "Heading 1", "Heading 2"):
        style = document.styles[style_name]
        style.font.name = "Aptos Display"
        style._element.rPr.rFonts.set(qn("w:ascii"), "Aptos Display")
        style._element.rPr.rFonts.set(qn("w:hAnsi"), "Aptos Display")
        style.font.color.rgb = RGBColor(0, 0, 0)

    title = document.add_paragraph(style="Title")
    title.paragraph_format.space_after = Pt(4)
    title_run = title.add_run("QBank AI Today Implementation Report")
    style_run(title_run, size=25, bold=True, color="000000")
    subtitle = document.add_paragraph()
    subtitle.paragraph_format.space_after = Pt(18)
    style_run(subtitle.add_run("29 October 2026"), size=11, color=MUTED)

    add_body(
        document,
        "The QBank AI application is now a working Python-based CBSE question-bank workspace. "
        "Today's work completed the usable frontend, question management flows, curriculum browsing, "
        "and a structured Question Generator interface connected through the FastAPI backend.",
    )

    add_heading(document, "Completed today")
    table = document.add_table(rows=1, cols=2)
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    table.style = "Table Grid"
    table.columns[0].width = Inches(2.0)
    table.columns[1].width = Inches(4.65)
    headers = ("Area", "Completed implementation")
    for cell, text in zip(table.rows[0].cells, headers, strict=True):
        shade(cell, NAVY)
        cell.vertical_alignment = WD_ALIGN_VERTICAL.CENTER
        set_cell_margins(cell)
        p = cell.paragraphs[0]
        style_run(p.add_run(text), size=9.5, bold=True, color="FFFFFF")
    header_properties = table.rows[0]._tr.get_or_add_trPr()
    header_properties.append(OxmlElement("w:tblHeader"))

    rows = [
        ("Backend foundation", "FastAPI application, SQLAlchemy database models, Alembic migrations, SQLite local setup, and Swagger API documentation."),
        ("Curriculum", "Source, chapter, and topic APIs are connected to a Source Management page for browsing the CBSE curriculum hierarchy."),
        ("Question bank", "Question CRUD endpoints and Streamlit flows for creating, searching, filtering, viewing, editing, and deleting MCQ, VSA, SA, and LA questions."),
        ("Dashboard", "A visual dashboard with source, chapter, topic, and question metrics; a content pipeline; distribution summaries; curriculum readiness; and recent-source data."),
        ("Question generator", "A curriculum-linked generator screen with academic program, course, chapter, topic, MCQ selection, batch size, Bloom's distribution, and difficulty balance controls."),
        ("Integration and quality", "The Streamlit interface communicates with FastAPI using HTTP. Input validation, API tests, frontend client tests, and Ruff checks were completed."),
    ]
    for index, (area, detail) in enumerate(rows):
        cells = table.add_row().cells
        for cell in cells:
            set_cell_margins(cell)
            cell.vertical_alignment = WD_ALIGN_VERTICAL.CENTER
            if index % 2 == 0:
                shade(cell, LIGHT_BLUE)
        style_run(cells[0].paragraphs[0].add_run(area), size=9.5, bold=True)
        style_run(cells[1].paragraphs[0].add_run(detail), size=9.5, color="29364D")

    add_heading(document, "Technical implementation")
    add_bullets(
        document,
        [
            "Backend language and framework: Python with FastAPI.",
            "Data layer: SQLAlchemy ORM, Alembic migrations, and SQLite for local development.",
            "Frontend: Streamlit with a custom responsive light theme and dark navigation sidebar.",
            "Communication: Streamlit calls FastAPI HTTP endpoints; it does not access the database directly.",
            "Question Generator bridge: FastAPI validates curriculum selections and forwards generation requests to the separate CBSE generator service when configured.",
            "Distribution handling: Bloom's and difficulty percentages must each total 100 percent; the API converts them into exact generation batches.",
        ],
    )

    add_heading(document, "Verification")
    add_body(document, "Automated verification completed successfully: 17 tests passed and Ruff static checks passed.")
    add_body(
        document,
        "The Question Generator interface is ready, but actual AI generation remains disabled until the separate CBSE generator service is started and CBSE_GENERATOR_API_URL is configured. The dashboard, Source Management, and Question Bank remain available independently.",
    )

    document.add_page_break()
    add_heading(document, "Implementation evidence")
    add_evidence_image(
        document,
        "Figure 1. Dashboard showing live curriculum and question-bank metrics.",
        "QBank AI dashboard with source, chapter, topic, and question metrics.",
        IMAGES["Dashboard"],
    )

    document.add_page_break()
    add_heading(document, "Source management evidence")
    add_evidence_image(
        document,
        "Figure 2. Source Management showing source metadata, chapter selection, and mapped topics.",
        "Source Management page showing a Mathematics source, chapter, and Equivalent Fractions topic.",
        IMAGES["Source management"],
    )

    document.add_page_break()
    add_heading(document, "Question generator evidence")
    add_evidence_image(
        document,
        "Figure 3. Question Generator setup with program, source, chapter, topic, and question format controls.",
        "Question Generator setup showing academic program, source, chapter, topic, and MCQ selection.",
        IMAGES["Generator setup"],
    )
    add_evidence_image(
        document,
        "Figure 4. Bloom's cognitive distribution and difficulty balance controls with validated 100 percent totals.",
        "Question Generator distribution controls for Bloom's levels and difficulty balance.",
        IMAGES["Generator distribution"],
    )

    document.save(OUTPUT)


if __name__ == "__main__":
    build()
