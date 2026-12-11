"""Drive the real Streamlit pages against a real API server on a temporary database."""

import socket
import threading
import time
from collections.abc import Generator
from pathlib import Path

import httpx
import pytest
import uvicorn
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from streamlit.testing.v1 import AppTest

from backend.app.db.base import Base
from backend.app.db.session import get_db
from backend.app.main import app as api_app
from frontend.views.generator import _merge_retry_result, _shortfall_text

APP_PATH = str(Path(__file__).parents[1] / "frontend" / "streamlit_app.py")
TIMEOUT = 20


def test_shortfall_text_names_the_exact_missing_formats() -> None:
    assert _shortfall_text({"MCQ": 1, "SA_2": 1}) == "1 MCQ, 1 SA (2 marks)"


def test_retry_result_merges_questions_usage_and_generation_run_ids() -> None:
    original = {
        "generation_run_id": 10,
        "questions": [{"question_text": "original"}],
        "generated_count": 31,
        "shortfall": {"MCQ": 1, "SA_2": 1},
        "rejected": [],
        "warnings": ["first"],
        "usage": {"input_tokens": 100, "output_tokens": 50, "api_calls": 2, "cost_usd": 0.1},
        "answers_checked": True,
        "difficulty_checked": True,
    }
    retry = {
        "generation_run_id": 11,
        "questions": [
            {"question_text": "missing MCQ"},
            {"question_text": "missing two-mark question"},
        ],
        "shortfall": {},
        "rejected": [{"type": "MCQ", "reason": "first retry was weak"}],
        "warnings": ["second"],
        "usage": {"input_tokens": 40, "output_tokens": 20, "api_calls": 1, "cost_usd": 0.04},
        "answers_checked": True,
        "difficulty_checked": True,
    }

    _merge_retry_result(original, retry)

    assert original["generated_count"] == 3
    assert original["shortfall"] == {}
    assert [question["_generation_run_id"] for question in original["questions"]] == [10, 11, 11]
    assert original["usage"]["input_tokens"] == 140
    assert original["usage"]["api_calls"] == 3
    assert original["usage"]["cost_usd"] == pytest.approx(0.14)
    assert original["warnings"] == ["first", "second"]


def _free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


@pytest.fixture
def api_url(monkeypatch: pytest.MonkeyPatch) -> Generator[str, None, None]:
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(bind=engine)
    session_factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)

    def override() -> Generator:
        db = session_factory()
        try:
            yield db
        finally:
            db.close()

    previous = api_app.dependency_overrides.get(get_db)
    api_app.dependency_overrides[get_db] = override
    port = _free_port()
    server = uvicorn.Server(uvicorn.Config(api_app, host="127.0.0.1", port=port, log_level="error"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    url = f"http://127.0.0.1:{port}"
    for _ in range(100):
        if server.started:
            break
        time.sleep(0.05)
    monkeypatch.setenv("QBANK_API_URL", url)
    yield url
    server.should_exit = True
    thread.join(timeout=5)
    if previous is not None:
        api_app.dependency_overrides[get_db] = previous


def seed(url: str) -> dict[str, int]:
    p = f"{url}/api/v1"
    subject = httpx.post(
        f"{p}/subjects", json={"subject_name": "Physics", "class_name": "12"}
    ).json()
    chapter = httpx.post(
        f"{p}/chapters", json={"subject_id": subject["subject_id"], "chapter_name": "Ray Optics"}
    ).json()
    topic = httpx.post(
        f"{p}/topics", json={"chapter_id": chapter["chapter_id"], "topic_name": "TIR"}
    ).json()
    other = httpx.post(
        f"{p}/chapters", json={"subject_id": subject["subject_id"], "chapter_name": "Wave Optics"}
    ).json()
    for number in range(3):
        httpx.post(
            f"{p}/questions",
            json={
                "question_text": f"Topic question number {number}?",
                "question_type": "LA_5",
                "difficulty": "HARD",
                "answer": "An answer.",
                "chapter_id": chapter["chapter_id"],
                "topic_id": topic["topic_id"],
            },
        )
    httpx.post(
        f"{p}/questions",
        json={
            "question_text": "A question in another chapter?",
            "question_type": "VSA",
            "difficulty": "EASY",
            "answer": "An answer.",
            "chapter_id": other["chapter_id"],
        },
    )
    return {
        "subject": subject["subject_id"],
        "chapter": chapter["chapter_id"],
        "topic": topic["topic_id"],
    }


def open_page(page: str) -> AppTest:
    test = AppTest.from_file(APP_PATH, default_timeout=TIMEOUT)
    test.session_state["page"] = page
    return test.run()


def total_shown(test: AppTest) -> str:
    return next(item.value for item in test.markdown if 'class="total-line"' in item.value)


def button(test: AppTest, label: str):
    return next(item for item in test.button if item.label == label)


def test_backend_down_shows_a_clear_message(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("QBANK_API_URL", "http://127.0.0.1:1")

    test = AppTest.from_file(APP_PATH, default_timeout=10).run()

    assert not test.exception
    assert "FastAPI is unavailable" in test.error[0].value
    assert [item.label for item in test.sidebar.button] == [
        "Dashboard",
        "Source Management",
        "Question Bank",
        "Question Generator",
    ]


@pytest.mark.parametrize(
    "page", ["dashboard", "source-management", "question-bank", "question-generator"]
)
def test_every_page_renders_when_empty_and_when_filled(api_url: str, page: str) -> None:
    empty = open_page(page)
    assert not empty.exception
    assert not empty.error

    seed(api_url)
    filled = open_page(page)
    assert not filled.exception
    assert not filled.error


def test_sidebar_navigation_moves_between_pages(api_url: str) -> None:
    test = AppTest.from_file(APP_PATH, default_timeout=TIMEOUT).run()
    assert test.session_state["page"] == "dashboard"

    button(test, "Question Bank").click().run()

    assert not test.exception
    assert test.session_state["page"] == "question-bank"
    assert test.query_params["page"] == "question-bank"


def test_bank_search_has_the_requested_dropdowns_and_buttons(api_url: str) -> None:
    seed(api_url)
    test = open_page("question-bank")

    labels = [item.label for item in test.selectbox]
    assert labels[:3] == ["1. Subject:", "2. Chapter:", "3. Topic:"]
    assert test.selectbox[1].disabled, "Chapter waits for a subject"
    assert test.selectbox[2].disabled, "Topic waits for a chapter"
    assert {"Search Questions", "Clear"} <= {item.label for item in test.button}


def test_total_changes_only_when_search_is_pressed_and_clear_resets_it(api_url: str) -> None:
    ids = seed(api_url)
    test = open_page("question-bank")
    assert "<strong>4</strong>" in total_shown(test), "no filter counts the whole bank"

    test.selectbox[0].set_value(ids["subject"]).run()
    assert not test.selectbox[1].disabled, "choosing a subject unlocks chapters"
    test.selectbox[1].set_value(ids["chapter"]).run()
    assert "<strong>4</strong>" in total_shown(test), "choosing is not searching"

    button(test, "Search Questions").click().run()
    assert "<strong>3</strong>" in total_shown(test)

    test.selectbox[2].set_value(ids["topic"]).run()
    button(test, "Search Questions").click().run()
    assert "<strong>3</strong>" in total_shown(test)

    button(test, "Clear").click().run()
    assert not test.exception
    assert "<strong>4</strong>" in total_shown(test), "Clear returns to the whole bank"
    assert test.selectbox[0].value is None
    assert test.selectbox[1].value is None
    assert test.selectbox[1].disabled


def test_changing_subject_clears_the_chosen_chapter(api_url: str) -> None:
    ids = seed(api_url)
    p = f"{api_url}/api/v1"
    other = httpx.post(f"{p}/subjects", json={"subject_name": "History", "class_name": "12"}).json()
    test = open_page("question-bank")
    test.selectbox[0].set_value(ids["subject"]).run()
    test.selectbox[1].set_value(ids["chapter"]).run()

    test.selectbox[0].set_value(other["subject_id"]).run()

    assert not test.exception
    assert test.selectbox[1].value is None


def _open_create(test: AppTest) -> AppTest:
    test.session_state["section_source_management"] = "Create"
    return test.run()


def test_curriculum_shows_the_lists_like_the_reference(api_url: str) -> None:
    seed(api_url)
    test = _open_create(open_page("source-management"))

    tiles = test.radio[0].options
    assert len(tiles) == 3, "one tile each, with its count"
    for name, tile in zip(["Subjects", "Chapters", "Topics"], tiles, strict=True):
        assert name in tile

    test.radio[0].set_value("Chapters").run()
    text = " ".join(item.value for item in test.markdown)
    assert "Chapters List" in text
    assert "Class 12 · Physics" in text, "chapters are grouped under their subject"
    assert "SNo" not in text, "no wide table any more"
    assert "Ray Optics" in text and "Wave Optics" in text
    assert "Add new" in {item.label for item in test.button}
    assert "Show" not in {item.label for item in test.button}, "filters apply at once"


def test_add_subject_through_the_form(api_url: str) -> None:
    test = _open_create(open_page("source-management"))
    assert "subject" in test.info[0].value.lower(), "an empty list says what to do"

    button(test, "Add new").click().run()
    test.selectbox[0].set_value("12")
    test.text_input[0].set_value("Chemistry")
    button(test, "Add").click().run()

    assert not test.exception
    subjects = httpx.get(f"{api_url}/api/v1/subjects").json()
    assert [item["subject_label"] for item in subjects] == ["Class 12 · Chemistry"]
    assert any("Chemistry added" in item.value for item in test.markdown)

    button(test, "← Back").click().run()
    assert any("Subjects List" in item.value for item in test.markdown)


def test_add_form_explains_missing_fields(api_url: str) -> None:
    test = _open_create(open_page("source-management"))
    button(test, "Add new").click().run()

    button(test, "Add").click().run()

    assert "Choose a class" in test.error[0].value
    assert httpx.get(f"{api_url}/api/v1/subjects").json() == []


def test_duplicate_shows_the_apis_explanation(api_url: str) -> None:
    seed(api_url)
    test = _open_create(open_page("source-management"))
    button(test, "Add new").click().run()
    test.selectbox[0].set_value("12")
    test.text_input[0].set_value("physics")

    button(test, "Add").click().run()

    assert "already exists" in test.error[0].value


def test_generator_explains_each_missing_prerequisite(api_url: str) -> None:
    test = open_page("question-generator")
    assert any("Add a subject" in item.value for item in test.markdown)
    assert "Go to Curriculum" in {item.label for item in test.button}

    button(test, "Go to Curriculum").click().run()
    assert test.session_state["page"] == "source-management"
    assert test.session_state["section_source_management"] == "Create"


def test_generator_shows_only_subject_and_chapter_for_the_source_step(api_url: str) -> None:
    ids = seed(api_url)
    test = open_page("question-generator")

    labels = [item.label for item in test.selectbox]
    assert labels == ["Subject", "Chapter"], "the upload step asks for nothing else"

    test.selectbox[0].set_value(ids["subject"]).run()
    test.selectbox[1].set_value(ids["chapter"]).run()

    assert not test.exception
    assert any("No source has been submitted" in item.value for item in test.caption)


def test_generator_defaults_to_overall_after_a_pdf_is_submitted(
    api_url: str, sample_pdf: bytes
) -> None:
    ids = seed(api_url)
    response = httpx.post(
        f"{api_url}/api/v1/sources/upload",
        data={"subject_id": ids["subject"], "chapter_id": ids["chapter"]},
        files={"file": ("chapter.pdf", sample_pdf, "application/pdf")},
    )
    assert response.status_code == 201
    topics = httpx.get(f"{api_url}/api/v1/topics", params={"chapter_id": ids["chapter"]}).json()
    overall_id = next(topic["topic_id"] for topic in topics if topic["code"] == "__OVERALL__")

    test = open_page("question-generator")
    test.selectbox[0].set_value(ids["subject"]).run()
    test.selectbox[1].set_value(ids["chapter"]).run()

    assert not test.exception
    assert test.selectbox[2].label == "Topic"
    assert test.selectbox[2].value == overall_id
    overall_button = button(test, "Overall · whole PDF")
    assert overall_button.disabled
    assert any("whole chapter PDF" in item.value for item in test.caption)


def test_ncert_sqp_button_fills_the_complete_question_mix(api_url: str, sample_pdf: bytes) -> None:
    ids = seed(api_url)
    response = httpx.post(
        f"{api_url}/api/v1/sources/upload",
        data={"subject_id": ids["subject"], "chapter_id": ids["chapter"]},
        files={"file": ("chapter.pdf", sample_pdf, "application/pdf")},
    )
    assert response.status_code == 201
    test = open_page("question-generator")
    test.selectbox[0].set_value(ids["subject"]).run()
    test.selectbox[1].set_value(ids["chapter"]).run()

    button(test, "NCERT SQP · 33").click().run()

    assert not test.exception
    assert test.session_state["gen_total"] == 33
    assert {
        code: test.session_state[f"gen_count_{code}"]
        for code in ("MCQ", "AR", "SA_2", "SA_3", "CASE", "LA_5")
    } == {"MCQ": 12, "AR": 4, "SA_2": 5, "SA_3": 7, "CASE": 2, "LA_5": 3}
    assert test.session_state["gen_use_VSA"] is False
    allocation = next(item.value for item in test.markdown if 'class="alloc ' in item.value)
    assert "33 of 33" in allocation


def test_ticked_types_share_the_total(api_url: str, sample_pdf: bytes) -> None:
    ids = seed(api_url)
    response = httpx.post(
        f"{api_url}/api/v1/sources/upload",
        data={"subject_id": ids["subject"], "chapter_id": ids["chapter"]},
        files={"file": ("chapter.pdf", sample_pdf, "application/pdf")},
    )
    assert response.status_code == 201
    test = open_page("question-generator")
    test.selectbox[0].set_value(ids["subject"]).run()
    test.selectbox[1].set_value(ids["chapter"]).run()

    def counts() -> dict[str, int]:
        return {
            code: test.session_state[f"gen_count_{code}"]
            for code in ("MCQ", "SA_2", "SA_3")
            if test.session_state[f"gen_use_{code}"]
        }

    test.checkbox(key="gen_use_MCQ").check().run()
    assert counts() == {"MCQ": 10}
    test.checkbox(key="gen_use_SA_2").check().run()
    assert counts() == {"MCQ": 5, "SA_2": 5}
    test.checkbox(key="gen_use_SA_3").check().run()
    assert counts() == {"MCQ": 4, "SA_2": 3, "SA_3": 3}
    test.number_input(key="gen_total").set_value(12).run()
    assert counts() == {"MCQ": 4, "SA_2": 4, "SA_3": 4}
    test.checkbox(key="gen_use_SA_2").uncheck().run()
    assert counts() == {"MCQ": 6, "SA_3": 6}

    assert not test.exception
    allocation = next(item.value for item in test.markdown if 'class="alloc ' in item.value)
    assert "12 of 12" in allocation


def _generator_for(api_url: str, pdf: bytes) -> AppTest:
    ids = seed(api_url)
    response = httpx.post(
        f"{api_url}/api/v1/sources/upload",
        data={"subject_id": ids["subject"], "chapter_id": ids["chapter"]},
        files={"file": ("chapter.pdf", pdf, "application/pdf")},
    )
    assert response.status_code == 201
    test = open_page("question-generator")
    test.selectbox[0].set_value(ids["subject"]).run()
    test.selectbox[1].set_value(ids["chapter"]).run()
    return test


def test_image_questions_are_offered_only_when_the_pdf_has_figures(
    api_url: str, sample_pdf: bytes
) -> None:
    test = _generator_for(api_url, sample_pdf)
    assert not any(box.key == "gen_use_figures" for box in test.checkbox)
    assert any("No captioned figures" in item.value for item in test.caption)
    test.checkbox(key="gen_use_MCQ").check().run()
    assert not any(box.key == "gen_img_use_MCQ" for box in test.checkbox)
    assert not test.exception


def test_each_question_type_can_be_image_based(api_url: str, figure_pdf: bytes) -> None:
    test = _generator_for(api_url, figure_pdf)
    figures_box = test.checkbox(key="gen_use_figures")
    assert "2 figures" in figures_box.label
    figures_box.check().run()
    test.checkbox(key="gen_use_MCQ").check().run()
    test.checkbox(key="gen_use_SA_2").check().run()
    assert any("With image" in item.value for item in test.caption)

    test.checkbox(key="gen_img_use_MCQ").check().run()
    assert test.number_input(key="gen_img_count_MCQ").value == 5, "all of that type by default"
    test.number_input(key="gen_img_count_MCQ").set_value(2).run()
    # Fewer MCQs than images asked for: the image count follows the type's count down.
    test.number_input(key="gen_count_MCQ").set_value(1).run()
    assert test.number_input(key="gen_img_count_MCQ").value == 1
    assert not any(box.key == "gen_img_use_SA_2" and box.value for box in test.checkbox)

    allocation = next(item.value for item in test.markdown if 'class="alloc ' in item.value)
    assert "1 with image" in allocation
    assert not test.exception


def test_question_bank_can_be_preset_from_another_page(api_url: str) -> None:
    ids = seed(api_url)
    test = AppTest.from_file(APP_PATH, default_timeout=TIMEOUT)
    test.session_state["page"] = "question-bank"
    test.session_state["qb_applied"] = {"topic_id": ids["topic"]}
    test.session_state["qb_subject"] = ids["subject"]
    test.session_state["qb_chapter"] = ids["chapter"]
    test.session_state["qb_topic"] = ids["topic"]

    test.run()

    assert not test.exception
    assert "<strong>3</strong>" in total_shown(test)
    assert test.selectbox[2].value == ids["topic"]


def test_a_question_opened_from_browse_stays_closed_on_a_later_visit(api_url: str) -> None:
    test = open_page("question-bank")
    test.session_state["qb_focus"] = 7  # set by "Edit in Question Bank"
    test.run()

    test.button(key="nav_dashboard").click().run()
    assert "qb_focus" not in test.session_state, "leaving the bank forgets the opened question"

    test.button(key="nav_question-bank").click().run()
    assert not test.exception
    assert "qb_focus" not in test.session_state


def test_coverage_marks_gaps_and_opens_the_generator_on_a_topic(api_url: str) -> None:
    ids = seed(api_url)
    test = open_page("source-management")
    test.run()

    assert not test.exception
    assert test.session_state["section_source_management"] == "Coverage"
    page = " ".join(element.value for element in test.markdown)
    assert "Ray Optics" in page and "Wave Optics" in page
    assert "No Easy" in page and "No Medium" in page, "TIR has only Hard questions"

    test.button(key=f"cov_gen_{ids['topic']}").click().run()

    assert test.session_state["page"] == "question-generator"
    assert test.session_state["gen_chapter"] == ids["chapter"]
    assert test.session_state["gen_topic"] == ids["topic"]
