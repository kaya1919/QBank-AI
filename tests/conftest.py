import json
import os
import re
from collections.abc import Generator
from pathlib import Path
from typing import Any

# These must be set before the application is imported. They keep every test away from the
# real database and the real Gemini key, so no test can touch user data or spend money.
os.environ["DATABASE_URL"] = "sqlite://"
os.environ["GOOGLE_API_KEY"] = ""
os.environ["CHECK_DATABASE_ON_STARTUP"] = "false"

import pymupdf
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from backend.app.api.routes import generator as generator_routes
from backend.app.api.routes import sources as source_routes
from backend.app.db.base import Base
from backend.app.db.session import get_db
from backend.app.main import app
from backend.app.services import generation_logging
from backend.question_banks_cbse import figures, source_text, storage
from backend.question_banks_cbse.gemini_client import LLMResult

# Tests run on an in-memory SQLite database. To run them on MySQL instead, point
# QBANK_TEST_DATABASE_URL at an empty database made only for tests: every table in it is
# dropped and recreated for each test.
TEST_DATABASE_URL = os.environ.get("QBANK_TEST_DATABASE_URL", "sqlite://")
engine = (
    create_engine(
        TEST_DATABASE_URL, connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    if TEST_DATABASE_URL.startswith("sqlite")
    else create_engine(TEST_DATABASE_URL, pool_pre_ping=True)
)
TestingSessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


def override_get_db() -> Generator[Session, None, None]:
    db = TestingSessionLocal()
    try:
        yield db
    finally:
        db.close()


app.dependency_overrides[get_db] = override_get_db


@pytest.fixture(autouse=True)
def reset_database() -> Generator[None, None, None]:
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    yield


@pytest.fixture(autouse=True)
def isolated_files(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Send stored PDFs, text caches and generation logs to a temporary folder."""
    pdf_dir = tmp_path / "pdfs"
    monkeypatch.setattr(source_text, "CACHE_DIR", tmp_path / "text_cache")
    monkeypatch.setattr(generation_logging, "GENERATION_LOG_DIR", tmp_path / "logs")
    monkeypatch.setattr(generation_logging, "GENERATION_LOG_FILE", tmp_path / "logs" / "run.jsonl")
    monkeypatch.setattr(generator_routes, "PDF_STORAGE_DIR", pdf_dir)
    monkeypatch.setattr(source_routes, "PDF_STORAGE_DIR", pdf_dir)
    monkeypatch.setattr(
        source_routes,
        "store_uploaded_pdf",
        lambda name, content: storage.store_uploaded_pdf(name, content, destination=pdf_dir),
    )
    monkeypatch.setattr(figures, "FIGURE_CACHE_DIR", tmp_path / "figure_cache")
    monkeypatch.setattr(figures, "IMAGE_STORAGE_DIR", tmp_path / "images")
    # Searched at once, not in a background thread, so tests see the result straight away.
    monkeypatch.setattr(source_routes, "search_in_background", figures.read_figures)
    source_text._topic_sections_cached.cache_clear()
    return pdf_dir


@pytest.fixture
def client() -> Generator[TestClient, None, None]:
    with TestClient(app) as test_client:
        yield test_client


def make_pdf(pages: list[tuple[str, str]]) -> bytes:
    """Build a real PDF with a large heading and wrapped body text on each page."""
    document = pymupdf.open()
    for heading, body in pages:
        page = document.new_page()
        page.insert_text((60, 80), heading, fontsize=20, fontname="hebo")
        words = body.split()
        y = 120
        for start in range(0, len(words), 13):
            page.insert_text((60, y), " ".join(words[start : start + 13]), fontsize=11)
            y += 16
    return document.tobytes()


def draw_circuit(page: Any, top: float, label: str, caption: str) -> None:
    """A textbook-style circuit: separate straight wires with small gaps, a bulb, a letter
    label, and a caption under it."""
    x0, x1, y0, y1 = 150, 400, top, top + 100
    page.draw_line((x0, y0), (x1 - 2, y0))
    page.draw_line((x1, y0), (x1, y1 - 2))
    page.draw_line((x1, y1), (x0 + 2, y1))
    page.draw_line((x0, y1), (x0, y0 + 2))
    page.draw_circle((275, y0), 12)
    page.insert_text((406, top + 55), "A", fontsize=9)
    page.insert_text((150, y1 + 30), f"{label} {caption}", fontsize=9)


def make_figure_pdf() -> bytes:
    """The sample chapter with two captioned figures, and a sentence that only mentions one."""
    document = pymupdf.open(stream=make_pdf(SAMPLE_PAGES), filetype="pdf")
    draw_circuit(document[0], 420, "Figure 1.1", "A cell connected to a bulb")
    draw_circuit(document[1], 560, "Figure 1.2", "Light bent at a boundary")
    document[2].insert_text((60, 700), "Figure 1.1 shows how the bulb lights up.", fontsize=11)
    return document.tobytes()


LONG_BODY = (
    "When light travels from a denser medium to a rarer medium it bends away from the normal. "
    "Beyond the critical angle no refraction occurs, and all of the light is reflected back into "
    "the denser medium. Optical fibres use this effect to carry signals with very little loss. "
)


SAMPLE_PAGES = [
    ("Reflection of Light", "Mirrors obey the laws of reflection. " * 25),
    ("Total Internal Reflection", LONG_BODY * 6),
    ("Lenses", "Convex lenses converge parallel rays at the focus. " * 25),
]


@pytest.fixture
def sample_pdf() -> bytes:
    return make_pdf(SAMPLE_PAGES)


@pytest.fixture
def figure_pdf() -> bytes:
    return make_figure_pdf()


def good_item(code: str, index: int, call: int = 0) -> dict[str, Any]:
    """A valid model output item for a format, worded to be unique within a test."""
    kind = code.lower().replace("_", "x")
    words = f"scenario{kind}{index}x{call} {kind}detail{index} concept{kind}{call}y{index}"
    if code == "MCQ":
        return {
            "question": f"Which option fits {words}?",
            "options": ["first choice", "second choice", "third choice", "fourth choice"],
            "answer": "B",
            "explanation": "Because of the stated rule.",
            "bloom": "applying",
        }
    if code == "AR":
        return {
            "question": f"Assertion (A): {words}.\nReason (R): because of it.",
            "answer": "C",
            "explanation": "The reason is false.",
            "bloom": "analyzing",
        }
    if code == "CASE":
        passage = " ".join(f"{words}word{position}" for position in range(30))
        return {
            "question": passage,
            "parts": [
                {"text": "Part one?", "marks": 1, "answer": "alpha"},
                {
                    "text": "Part two?",
                    "marks": 1,
                    "options": ["p", "q", "r", "s"],
                    "answer": "D",
                },
                {"text": "Part three?", "marks": 2, "answer": "gamma"},
            ],
            "bloom": "applying",
        }
    return {
        "type": code,
        "question": f"Explain {words}.",
        "answer": " ".join(["point"] * 400),
        "marking_points": [
            {"point": "first idea", "marks": 1},
            {"point": "second idea", "marks": 1},
        ],
        "bloom": "understanding",
    }


class FakeLLM:
    """Stands in for Gemini. Answers each request from its schema, and records every call."""

    model = "fake-model"

    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []
        self.verify_failures: list[str] = []
        self.verify_actual_difficulty: dict[str, str] = {}
        self.verify_source_failures: list[str] = []
        self.verify_grade_failures: list[str] = []
        self.verify_distractor_failures: list[str] = []
        self.verify_figure_not_needed: list[str] = []
        self.schema: dict[str, Any] | None = None
        self.fail_with: Exception | None = None
        self.authoring_override: list[str] | None = None

    async def generate(
        self,
        *,
        prompt: str,
        system: str | None = None,
        schema: dict[str, Any] | None = None,
        max_output_tokens: int = 2048,
        temperature: float = 0.4,
        pdf_bytes: bytes | None = None,
        thinking_budget: int = 0,
        images: list[tuple[str, bytes]] | None = None,
    ) -> LLMResult:
        self.calls.append(
            {
                "prompt": prompt,
                "system": system,
                "schema": schema,
                "max_output_tokens": max_output_tokens,
                "temperature": temperature,
                "pdf_bytes": pdf_bytes,
                "thinking_budget": thinking_budget,
                "images": images,
            }
        )
        if self.fail_with:
            raise self.fail_with
        if pdf_bytes:
            count = pymupdf.open(stream=pdf_bytes, filetype="pdf").page_count
            text = "\n".join(
                f"=== PAGE {page} ===\nTranscribed text about internal reflection, page {page}."
                for page in range(1, count + 1)
            )
            return LLMResult(text=text, input_tokens=258 * count, output_tokens=100 * count)
        # Kept for _verify and _author, whose one-argument form tests override.
        self.schema = schema
        if schema and "results" in schema["properties"]:
            return self._verify(prompt)
        return self._author(prompt)

    def _verify(self, prompt: str) -> LLMResult:
        items = json.loads(prompt.split("ITEMS\n", 1)[1])
        row_schema = (self.schema or {}).get("properties", {}).get("results", {}).get("items", {})
        asks_figure = "needs_figure" in row_schema.get("properties", {})
        requested = re.search(r"REQUESTED DIFFICULTY: (EASY|MEDIUM|HARD)", prompt)
        default_difficulty = requested.group(1) if requested else "MEDIUM"
        results = []
        for item in items:
            question = item["question"]
            failed = any(marker in question for marker in self.verify_failures)
            actual_difficulty = next(
                (
                    difficulty
                    for marker, difficulty in self.verify_actual_difficulty.items()
                    if marker in question
                ),
                default_difficulty,
            )
            results.append(
                {
                    "id": item["id"],
                    "ok": not failed,
                    "reason": "wrong" if failed else "",
                    "actual_difficulty": actual_difficulty,
                    "source_supported": not any(
                        marker in question for marker in self.verify_source_failures
                    ),
                    "grade_appropriate": not any(
                        marker in question for marker in self.verify_grade_failures
                    ),
                    "distractors_plausible": not any(
                        marker in question for marker in self.verify_distractor_failures
                    ),
                }
            )
            if asks_figure:
                results[-1]["needs_figure"] = not any(
                    marker in question for marker in self.verify_figure_not_needed
                )
        return LLMResult(text=json.dumps({"results": results}), input_tokens=50, output_tokens=20)

    def _author(self, prompt: str) -> LLMResult:
        schema = self.schema
        if self.authoring_override:
            text = self.authoring_override.pop(0)
            return LLMResult(text=text, input_tokens=100, output_tokens=100, finish_reason="STOP")
        call = len(self.calls)
        output: dict[str, list[dict[str, Any]]] = {}
        arrays = {"MCQ": "mcq", "AR": "assertion_reason", "CASE": "case"}
        # Image-based batches name their figures in the schema; use them in turn.
        figure_ids = next(
            (
                array["items"]["properties"]["figure"]["enum"]
                for array in (schema or {}).get("properties", {}).values()
                if "figure" in array.get("items", {}).get("properties", {})
            ),
            [],
        )
        written = 0
        for count, code in re.findall(r"^- (\d+) × (\w+)$", prompt, re.MULTILINE):
            for index in range(int(count)):
                item = good_item(code, index, call)
                if figure_ids:
                    item["figure"] = figure_ids[written % len(figure_ids)]
                    item["question"] = f"In the circuit shown, {item['question']}"
                    written += 1
                output.setdefault(arrays.get(code, "written"), []).append(item)
        return LLMResult(
            text=json.dumps(output),
            input_tokens=len(prompt) // 4,
            output_tokens=300,
            finish_reason="STOP",
        )


@pytest.fixture
def fake_llm(client: TestClient) -> Generator[FakeLLM, None, None]:
    fake = FakeLLM()
    app.dependency_overrides[generator_routes.get_llm_client] = lambda: fake
    yield fake
    app.dependency_overrides.pop(generator_routes.get_llm_client, None)
