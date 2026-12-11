"""Image-based questions: figures cut from a chapter's PDF, written about, checked and saved."""

import asyncio
import json
from io import BytesIO
from pathlib import Path

import pymupdf
import pytest
from fastapi.testclient import TestClient
from openpyxl import load_workbook

from backend.question_banks_cbse import figures
from backend.question_banks_cbse.engine import (
    EngineConfig,
    GenerationJob,
    generate_mixed_questions,
    generate_questions,
    split_images,
)
from backend.question_banks_cbse.formats import profile_for
from backend.question_banks_cbse.prompt_builder import IMAGE_SYSTEM_PROMPT, SYSTEM_PROMPT
from backend.question_banks_cbse.source_text import SourceDocument
from backend.question_banks_cbse.validators import validate_item
from frontend.excel_export import questions_workbook
from tests.conftest import FakeLLM, good_item, make_figure_pdf
from tests.test_api import P, create_curriculum, generation_body, upload

CONFIG = EngineConfig(context_char_limit=12000)
PHYSICS = profile_for("Physics")


def write_doc(tmp_path: Path, content: bytes, name: str = "figures.pdf") -> SourceDocument:
    path = tmp_path / name
    path.write_bytes(content)
    return SourceDocument(source_id=name, file_name=name, sha256=f"sha-{name}", path=path)


@pytest.fixture
def figure_document(tmp_path: Path, figure_pdf: bytes) -> SourceDocument:
    return write_doc(tmp_path, figure_pdf)


def job(document: SourceDocument, counts: dict, image_counts: dict, **overrides) -> GenerationJob:
    values = {
        "class_name": "10",
        "subject_name": "Physics",
        "chapter_name": "Electricity",
        "topic_name": "Overall",
        "difficulty": "medium",
        "counts": counts,
        "documents": [document],
        "image_counts": image_counts,
    }
    return GenerationJob(**(values | overrides))


# --- Finding figures ------------------------------------------------------------------------


def test_captioned_figures_are_cut_out_with_their_labels(figure_document: SourceDocument) -> None:
    found = figures.read_figures(figure_document)

    assert [(item.label, item.page, item.caption) for item in found] == [
        ("Figure 1.1", 1, "A cell connected to a bulb"),
        ("Figure 1.2", 2, "Light bent at a boundary"),
    ], "a sentence that only mentions Figure 1.1 is not a third figure"
    for item in found:
        png = figures.image_bytes(item.sha256)
        assert png and png.startswith(b"\x89PNG")
        # The whole circuit, drawn as separate wires, is one figure: 250 pt wide at 200 dpi.
        assert item.width > 600 and item.height > 250


def test_the_caption_is_not_shown_in_the_figure(figure_document: SourceDocument) -> None:
    found = figures.read_figures(figure_document)
    picture = pymupdf.open(stream=figures.image_bytes(found[0].sha256), filetype="png")
    # 100 pt of circuit plus labels and padding, not the caption 30 pt below it.
    assert picture[0].rect.height < 130 * 200 / 72


def test_figures_are_found_once_then_read_from_the_cache(
    figure_document: SourceDocument, monkeypatch: pytest.MonkeyPatch
) -> None:
    first = figures.read_figures(figure_document)
    monkeypatch.setattr(figures, "_extract", lambda path: pytest.fail("searched again"))
    assert figures.read_figures(figure_document) == first


def make_symbol_table_pdf() -> bytes:
    """A symbol table like NCERT's Table 11.1: numbered rows, a name, and a small drawing,
    running on to a second page whose rows keep counting. A numbered data table with no
    drawings follows it."""
    document = pymupdf.open()
    document.new_page()
    document.new_page()
    first, second = document[0], document[1]
    first.insert_text((50, 100), "Table 1.1 Symbols of some components", fontsize=9)

    def row(page: pymupdf.Page, y: float, number: int, name: str, circle: bool) -> None:
        page.insert_text((60, y), str(number), fontsize=9)
        page.insert_text((100, y), name, fontsize=9)
        page.draw_line((330, y - 3), (370, y - 3))
        if circle:
            page.draw_circle((380, y - 3), 10)
            page.draw_line((390, y - 3), (430, y - 3))
        else:
            page.draw_line((372, y - 12), (372, y + 6))

    row(first, 140, 1, "An electric cell", False)
    row(first, 180, 2, "Ammeter", True)
    row(second, 80, 3, "Voltmeter", True)
    second.insert_text((60, 300), "Table 1.2 Resistivity of some substances", fontsize=9)
    second.insert_text((60, 330), "1", fontsize=9)
    second.insert_text((100, 330), "Copper", fontsize=9)
    return document.tobytes()


def test_symbols_drawn_in_a_table_become_one_figure_per_row(tmp_path: Path) -> None:
    found = figures.read_figures(write_doc(tmp_path, make_symbol_table_pdf(), "table.pdf"))

    assert [(item.label, item.page, item.caption) for item in found] == [
        ("Table 1.1 (1)", 1, "An electric cell"),
        ("Table 1.1 (2)", 1, "Ammeter"),
        ("Table 1.1 (3)", 2, "Voltmeter"),
    ], "rows continue on the next page; a table without drawings gives nothing"
    for item in found:
        # The symbol only: its name, 230 pt to the left, is not in the picture.
        assert item.width < 150 * 200 / 72


def test_a_symbol_is_listed_to_the_model_by_what_it_stands_for() -> None:
    from backend.question_banks_cbse.prompt_builder import figures_block

    block = figures_block(
        [{"id": "F1", "label": "Table 1.1 (2)", "caption": "Ammeter"}], PHYSICS
    )
    assert "F1: a symbol, standing for: Ammeter" in block
    assert "Table 1.1" not in block


def test_a_pdf_without_captions_has_no_figures(tmp_path: Path, sample_pdf: bytes) -> None:
    assert figures.read_figures(write_doc(tmp_path, sample_pdf, "plain.pdf")) == []


def test_only_figure_names_are_served() -> None:
    assert figures.image_path("../secret") is None
    assert figures.image_path("a" * 64) is not None


# --- Checking image questions ---------------------------------------------------------------


@pytest.mark.parametrize(
    ("question", "figure", "reason"),
    [
        ("In the circuit shown, which bulb glows brightest?", "F1", None),
        ("In the circuit shown, which bulb glows brightest?", "F9", "does not name one"),
        ("Which bulb glows brightest when the key is closed?", "F1", "never refers"),
        ("In Figure 11.2, which bulb glows brightest?", "F1", "figure number"),
        ("Why is the symbol shown used instead of the one in F1?", "F2", "another figure"),
        ("Unlike Figure F5, what does the circuit shown add?", "F1", "another figure"),
        ("In the cross shown, what ratio appears in the F2 generation?", "F1", None),
    ],
)
def test_image_questions_must_use_a_figure_they_were_given(
    question: str, figure: str, reason: str | None
) -> None:
    raw = good_item("MCQ", 0) | {"question": question, "figure": figure}
    result = validate_item(raw, "MCQ", "medium", PHYSICS, figure_ids={"F1", "F2"})
    if reason is None:
        assert result.question is not None and result.question["_figure"] == "F1"
    else:
        assert reason in str(result.reason)


def test_assertion_reason_on_a_figure_gets_the_cbse_lead_in() -> None:
    raw = good_item("AR", 0) | {"figure": "F1"}
    result = validate_item(raw, "AR", "medium", PHYSICS, figure_ids={"F1"})
    assert result.question["question_text"].startswith("Observe the figure")


def test_a_numbered_activity_is_a_reference_to_the_book() -> None:
    raw = good_item("MCQ", 0) | {"question": "In Activity 1.3, which gas is evolved?"}
    assert "source document" in str(validate_item(raw, "MCQ", "medium", PHYSICS).reason)


def test_a_meter_reading_is_not_a_reading_passage() -> None:
    raw = good_item("MCQ", 0) | {"question": "How does the reading of the ammeter change?"}
    assert validate_item(raw, "MCQ", "medium", PHYSICS).question is not None


def test_text_questions_still_may_not_lean_on_a_figure() -> None:
    raw = good_item("MCQ", 0) | {"question": "In the circuit shown in Figure 2, which bulb?"}
    assert "figure" in str(validate_item(raw, "MCQ", "medium", PHYSICS).reason)


def test_image_prompt_allows_figures_that_the_text_prompt_forbids() -> None:
    assert "Never depend on a figure" in SYSTEM_PROMPT
    assert "Never depend on a figure" not in IMAGE_SYSTEM_PROMPT
    assert "FIGURE RULES" in IMAGE_SYSTEM_PROMPT


# --- The image pipeline ---------------------------------------------------------------------


def test_image_questions_carry_their_figure_and_text_ones_do_not(
    figure_document: SourceDocument,
) -> None:
    llm = FakeLLM()
    outcome = asyncio.run(
        generate_questions(job(figure_document, {"MCQ": 3, "SA_2": 1}, {"MCQ": 2}), llm, CONFIG)
    )

    with_images = [item for item in outcome.questions if item.get("images")]
    assert len(outcome.questions) == 4 and outcome.shortfall == {}
    assert [item["question_type"] for item in with_images] == ["MCQ", "MCQ"]
    labels = {item["images"][0]["figure_label"] for item in with_images}
    assert labels == {"Figure 1.1", "Figure 1.2"}, "two questions are spread over two figures"
    assert all("_figure" not in item for item in outcome.questions)

    image_calls = [call for call in llm.calls if call["images"]]
    assert image_calls, "the figures were sent to the model"
    assert any(call["system"] == IMAGE_SYSTEM_PROMPT for call in image_calls)
    assert any("needs_figure" in json.dumps(call["schema"]) for call in image_calls), (
        "the answer check sees the figures too"
    )
    assert not any(
        call["images"] for call in llm.calls if call["system"] == SYSTEM_PROMPT
    ), "text questions are written without figures"


def test_a_question_that_does_not_need_its_figure_is_rejected(
    figure_document: SourceDocument,
) -> None:
    llm = FakeLLM()
    llm.verify_figure_not_needed = ["In the circuit shown"]
    outcome = asyncio.run(
        generate_questions(
            job(figure_document, {"MCQ": 1}, {"MCQ": 1}), llm, EngineConfig(max_retries=0)
        )
    )
    assert outcome.questions == []
    assert outcome.image_shortfall == {"MCQ": 1}
    assert any("without its figure" in item["reason"] for item in outcome.rejected)


def test_a_topic_without_figures_says_so_and_keeps_its_text_questions(
    tmp_path: Path, sample_pdf: bytes
) -> None:
    document = write_doc(tmp_path, sample_pdf, "plain.pdf")
    outcome = asyncio.run(
        generate_questions(job(document, {"MCQ": 2}, {"MCQ": 1}), FakeLLM(), CONFIG)
    )
    assert len(outcome.questions) == 1
    assert outcome.shortfall == {"MCQ": 1} and outcome.image_shortfall == {"MCQ": 1}
    assert any("No captioned figures" in warning for warning in outcome.warnings)


def test_a_topic_uses_only_the_figures_on_its_own_pages(figure_document: SourceDocument) -> None:
    llm = FakeLLM()
    outcome = asyncio.run(
        generate_questions(
            job(figure_document, {"MCQ": 1}, {"MCQ": 1}, topic_name="Total Internal Reflection"),
            llm,
            CONFIG,
        )
    )
    assert outcome.questions[0]["images"][0]["figure_label"] == "Figure 1.2"


def test_a_difficulty_mix_shares_the_image_questions_across_levels() -> None:
    plan = {"easy": {"MCQ": 2, "SA_2": 1}, "medium": {"MCQ": 1}, "hard": {"SA_2": 1}}
    shared = split_images(plan, {"MCQ": 2, "SA_2": 1})
    assert sum(level.get("MCQ", 0) for level in shared.values()) == 2
    assert sum(level.get("SA_2", 0) for level in shared.values()) == 1
    assert all(
        count <= plan[level].get(code, 0)
        for level, counts in shared.items()
        for code, count in counts.items()
    )


def test_a_mixed_run_reports_its_missing_image_questions(figure_document: SourceDocument) -> None:
    llm = FakeLLM()
    llm.verify_figure_not_needed = ["In the circuit shown"]
    mixed = asyncio.run(
        generate_mixed_questions(
            job(figure_document, {"MCQ": 2}, {"MCQ": 2}),
            {"easy": {"MCQ": 1}, "hard": {"MCQ": 1}},
            llm,
            EngineConfig(max_retries=0),
        )
    )
    assert mixed.outcome.image_shortfall == {"MCQ": 2}


# --- API ------------------------------------------------------------------------------------


def test_figures_are_listed_generated_saved_served_and_deleted(
    client: TestClient, fake_llm: FakeLLM
) -> None:
    subject_id, chapter_id, topic_id = create_curriculum(client)
    upload(client, subject_id, chapter_id, make_figure_pdf())

    listed = client.get(f"{P}/sources/figures", params={"chapter_id": chapter_id}).json()
    assert listed["searching"] is False
    assert [item["label"] for item in listed["figures"]] == ["Figure 1.1", "Figure 1.2"]

    body = generation_body(chapter_id, topic_id, {"MCQ": 2}) | {"image_counts": {"MCQ": 1}}
    estimate = client.post(f"{P}/question-generator/estimate", json=body).json()
    assert estimate["figures_for_topic"] >= 1

    result = client.post(f"{P}/question-generator/generate", json=body).json()
    images = [item for item in result["questions"] if item.get("images")]
    assert len(images) == 1 and result["image_shortfall"] == {}

    saved = client.post(
        f"{P}/question-generator/save-to-question-bank",
        json={
            "generation_run_id": result["generation_run_id"],
            "chapter_id": chapter_id,
            "topic_id": topic_id,
            "questions": result["questions"],
        },
    ).json()
    bank = client.get(f"{P}/questions", params={"chapter_id": chapter_id}).json()["items"]
    stored = [item for item in bank if item["images"]]
    assert len(stored) == 1 and stored[0]["images"][0]["figure_label"].startswith("Figure 1.")

    sha = stored[0]["images"][0]["sha256"]
    served = client.get(f"{P}/images/{sha}")
    assert served.status_code == 200 and served.content.startswith(b"\x89PNG")
    assert client.get(f"{P}/images/{'0' * 64}").status_code == 404

    question_id = stored[0]["question_id"]
    assert question_id in saved["question_ids"]
    assert client.delete(f"{P}/questions/{question_id}").status_code == 204
    assert figures.image_path(sha).is_file(), "the PNG stays for other questions using it"


def test_image_counts_cannot_exceed_their_type(client: TestClient) -> None:
    subject_id, chapter_id, topic_id = create_curriculum(client)
    body = generation_body(chapter_id, topic_id, {"MCQ": 1}) | {"image_counts": {"MCQ": 2}}
    response = client.post(f"{P}/question-generator/estimate", json=body)
    assert response.status_code == 422
    assert "image-based" in response.text


def test_a_figure_missing_from_storage_is_not_saved(client: TestClient) -> None:
    subject_id, chapter_id, topic_id = create_curriculum(client)
    question = {
        "question_text": "In the circuit shown, which bulb glows?",
        "question_type": "MCQ",
        "difficulty": "MEDIUM",
        "marks": 1,
        "answer": "first",
        "options": ["first", "second", "third", "fourth"],
        "images": [{"sha256": "1" * 64, "width": 10, "height": 10}],
    }
    response = client.post(
        f"{P}/question-generator/save-to-question-bank",
        json={"chapter_id": chapter_id, "topic_id": topic_id, "questions": [question]},
    )
    assert response.status_code == 422


# --- Excel ----------------------------------------------------------------------------------


def test_excel_shows_each_figure_in_its_question_row(figure_document: SourceDocument) -> None:
    found = figures.read_figures(figure_document)
    question = {
        "question_text": "In the circuit shown, which bulb glows?",
        "question_type": "MCQ",
        "marks": 1,
        "difficulty": "MEDIUM",
        "answer": "first",
        "options": ["first", "second", "third", "fourth"],
        "images": [
            {
                "sha256": found[0].sha256,
                "width": found[0].width,
                "height": found[0].height,
                "figure_label": "Figure 1.1",
                "page_no": 1,
            }
        ],
    }
    data = questions_workbook(
        [question, question | {"images": None}], title="Test", image_loader=figures.image_bytes
    )
    sheet = load_workbook(BytesIO(data))["Questions"]
    headers = [cell.value for cell in sheet[1]]
    figure_column = headers.index("Figure") + 1
    assert sheet.cell(row=2, column=figure_column).value == "Figure 1.1 · p. 1"
    assert not sheet.cell(row=3, column=figure_column).value
    assert len(sheet._images) == 1
    assert sheet.row_dimensions[2].height > 60
