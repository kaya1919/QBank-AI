"""The generator's logic, using a fake model so these tests are free and fully repeatable."""

import asyncio
import json
from pathlib import Path

import pymupdf
import pytest

from backend.question_banks_cbse import source_text
from backend.question_banks_cbse.engine import (
    EngineConfig,
    GenerationJob,
    context_char_budget,
    estimate_generation,
    generate_questions,
    parse_items,
    plan_batches,
)
from backend.question_banks_cbse.formats import (
    ALL_FORMAT_CODES,
    BASE_FORMATS,
    FORMATS,
    formats_for_subject,
    marks_for,
    profile_for,
    valid_marks,
)
from backend.question_banks_cbse.gemini_client import (
    GeminiClient,
    GeneratorServiceError,
    check_gemini_access,
    key_is_set,
)
from backend.question_banks_cbse.prompt_builder import (
    SYSTEM_PROMPT,
    build_user_prompt,
    exemplar_for,
    response_schema,
)
from backend.question_banks_cbse.source_text import (
    SourceDocument,
    SourcePages,
    build_topic_context,
    read_pdf_pages,
)
from backend.question_banks_cbse.validators import is_duplicate, validate_item
from tests.conftest import LONG_BODY, FakeLLM, good_item, make_pdf

CONFIG = EngineConfig(context_char_limit=12000)
PHYSICS = profile_for("Physics")


def write_doc(tmp_path: Path, content: bytes, name: str = "notes.pdf") -> SourceDocument:
    path = tmp_path / name
    path.write_bytes(content)
    return SourceDocument(
        source_id=name, file_name=name, sha256=f"sha-{name}-{len(content)}", path=path
    )


def job_for(document: SourceDocument, counts: dict[str, int], **overrides) -> GenerationJob:
    values = {
        "class_name": "12",
        "subject_name": "Physics",
        "chapter_name": "Ray Optics",
        "topic_name": "Total Internal Reflection",
        "difficulty": "medium",
        "counts": counts,
        "documents": [document],
    }
    return GenerationJob(**(values | overrides))


def run(job: GenerationJob, llm: FakeLLM, config: EngineConfig = CONFIG):
    return asyncio.run(generate_questions(job, llm, config))


def authoring_calls(llm: FakeLLM) -> list[dict]:
    return [call for call in llm.calls if call["system"] == SYSTEM_PROMPT]


def verifying_calls(llm: FakeLLM) -> list[dict]:
    return [call for call in llm.calls if call["thinking_budget"] > 0]


@pytest.fixture
def document(tmp_path: Path, sample_pdf: bytes) -> SourceDocument:
    return write_doc(tmp_path, sample_pdf)


# --- Every format ---------------------------------------------------------------------


def test_the_roadmaps_formats_are_all_offered() -> None:
    assert {"MCQ", "VSA", "SA_2", "SA_3", "LA_5"} <= set(BASE_FORMATS)
    assert {"AR", "CASE"} <= set(BASE_FORMATS), "both appear throughout the CBSE sample papers"


@pytest.mark.parametrize("code", ALL_FORMAT_CODES)
def test_every_format_generates_with_correct_marks(document: SourceDocument, code: str) -> None:
    llm = FakeLLM()

    outcome = run(job_for(document, {code: 1}), llm)

    assert outcome.shortfall == {}
    assert [item["question_type"] for item in outcome.questions] == [code]
    assert outcome.questions[0]["marks"] == marks_for(code, PHYSICS)


@pytest.mark.parametrize("code", ALL_FORMAT_CODES)
def test_every_format_has_a_style_example(code: str) -> None:
    assert exemplar_for(code, PHYSICS), f"no style example for {code}"


@pytest.mark.parametrize(
    ("subject", "code", "marks"),
    [
        ("History", "LA_8", 8),
        ("Economics", "LA_6", 6),
        ("Economics", "SA_4", 4),
        ("Geography", "CASE", 3),
        ("English Core", "CASE", 6),
        ("Physics", "CASE", 4),
    ],
)
def test_marks_follow_the_sample_paper_for_each_subject(
    subject: str, code: str, marks: int
) -> None:
    assert marks_for(code, profile_for(subject)) == marks
    assert valid_marks(code, marks)


def test_subject_names_are_matched_loosely() -> None:
    assert profile_for("7TH MATHS").key == "maths"
    assert profile_for("Mathematics").key == "maths"
    assert profile_for("English Core").key == "english"
    assert profile_for("Fine Arts").key == "general"


def test_subject_only_sees_its_extra_formats() -> None:
    physics = {item["code"] for item in formats_for_subject("Physics")}
    assert "LA_8" not in physics
    assert "LA_8" in {item["code"] for item in formats_for_subject("History")}


def test_objective_answer_letter_becomes_the_option_text(document: SourceDocument) -> None:
    outcome = run(job_for(document, {"MCQ": 1}), FakeLLM())
    assert outcome.questions[0]["answer"] == "second choice"


def test_assertion_reason_gets_the_standard_options(document: SourceDocument) -> None:
    question = run(job_for(document, {"AR": 1}), FakeLLM()).questions[0]
    assert len(question["options"]) == 4
    assert question["answer"] == "Assertion (A) is true, but Reason (R) is false."


def test_case_question_has_parts_marks_and_a_combined_answer(document: SourceDocument) -> None:
    question = run(job_for(document, {"CASE": 1}), FakeLLM()).questions[0]
    assert [part["label"] for part in question["sub_parts"]] == ["(i)", "(ii)", "(iii)"]
    assert sum(part["marks"] for part in question["sub_parts"]) == 4
    assert question["sub_parts"][1]["answer"] == "s", "a letter key resolves to the option"
    assert "(i) alpha" in question["answer"]


def test_marking_scheme_is_scaled_to_the_questions_marks(document: SourceDocument) -> None:
    question = run(job_for(document, {"LA_5": 1}), FakeLLM()).questions[0]
    assert sum(point["marks"] for point in question["marking_scheme"]) == 5


# --- The schema that fixed the real-model failure --------------------------------------


def test_schema_only_offers_arrays_for_the_requested_kinds() -> None:
    schema = response_schema({"MCQ": 2, "SA_3": 1})
    assert set(schema["properties"]) == {"mcq", "written"}
    assert schema["properties"]["mcq"]["minItems"] == "2"
    assert "parts" not in schema["properties"]["mcq"]["items"]["properties"]
    assert schema["properties"]["written"]["items"]["properties"]["type"]["enum"] == ["SA_3"]


def test_written_arrays_total_every_written_format() -> None:
    schema = response_schema({"VSA": 1, "SA_2": 2, "LA_5": 1})
    written = schema["properties"]["written"]
    assert written["maxItems"] == "4"
    assert written["items"]["properties"]["type"]["enum"] == ["VSA", "SA_2", "LA_5"]


def test_case_parts_may_omit_options() -> None:
    schema = response_schema({"CASE": 1})
    part = schema["properties"]["case"]["items"]["properties"]["parts"]["items"]
    assert "options" not in part["required"]


# --- Local validation -----------------------------------------------------------------


def test_answer_may_be_given_as_a_letter_or_as_the_option_text() -> None:
    item = good_item("MCQ", 0)
    for answer in ("B", "b", "(B)", "B.", "second choice", "Second Choice"):
        result = validate_item(item | {"answer": answer}, "MCQ", "easy", PHYSICS)
        assert result.question is not None, answer
        assert result.question["answer"] == "second choice"


def test_option_letter_prefixes_are_removed() -> None:
    options = ["A. one thing", "B) two things", "(C) three things", "d: four things"]
    result = validate_item(good_item("MCQ", 0) | {"options": options}, "MCQ", "easy", PHYSICS)
    assert result.question["options"] == ["one thing", "two things", "three things", "four things"]


def test_an_option_starting_with_a_word_keeps_its_first_letter() -> None:
    options = ["a large mass", "b-field lines", "(i) and (ii)", "c is constant"]
    result = validate_item(
        good_item("MCQ", 0) | {"options": options, "answer": "A"}, "MCQ", "easy", PHYSICS
    )
    assert result.question["options"] == options


@pytest.mark.parametrize(
    ("change", "reason"),
    [
        ({"options": ["a", "b", "c"]}, "four options"),
        ({"options": ["a", "a", "b", "c"]}, "not distinct"),
        ({"answer": "Z"}, "does not match"),
        ({"answer": ""}, "does not match"),
        ({"question": "short"}, "too short"),
        ({"question": "Refer to the figure shown above and pick the right value."}, "figure"),
        ({"question": "According to the text on the topic, which value applies?"}, "narrates"),
        ({"question": "Which statement on page 12 of this book is correct?"}, "source document"),
    ],
)
def test_unusable_mcqs_are_rejected_with_a_reason(change: dict, reason: str) -> None:
    result = validate_item(good_item("MCQ", 0) | change, "MCQ", "easy", PHYSICS)
    assert result.question is None
    assert reason in result.reason


def test_self_correcting_answers_are_rejected() -> None:
    item = good_item("SA_3", 0) | {"answer": "It is 4. Let me re-check that calculation."}
    assert "self-correction" in validate_item(item, "SA_3", "easy", PHYSICS).reason


def test_final_explanation_cannot_contain_a_correction_dialogue() -> None:
    item = good_item("MCQ", 0) | {
        "explanation": "The first sum is 4. No, this is incorrect. It is 10."
    }
    assert "self-correction" in validate_item(item, "MCQ", "easy", PHYSICS).reason


def test_numbered_table_reference_without_its_data_is_rejected() -> None:
    item = good_item("MCQ", 0) | {"question": "Which square-number pair is not listed in Table 1?"}
    assert "table" in validate_item(item, "MCQ", "easy", PHYSICS).reason


def test_wrong_complete_graph_count_in_answer_or_marking_scheme_is_rejected() -> None:
    item = good_item("SA_3", 0) | {
        "question": "A complete graph K4 has six edges. How many edges does K5 have?",
        "answer": "K5 has 11 edges because 6 + 5 = 11.",
        "marking_points": [{"point": "K5 has 11 edges", "marks": 3}],
    }
    assert "K5 edge count" in validate_item(item, "SA_3", "easy", PHYSICS).reason
    item["answer"] = "K5 has 10 edges because the new vertex adds four edges."
    item["marking_points"][0]["point"] = "K5 has 10 edges"
    assert validate_item(item, "SA_3", "easy", PHYSICS).question is not None


def test_subjective_question_needs_a_marking_scheme() -> None:
    item = good_item("SA_3", 0) | {"marking_points": []}
    assert "marking scheme" in validate_item(item, "SA_3", "easy", PHYSICS).reason


def test_word_minimum_applies_to_essay_subjects_but_not_numericals() -> None:
    item = good_item("LA_8", 0) | {"answer": "Far too short for eight marks."}
    assert "words" in validate_item(item, "LA_8", "hard", profile_for("History")).reason
    numerical = good_item("LA_5", 0) | {"answer": "x = 5 m"}
    assert validate_item(numerical, "LA_5", "hard", PHYSICS).question is not None


def test_case_passage_may_refer_to_itself() -> None:
    item = good_item("CASE", 0)
    item["question"] += " According to the passage above the idea holds."
    assert validate_item(item, "CASE", "easy", PHYSICS).question is not None


def test_case_needs_at_least_two_parts_each_answered() -> None:
    item = good_item("CASE", 0)
    too_few = item | {"parts": item["parts"][:1]}
    assert "fewer than two" in validate_item(too_few, "CASE", "easy", PHYSICS).reason
    unanswered = item | {"parts": [item["parts"][0], {"text": "x", "marks": 3, "answer": ""}]}
    assert "no answer" in validate_item(unanswered, "CASE", "easy", PHYSICS).reason


def test_near_duplicates_are_recognised() -> None:
    assert is_duplicate(
        "What is the critical angle of diamond?", ["What is the critical angle of the diamond"]
    )
    assert not is_duplicate("Why does a mirage form?", ["State the laws of reflection."])


# --- Spending only what is needed ------------------------------------------------------


def test_budget_grows_with_the_request_but_is_capped() -> None:
    small = context_char_budget({"MCQ": 2}, 12000)
    large = context_char_budget({"MCQ": 10, "LA_5": 2}, 12000)
    assert small < large
    assert context_char_budget({"LA_8": 50}, 12000) == 12000


def test_one_call_is_used_when_the_request_fits() -> None:
    assert len(plan_batches({"MCQ": 3, "SA_3": 2, "LA_5": 1}, 10)) == 1


def test_large_requests_are_split_without_losing_any_question() -> None:
    batches = plan_batches({"MCQ": 25, "LA_8": 6}, 10)
    assert all(sum(batch.values()) <= 10 for batch in batches)
    assert sum(batch.get("MCQ", 0) for batch in batches) == 25
    assert sum(batch.get("LA_8", 0) for batch in batches) == 6


def test_output_is_capped_on_every_call(document: SourceDocument) -> None:
    llm = FakeLLM()
    run(job_for(document, {"MCQ": 2}), llm)
    assert authoring_calls(llm)[0]["max_output_tokens"] < 1500, "2 needed plus 1 spare"


def test_only_the_topics_text_is_sent_not_the_whole_pdf(document: SourceDocument) -> None:
    llm = FakeLLM()

    outcome = run(job_for(document, {"MCQ": 1}), llm)

    prompt = authoring_calls(llm)[0]["prompt"]
    assert "Beyond the critical angle" in prompt
    assert "Mirrors obey" not in prompt, "other topics must not be paid for"
    assert "Convex lenses" not in prompt
    assert all(call["pdf_bytes"] is None for call in llm.calls), "the PDF itself is never sent"
    assert outcome.context.scope == "topic_section"


def test_prompt_only_describes_the_requested_formats() -> None:
    prompt = build_user_prompt(
        class_name="12",
        subject_name="Physics",
        chapter_name="Ray Optics",
        topic_name="TIR",
        difficulty="hard",
        profile=PHYSICS,
        source_text="text",
        batch={"MCQ": 1},
        avoid=[],
    )
    assert "MCQ (Multiple Choice" in prompt
    assert "Assertion-Reason" not in prompt
    assert "LA_5" not in prompt
    assert "HARD" in prompt


def test_source_text_comes_first_so_prompt_caching_can_apply() -> None:
    prompt = build_user_prompt(
        class_name="12",
        subject_name="Physics",
        chapter_name="Ray Optics",
        topic_name="TIR",
        difficulty="easy",
        profile=PHYSICS,
        source_text="the shared text",
        batch={"MCQ": 1},
        avoid=["An earlier question"],
    )
    assert prompt.startswith("SOURCE TEXT\nthe shared text")
    assert prompt.index("the shared text") < prompt.index("WRITE EXACTLY")


def test_authoring_uses_no_thinking_tokens(document: SourceDocument) -> None:
    llm = FakeLLM()
    run(job_for(document, {"MCQ": 1}), llm)
    assert authoring_calls(llm)[0]["thinking_budget"] == 0


def test_calculations_get_thinking_time_and_small_batches(document: SourceDocument) -> None:
    llm = FakeLLM()
    run(job_for(document, {"MCQ": 6}, subject_name="Mathematics"), llm)
    calls = authoring_calls(llm)
    # 6 needed plus 3 spares, in batches of 4.
    assert [call["thinking_budget"] for call in calls] == [1600, 1600, 512]
    assert calls[0]["max_output_tokens"] > 3200, "the cap must leave room after thinking"


def test_mcq_options_come_after_the_working() -> None:
    order = response_schema({"MCQ": 1})["properties"]["mcq"]["items"]["propertyOrdering"]
    assert order.index("explanation") < order.index("options") < order.index("answer")


def test_estimate_makes_no_model_call(document: SourceDocument) -> None:
    estimate = estimate_generation(job_for(document, {"MCQ": 5, "LA_5": 1}), CONFIG)
    assert estimate.cost_usd > 0
    assert estimate.input_tokens > 0
    assert estimate.output_tokens > 0
    assert estimate.api_calls == 2, "one to write, one to check"
    assert estimate.context.scope == "topic_section"


def test_cost_uses_the_configured_prices(document: SourceDocument) -> None:
    llm = FakeLLM()
    outcome = run(job_for(document, {"MCQ": 1}), llm, EngineConfig(verify_answers=False))
    usage = outcome.usage
    expected = (usage.input_tokens * 0.10 + usage.output_tokens * 0.40) / 1_000_000
    assert usage.cost_usd(CONFIG) == pytest.approx(expected)


# --- Retrying only what is missing -----------------------------------------------------


def test_rejected_items_trigger_a_retry_for_only_the_shortfall(document: SourceDocument) -> None:
    llm = FakeLLM()
    bad = good_item("MCQ", 0, 90) | {"options": ["only", "three", "options"]}
    llm.authoring_override = [
        json.dumps({"mcq": [good_item("MCQ", 0, 91), bad], "written": [good_item("SA_3", 0, 92)]})
    ]

    outcome = run(job_for(document, {"MCQ": 2, "SA_3": 1}), llm)

    assert outcome.shortfall == {}
    assert len(outcome.questions) == 3
    assert any("four options" in item["reason"] for item in outcome.rejected)
    retry_prompt = authoring_calls(llm)[1]["prompt"]
    assert "- 2 × MCQ" in retry_prompt, "1 missing plus 1 spare"
    assert "SA_3" not in retry_prompt, "questions already accepted must not be paid for again"


def test_retries_are_limited(document: SourceDocument) -> None:
    llm = FakeLLM()
    bad = json.dumps({"mcq": [good_item("MCQ", 0) | {"answer": "Z"}]})
    llm.authoring_override = [bad, bad, bad, bad]

    outcome = run(job_for(document, {"MCQ": 1}), llm)

    assert outcome.questions == []
    assert outcome.shortfall == {"MCQ": 1}
    assert len(authoring_calls(llm)) == 3, "one try plus two retries"


def test_extra_items_beyond_the_request_are_ignored(document: SourceDocument) -> None:
    llm = FakeLLM()
    llm.authoring_override = [
        json.dumps({"mcq": [good_item("MCQ", index, 80) for index in range(5)]})
    ]
    assert len(run(job_for(document, {"MCQ": 2}), llm).questions) == 2


def test_questions_already_in_the_bank_are_not_repeated(document: SourceDocument) -> None:
    llm = FakeLLM()
    first = good_item("MCQ", 0, 70)
    llm.authoring_override = [json.dumps({"mcq": [first]})] * 3

    outcome = run(job_for(document, {"MCQ": 1}, existing_questions=[first["question"]]), llm)

    assert outcome.questions == []
    assert any("repeats" in item["reason"] for item in outcome.rejected)


def test_existing_questions_are_listed_for_the_model_to_avoid(document: SourceDocument) -> None:
    llm = FakeLLM()
    run(job_for(document, {"MCQ": 1}, existing_questions=["Why is the sky blue?"]), llm)
    assert "Why is the sky blue?" in authoring_calls(llm)[0]["prompt"]


def test_truncated_output_keeps_the_complete_questions(document: SourceDocument) -> None:
    complete = json.dumps(good_item("MCQ", 0, 60))
    truncated = '{"mcq":[' + complete + ',{"question":"cut o'

    items = parse_items(truncated)

    assert len(items) == 1
    assert items[0]["type"] == "MCQ"


def test_parse_tags_each_array_with_its_format() -> None:
    text = json.dumps(
        {
            "mcq": [{"question": "a"}],
            "assertion_reason": [{"question": "b"}],
            "case": [{"question": "c"}],
            "written": [{"type": "SA_3", "question": "d"}],
        }
    )
    assert [item["type"] for item in parse_items(text)] == ["MCQ", "AR", "CASE", "SA_3"]


def test_latex_that_json_read_as_control_characters_is_put_back() -> None:
    # The model's own JSON, with single backslashes: "\t", "\b", "\f", "\n" and "\r" are JSON
    # escapes, so "\times" arrives as a TAB and "imes".
    text = (
        '{"mcq": [{"question": "If one electron carries $1.6\\times10^{-19}$ C, how many '
        'electrons make 1 A?", "options": ["$1.6\\times10^{-19}$", "$6\\times10^{18}$", '
        '"$\\frac{1}{2}$ and $\\beta$", "$\\nu \\rho \\theta$"], "answer": "C", '
        '"explanation": "Since \\theta and \\frac{a}{b} appear.\\nNext line stays."}]}'
    )
    [item] = parse_items(text)
    assert "$1.6\\times10^{-19}$" in item["question"]
    assert item["options"] == [
        "$1.6\\times10^{-19}$",
        "$6\\times10^{18}$",
        "$\\frac{1}{2}$ and $\\beta$",
        "$\\nu \\rho \\theta$",
    ]
    assert item["explanation"] == "Since \\theta and \\frac{a}{b} appear.\nNext line stays."
    assert not any(char in str(item) for char in "\t\b\f")


def test_unreadable_output_yields_nothing_rather_than_crashing() -> None:
    assert parse_items("this is not JSON") == []
    assert parse_items("[1, 2]") == []


# --- The answer check -----------------------------------------------------------------


def test_every_draft_is_checked_with_a_thinking_budget(document: SourceDocument) -> None:
    llm = FakeLLM()
    outcome = run(job_for(document, {"MCQ": 2, "SA_3": 1}), llm)

    assert outcome.answers_checked is True
    check = verifying_calls(llm)[0]
    assert check["thinking_budget"] >= 1024, "lower budgets missed arithmetic errors in testing"
    assert check["temperature"] == 0.0
    assert "second choice" in check["prompt"], "the checker needs the keyed answer"


def test_a_question_failing_the_check_is_dropped_and_replaced(document: SourceDocument) -> None:
    llm = FakeLLM()
    wrong = good_item("MCQ", 0, 50) | {"question": "WRONGPREMISE about the critical angle?"}
    llm.authoring_override = [json.dumps({"mcq": [wrong, good_item("MCQ", 1, 51)]})]
    llm.verify_failures = ["WRONGPREMISE"]

    outcome = run(job_for(document, {"MCQ": 2}), llm)

    assert len(outcome.questions) == 2
    assert all("WRONGPREMISE" not in item["question_text"] for item in outcome.questions)
    assert any("answer check" in item["reason"] for item in outcome.rejected)
    assert "- 2 × MCQ" in authoring_calls(llm)[1]["prompt"], "1 missing plus 1 spare"


def test_source_unsupported_question_is_rejected_and_retried(document: SourceDocument) -> None:
    llm = FakeLLM()
    unsupported = good_item("MCQ", 0, 70) | {
        "question": "A learner analyses SOURCELESS evidence from an unrelated experiment. Which conclusion follows?"
    }
    llm.authoring_override = [json.dumps({"mcq": [unsupported]})]
    llm.verify_source_failures = ["SOURCELESS"]

    outcome = run(job_for(document, {"MCQ": 1}), llm)

    assert len(outcome.questions) == 1
    assert "SOURCELESS" not in outcome.questions[0]["question_text"]
    assert any("not supported by the source" in item["reason"] for item in outcome.rejected)


def test_hard_question_classified_easy_is_rejected_and_retried(document: SourceDocument) -> None:
    llm = FakeLLM()
    easy = good_item("MCQ", 0, 71) | {
        "question": "A learner analyses TOO_EASY observations. Which conclusion follows from the results?"
    }
    llm.authoring_override = [json.dumps({"mcq": [easy]})]
    llm.verify_actual_difficulty = {"TOO_EASY": "EASY"}

    outcome = run(job_for(document, {"MCQ": 1}, difficulty="hard"), llm)

    assert len(outcome.questions) == 1
    assert "TOO_EASY" not in outcome.questions[0]["question_text"]
    assert outcome.difficulty_checked is True
    assert any("classified it as EASY" in item["reason"] for item in outcome.rejected)


def test_repeated_easy_hard_drafts_leave_an_explicit_shortfall(document: SourceDocument) -> None:
    llm = FakeLLM()
    first = good_item("MCQ", 0, 72) | {
        "question": "A learner analyses TOO_EASY trial-one results. Which conclusion follows?"
    }
    second = good_item("MCQ", 0, 73) | {
        "question": "Two groups compare TOO_EASY trial-two observations. Which claim follows?"
    }
    llm.authoring_override = [json.dumps({"mcq": [first]}), json.dumps({"mcq": [second]})]
    llm.verify_actual_difficulty = {"TOO_EASY": "EASY"}

    outcome = run(
        job_for(document, {"MCQ": 1}, difficulty="hard"),
        llm,
        EngineConfig(max_retries=1),
    )

    assert outcome.questions == []
    assert outcome.shortfall == {"MCQ": 1}
    assert len(outcome.rejected) == 2


def test_implausible_distractors_are_rejected_and_retried(document: SourceDocument) -> None:
    llm = FakeLLM()
    weak = good_item("MCQ", 0, 74) | {
        "question": "A learner analyses SILLY_OPTIONS test results. Which explanation is strongest?"
    }
    llm.authoring_override = [json.dumps({"mcq": [weak]})]
    llm.verify_distractor_failures = ["SILLY_OPTIONS"]

    outcome = run(job_for(document, {"MCQ": 1}, difficulty="hard"), llm)

    assert len(outcome.questions) == 1
    assert any("distractors are not plausible" in item["reason"] for item in outcome.rejected)


def test_direct_recall_cannot_be_labelled_hard() -> None:
    raw = good_item("MCQ", 0, 75) | {
        "question": "Which quality is most important for beginning a scientific journey?"
    }

    outcome = validate_item(raw, "MCQ", "hard", PHYSICS)

    assert outcome.question is None
    assert "direct recall" in outcome.reason


def test_a_reasoning_based_hard_question_can_pass(document: SourceDocument) -> None:
    llm = FakeLLM()
    hard = good_item("MCQ", 0, 76) | {
        "question": (
            "Two groups change different conditions while testing the same hypothesis and obtain "
            "conflicting results. Which redesign best isolates the cause and justifies the conclusion?"
        )
    }
    llm.authoring_override = [json.dumps({"mcq": [hard]})]

    outcome = run(job_for(document, {"MCQ": 1}, difficulty="hard"), llm)

    assert len(outcome.questions) == 1
    assert outcome.difficulty_checked is True


def test_check_can_be_turned_off(document: SourceDocument) -> None:
    llm = FakeLLM()
    outcome = run(job_for(document, {"MCQ": 1}), llm, EngineConfig(verify_answers=False))
    assert verifying_calls(llm) == []
    assert outcome.answers_checked is False


def test_a_failed_check_keeps_questions_already_paid_for(document: SourceDocument) -> None:
    class CheckFails(FakeLLM):
        def _verify(self, prompt):
            raise GeneratorServiceError("Gemini's rate limit was reached.")

    outcome = run(job_for(document, {"MCQ": 1}), CheckFails())

    assert len(outcome.questions) == 1
    assert outcome.answers_checked is False
    assert any("could not run" in warning for warning in outcome.warnings)


# --- Failures -------------------------------------------------------------------------


def test_failure_with_nothing_generated_is_raised(document: SourceDocument) -> None:
    llm = FakeLLM()
    llm.fail_with = GeneratorServiceError("Gemini's rate limit was reached.")
    with pytest.raises(GeneratorServiceError):
        run(job_for(document, {"MCQ": 1}), llm)


def test_failure_part_way_keeps_what_was_paid_for(document: SourceDocument) -> None:
    class FailsSecondBatch(FakeLLM):
        def _author(self, prompt):
            if len(authoring_calls(self)) > 1:
                raise GeneratorServiceError("Gemini's rate limit was reached.")
            return super()._author(prompt)

    outcome = run(job_for(document, {"MCQ": 12}), FailsSecondBatch())

    assert len(outcome.questions) == 10
    assert outcome.shortfall == {"MCQ": 2}
    assert any("stopped early" in warning for warning in outcome.warnings)


def test_choosing_nothing_is_refused(document: SourceDocument) -> None:
    with pytest.raises(GeneratorServiceError):
        run(job_for(document, {}), FakeLLM())


# --- Finding the topic in a PDF --------------------------------------------------------


def _context(document: SourceDocument, topic: str, budget: int = 6000):
    pages = {document.source_id: read_pdf_pages(document)}
    return build_topic_context([document], pages, "Ray Optics", topic, budget)


def test_topic_is_found_by_its_printed_heading(document: SourceDocument) -> None:
    context = _context(document, "Total Internal Reflection")
    assert context.scope == "topic_section"
    assert context.pages == ["notes.pdf (p. 2)"]
    assert context.warnings == []


def test_question_style_headings_are_recognised(tmp_path: Path) -> None:
    doc = write_doc(
        tmp_path,
        make_pdf(
            [
                ("Earlier Section", "Unrelated material about something else. " * 20),
                ("What is a State?", "A state has territory, people and a government. " * 20),
            ]
        ),
    )
    context = _context(doc, "What is a State?")
    assert context.scope == "topic_section"
    assert "p. 2" in context.pages[0]


def test_topic_without_a_heading_is_found_by_keywords(tmp_path: Path) -> None:
    doc = write_doc(
        tmp_path,
        make_pdf(
            [
                ("Light", "Mirrors obey the laws of reflection. " * 20),
                ("Optical Devices", "An optical fibre carries signals over long distances. " * 20),
            ]
        ),
    )
    context = _context(doc, "fibre signals")
    assert context.scope == "keyword_pages"
    assert "p. 2" in context.pages[0]


def test_a_common_word_does_not_dilute_the_budget(tmp_path: Path) -> None:
    pages = [(f"Part {number}", "state " * 150) for number in range(1, 11)]
    pages.insert(4, ("Focus", "state government state government " * 80))
    doc = write_doc(tmp_path, make_pdf(pages))

    context = _context(doc, "state government", budget=700)

    assert context.scope == "keyword_pages"
    assert "p. 5" in context.pages[0], "the most relevant page must be chosen first"


def test_a_missing_topic_is_flagged_before_money_is_spent(document: SourceDocument) -> None:
    context = _context(document, "Quantum tunnelling")
    assert context.scope == "chapter_sample"
    assert "not found" in context.warnings[0]


def test_overall_represents_every_readable_page(document: SourceDocument) -> None:
    context = _context(document, "Overall", budget=6000)

    assert context.scope == "whole_pdf"
    assert context.pages == ["notes.pdf (p. 1-3)"]
    assert all(heading in context.text for heading in ("Reflection", "Internal", "Lenses"))


def test_overall_batches_receive_balanced_page_coverage_targets(
    document: SourceDocument,
) -> None:
    llm = FakeLLM()

    run(job_for(document, {"MCQ": 12}, topic_name="Overall"), llm)

    target_blocks = [
        call["prompt"].split("COVERAGE TARGETS FOR THIS BATCH\n", 1)[1].split("Difficulty:", 1)[0]
        for call in authoring_calls(llm)
    ]
    combined = "".join(target_blocks)
    assert len(target_blocks) == 2
    for page in range(1, 4):
        assert combined.count(f"notes.pdf p.{page}") == 1


@pytest.mark.parametrize(
    ("first", "second"),
    [
        (
            "Why is a bicycle tyre flat when a puncture may be present?",
            "Describe the scientific method used to find the cause of a flat bicycle tire.",
        ),
        (
            "Science is like a giant unending jigsaw puzzle. What does this suggest?",
            "Explain the giant and unending jigsaw-puzzle analogy for scientific discovery.",
        ),
        (
            "How can new discoveries change our understanding of the world?",
            "Justify why a new discovery often changes the way the world is understood.",
        ),
        (
            "Differentiate curiosity and observation in the scientific process.",
            "Explain how curiosity and observation work together to begin science.",
        ),
    ],
)
def test_obvious_conceptual_rewrites_are_duplicates(first: str, second: str) -> None:
    assert is_duplicate(second, [first])


def test_budget_is_respected(document: SourceDocument) -> None:
    assert _context(document, "Unknown topic", budget=800).chars < 1000


def test_several_sources_are_searched_and_the_best_match_wins(
    tmp_path: Path, sample_pdf: bytes
) -> None:
    good = write_doc(tmp_path, sample_pdf, "textbook.pdf")
    other = write_doc(tmp_path, make_pdf([("Unrelated", "Nothing relevant here. " * 30)]), "x.pdf")
    pages = {doc.source_id: read_pdf_pages(doc) for doc in (other, good)}

    context = build_topic_context(
        [other, good], pages, "Ray Optics", "Total Internal Reflection", 6000
    )

    assert context.scope == "topic_section"
    assert context.source_ids == ["textbook.pdf"]


def test_page_text_is_cached_and_running_headers_removed(tmp_path: Path) -> None:
    document = pymupdf.open()
    for number in range(1, 6):
        page = document.new_page()
        page.insert_text((60, 40), "Reprint 2026-27", fontsize=9)
        page.insert_text(
            (60, 120), f"Unique content number {number}. " + LONG_BODY[:60], fontsize=11
        )
    doc = write_doc(tmp_path, document.tobytes())

    pages = read_pdf_pages(doc)

    assert all("Reprint" not in text for text in pages.pages)
    doc.path.unlink()
    assert read_pdf_pages(doc).pages == pages.pages, "the cache must answer without the file"


def test_unreadable_pdf_gives_a_clear_error(tmp_path: Path) -> None:
    doc = write_doc(tmp_path, b"%PDF-1.7\nthis is not really a PDF")
    with pytest.raises(source_text.SourceTextError):
        read_pdf_pages(doc)


# --- Scanned PDFs ---------------------------------------------------------------------


@pytest.fixture
def scanned_document(tmp_path: Path) -> SourceDocument:
    document = pymupdf.open()
    for _ in range(3):
        document.new_page()
    return write_doc(tmp_path, document.tobytes(), "scanned.pdf")


def test_scanned_pdf_is_transcribed_once_then_reused_for_free(
    scanned_document: SourceDocument,
) -> None:
    job = job_for(scanned_document, {"MCQ": 1}, topic_name="internal reflection")
    first = FakeLLM()
    assert len(run(job, first).questions) == 1
    assert sum(1 for call in first.calls if call["pdf_bytes"]) == 1

    second = FakeLLM()
    assert len(run(job, second).questions) == 1
    assert sum(1 for call in second.calls if call["pdf_bytes"]) == 0


def test_estimate_warns_about_the_one_time_transcription(scanned_document: SourceDocument) -> None:
    estimate = estimate_generation(job_for(scanned_document, {"MCQ": 1}), CONFIG)
    assert estimate.ocr_pages == 3
    assert "transcribed once" in estimate.context.warnings[0]


def test_transcription_is_capped_and_says_so(tmp_path: Path) -> None:
    document = pymupdf.open()
    for _ in range(5):
        document.new_page()
    doc = write_doc(tmp_path, document.tobytes(), "long_scan.pdf")
    job = job_for(doc, {"MCQ": 1}, topic_name="internal reflection")

    outcome = run(job, FakeLLM(), EngineConfig(ocr_max_pages=2))

    assert any("3 were skipped" in warning for warning in outcome.warnings)


def test_a_text_pdf_with_a_blank_page_is_not_sent_for_transcription(tmp_path: Path) -> None:
    document = pymupdf.open(stream=make_pdf([("Total Internal Reflection", LONG_BODY * 4)]))
    document.new_page()
    doc = write_doc(tmp_path, document.tobytes())
    llm = FakeLLM()

    run(job_for(doc, {"MCQ": 1}), llm)

    assert all(call["pdf_bytes"] is None for call in llm.calls)


# --- Gemini client --------------------------------------------------------------------


@pytest.mark.parametrize("value", [None, "", "PASTE_YOUR_KEY", "your_key_here", "REPLACE_ME"])
def test_placeholder_keys_are_not_treated_as_configured(value: str | None) -> None:
    assert not key_is_set(value)
    assert check_gemini_access(value, "any-model")[0] is False


def test_response_parsing_counts_thinking_as_output() -> None:
    result = GeminiClient._parse(
        {
            "candidates": [{"content": {"parts": [{"text": "{}"}]}, "finishReason": "STOP"}],
            "usageMetadata": {
                "promptTokenCount": 100,
                "cachedContentTokenCount": 40,
                "candidatesTokenCount": 30,
                "thoughtsTokenCount": 20,
            },
        }
    )
    assert (result.input_tokens, result.cached_tokens, result.output_tokens) == (100, 40, 50)


def test_blocked_response_gives_a_clear_error() -> None:
    with pytest.raises(GeneratorServiceError, match="SAFETY"):
        GeminiClient._parse({"promptFeedback": {"blockReason": "SAFETY"}})


def test_source_pages_report_their_count() -> None:
    assert SourcePages(pages=["a", "b"], image_pages=[]).page_count == 2


def test_format_catalogue_is_consistent() -> None:
    assert set(FORMATS) == set(ALL_FORMAT_CODES)
    for code, item in FORMATS.items():
        assert item.code == code
        assert item.est_output_tokens > 0
        assert valid_marks(code, item.marks)


# --- Review findings on a Grade 6 sample (10 Nov 2026) ----------------------------------


def _mcq(question: str, concept: str, scenario: str, index: int) -> dict:
    return good_item("MCQ", index, 90) | {
        "question": question,
        "concept": concept,
        "scenario": scenario,
    }


def test_two_questions_on_the_same_scenario_are_not_both_kept(document: SourceDocument) -> None:
    llm = FakeLLM()
    first = _mcq(
        "Riya waters her drooping fern. Which step is she taking?",
        "testing a guess",
        "wilting houseplant",
        0,
    )
    second = _mcq(
        "Arun sees pale tulsi leaves by the door. What should he do next?",
        "next step after a hypothesis",
        "yellowing houseplant leaves",
        1,
    )
    third = _mcq(
        "A mechanic dips a wheel in water. Why?",
        "checking a hypothesis by experiment",
        "flat bicycle tyre",
        2,
    )
    llm.authoring_override = [json.dumps({"mcq": [first, second, third]})]

    outcome = run(job_for(document, {"MCQ": 3}), llm, EngineConfig(max_retries=0))

    kept = [item["question_text"] for item in outcome.questions]
    assert first["question"] in kept and third["question"] in kept
    assert second["question"] not in kept
    assert any("scenario" in item["reason"] for item in outcome.rejected)
    assert all("_scenario" not in item and "_concept" not in item for item in outcome.questions)


def test_neighbouring_concepts_in_one_chapter_are_not_treated_as_repeats(
    document: SourceDocument,
) -> None:
    llm = FakeLLM()
    first = _mcq(
        "Order the steps a curious cook follows. Which comes first?",
        "steps of the scientific method",
        "dal spilling from cooker",
        0,
    )
    second = _mcq(
        "Which daily job uses the method most clearly?",
        "scientific method in daily life",
        "electrician and faulty bulb",
        1,
    )
    llm.authoring_override = [json.dumps({"mcq": [first, second]})]

    assert len(run(job_for(document, {"MCQ": 2}), llm, EngineConfig(max_retries=0)).questions) == 2


def test_stored_difficulty_is_the_level_the_check_measured(document: SourceDocument) -> None:
    llm = FakeLLM()
    harder = good_item("MCQ", 0, 91) | {
        "question": "Two students REALLYHARD compare results. Which claim holds?"
    }
    llm.authoring_override = [json.dumps({"mcq": [harder, good_item("MCQ", 1, 91)]})]
    llm.verify_actual_difficulty = {"REALLYHARD": "HARD"}

    outcome = run(job_for(document, {"MCQ": 2}), llm)

    by_text = {item["question_text"]: item["difficulty"] for item in outcome.questions}
    assert by_text[harder["question"]] == "HARD"
    assert sorted(by_text.values()) == ["HARD", "MEDIUM"]


def test_easy_questions_are_not_accepted_as_medium(document: SourceDocument) -> None:
    llm = FakeLLM()
    easy = good_item("MCQ", 0, 92) | {
        "question": "Which word RECALLONLY names the study of nature?"
    }
    llm.authoring_override = [json.dumps({"mcq": [easy]})]
    llm.verify_actual_difficulty = {"RECALLONLY": "EASY"}

    outcome = run(job_for(document, {"MCQ": 1}), llm)

    assert all("RECALLONLY" not in item["question_text"] for item in outcome.questions)
    assert any("classified it as EASY" in item["reason"] for item in outcome.rejected)


def test_mcq_answers_are_spread_across_the_four_positions(document: SourceDocument) -> None:
    outcome = run(job_for(document, {"MCQ": 8}), FakeLLM())

    positions = [item["options"].index(item["answer"]) for item in outcome.questions]
    assert sorted(positions) == [0, 0, 1, 1, 2, 2, 3, 3]
    assert all(item["answer"] == "second choice" for item in outcome.questions)


def test_options_that_refer_to_each_other_keep_their_order() -> None:
    from backend.question_banks_cbse.engine import balance_answer_positions

    options = ["Sand", "Salt", "Both sand and salt", "None of these"]
    questions = [{"question_type": "MCQ", "options": list(options), "answer": "Salt"}]
    balance_answer_positions(questions)
    assert questions[0]["options"] == options


def test_identical_assertion_reason_keys_are_flagged(document: SourceDocument) -> None:
    llm = FakeLLM()
    stems = [
        ("Light bends at a boundary", "speed changes between media"),
        ("Diamonds sparkle brightly", "their critical angle is small"),
        ("Optical fibres carry signals", "light reflects totally inside them"),
    ]
    llm.authoring_override = [
        json.dumps(
            {
                "assertion_reason": [
                    {
                        "question": f"Assertion (A): {first}.\nReason (R): {second}.",
                        "answer": "A",
                        "explanation": "R explains A.",
                        "bloom": "understanding",
                    }
                    for first, second in stems
                ]
            }
        )
    ]
    outcome = run(job_for(document, {"AR": 3}), llm)
    assert len(outcome.questions) == 3
    assert any("same answer" in warning for warning in outcome.warnings)


@pytest.mark.parametrize(
    "stem",
    [
        "Explain the idea using two examples from the text.",
        "Name two materials mentioned in the text and describe them.",
        "Describe the method given in the chapter for testing a guess.",
        "What does this lesson's story show? Use examples in the lesson.",
        "How does the text suggest that scientists work together?",
        "Identify two ways science is in daily life, apart from the examples of cooking.",
        "Using the examples given, explain how curiosity helps us learn.",
    ],
)
def test_questions_that_point_to_the_text_are_rejected(stem: str) -> None:
    raw = good_item("SA_3", 0, 93) | {"question": stem}
    result = validate_item(raw, "SA_3", "medium", PHYSICS)
    assert result.question is None
    assert result.reason == "it refers to the source document"


def test_a_text_message_is_not_mistaken_for_the_source() -> None:
    raw = good_item("SA_3", 0, 95) | {
        "question": "Riya reads the text message from her friend about a flat tyre. What should she test first?"
    }
    assert validate_item(raw, "SA_3", "medium", PHYSICS).question is not None


def test_markdown_and_american_spelling_are_cleaned() -> None:
    raw = good_item("SA_3", 0, 94) | {
        "question": "Analyze why the color of the leaves changed.",
        "answer": "First, I would **observe** the plant. " + " ".join(["point"] * 60),
        "marking_points": [{"point": "## Organized observation", "marks": 3}],
    }
    question = validate_item(raw, "SA_3", "medium", PHYSICS).question
    assert question["question_text"] == "Analyse why the colour of the leaves changed."
    assert "**" not in question["answer"] and "observe the plant" in question["answer"]
    assert question["marking_scheme"][0]["point"] == "Organised observation"


def test_too_many_questions_for_a_short_source_are_warned_about(
    tmp_path: Path,
) -> None:
    short = write_doc(
        tmp_path, make_pdf([("Science", "Curiosity drives science. " * 120)]), "short.pdf"
    )
    estimate = estimate_generation(
        job_for(short, {"MCQ": 30}, topic_name="Overall", chapter_name="Science"), CONFIG
    )
    assert any("distinct questions" in warning for warning in estimate.context.warnings)


def test_assertion_reason_below_class_9_is_warned_about(document: SourceDocument) -> None:
    junior = estimate_generation(job_for(document, {"AR": 1}, class_name="6"), CONFIG)
    senior = estimate_generation(job_for(document, {"AR": 1}, class_name="XII"), CONFIG)
    assert any("Assertion-Reason" in warning for warning in junior.context.warnings)
    assert not any("Assertion-Reason" in warning for warning in senior.context.warnings)


def test_prompts_carry_the_new_rules() -> None:
    from backend.question_banks_cbse.prompt_builder import VERIFY_SYSTEM_PROMPT

    assert "from the text" in SYSTEM_PROMPT and "Indian English" in SYSTEM_PROMPT
    assert "scenario" in SYSTEM_PROMPT
    assert "only names or asks about" in VERIFY_SYSTEM_PROMPT
    assert "option (b)" in VERIFY_SYSTEM_PROMPT
    schema = response_schema({"MCQ": 1, "SA_3": 1})
    for array in ("mcq", "written"):
        assert {"concept", "scenario"} <= set(schema["properties"][array]["items"]["required"])


# --- Class 10 Coordinate Geometry run: 5 of 16 generated (12 Nov 2026) -------------------

COORDINATE_GEOMETRY = [
    "Find the distance between the points P(2, 3) and Q(4, 1).",
    "Find the ratio in which the y-axis divides the line segment joining (5, -6) and (-1, -4).",
    "Show that the points A(1, 2), B(3, 4) and C(5, 6) are collinear.",
    "Find a relation between x and y such that the point (x, y) is equidistant from (3, 6) and (-3, 4).",
    "Find the midpoint of the line segment joining the points (2, 3) and (4, 7).",
    "Find the coordinates of the points of trisection of the segment joining (4, -1) and (-2, -3).",
    "Show that the points (1, 7), (4, 2), (-1, -1) and (-4, 4) are the vertices of a square.",
    "Find the value of k if the points A(2, 3), B(4, k) and C(6, -3) are collinear.",
]


def test_different_maths_questions_are_not_called_repeats() -> None:
    for index, question in enumerate(COORDINATE_GEOMETRY):
        others = COORDINATE_GEOMETRY[:index]
        assert not is_duplicate(question, others), question


def test_maths_repeats_with_new_numbers_or_spelling_are_still_caught() -> None:
    assert is_duplicate(
        "Find the distance between the points A(1, 5) and B(7, 2).", [COORDINATE_GEOMETRY[0]]
    )
    assert is_duplicate(
        "Find the mid-point of the segment joining the points (2, 3) and (4, 7).",
        [COORDINATE_GEOMETRY[4]],
    )


def test_a_draft_that_fails_the_check_does_not_block_later_drafts(
    document: SourceDocument,
) -> None:
    llm = FakeLLM()
    wrong = good_item("MCQ", 0, 96) | {
        "question": "BADKEY Find the distance between the points P(2, 3) and Q(4, 1)."
    }
    fixed = good_item("MCQ", 0, 97) | {
        "question": "Find the distance between the points A(-1, 4) and B(3, 1)."
    }
    llm.authoring_override = [json.dumps({"mcq": [wrong]}), json.dumps({"mcq": [fixed]})]
    llm.verify_failures = ["BADKEY"]

    outcome = run(job_for(document, {"MCQ": 1}), llm)

    assert [item["question_text"] for item in outcome.questions] == [fixed["question"]]


def test_a_retry_is_told_why_earlier_drafts_failed(document: SourceDocument) -> None:
    llm = FakeLLM()
    wrong = good_item("MCQ", 0, 98) | {"question": "BADKEY Which option fits the reflected ray?"}
    llm.authoring_override = [json.dumps({"mcq": [wrong]})]
    llm.verify_failures = ["BADKEY"]

    run(job_for(document, {"MCQ": 1}), llm)

    retry_prompt = authoring_calls(llm)[1]["prompt"]
    assert "EARLIER DRAFTS WERE REJECTED" in retry_prompt
    assert "MCQ: wrong" in retry_prompt


def test_maths_answers_get_a_bigger_check_budget(document: SourceDocument) -> None:
    physics_llm, history_llm = FakeLLM(), FakeLLM()
    run(job_for(document, {"MCQ": 2}), physics_llm)
    run(job_for(document, {"MCQ": 2}, subject_name="History"), history_llm)
    assert (
        verifying_calls(physics_llm)[0]["thinking_budget"]
        == 2 * (verifying_calls(history_llm)[0]["thinking_budget"])
    )


def test_the_prompts_ask_for_real_multi_step_original_maths() -> None:
    from backend.question_banks_cbse.prompt_builder import VERIFY_SYSTEM_PROMPT

    assert "one formula substitution" in SYSTEM_PROMPT
    assert "solved example or exercise" in SYSTEM_PROMPT
    assert "sub-topics" in SYSTEM_PROMPT
    assert "re-solve it yourself" in VERIFY_SYSTEM_PROMPT
    assert "situation is impossible" in VERIFY_SYSTEM_PROMPT


class _CutOffCheck(FakeLLM):
    """The answer check's reply is cut off mid-way, as Gemini does at its output cap."""

    def __init__(self, cut_offs: int) -> None:
        super().__init__()
        self.cut_offs = cut_offs

    def _verify(self, prompt: str):
        result = super()._verify(prompt)
        if self.cut_offs > 0:
            self.cut_offs -= 1
            text = result.text
            first_row_end = text.index("}") + 1
            result.text = text[: first_row_end + 12]
        return result


def test_a_cut_off_check_is_asked_again_rather_than_passed(document: SourceDocument) -> None:
    llm = _CutOffCheck(cut_offs=1)
    outcome = run(job_for(document, {"MCQ": 3}), llm)

    assert len(outcome.questions) == 3
    assert len(verifying_calls(llm)) == 2


def test_questions_the_check_never_reached_are_not_passed(document: SourceDocument) -> None:
    llm = _CutOffCheck(cut_offs=99)
    outcome = run(job_for(document, {"MCQ": 3}), llm, EngineConfig(max_retries=0))

    # Only the first verdict ever arrives; the other four drafts (two of them spares) were
    # never checked.
    assert len(outcome.questions) == 1
    assert sum("could not be completed" in item["reason"] for item in outcome.rejected) == 4


# --- Class 10 Coordinate Geometry topics: 0 of 10 at Hard (16 Nov 2026) --------------------


def test_alternating_running_headers_are_removed() -> None:
    from backend.question_banks_cbse.source_text import _strip_edge_repeats

    pages = [
        f"{'COORDINATE GEOMETRY' if index % 2 else 'MATHEMATICS'}\nBody text {index} about points."
        for index in range(10)
    ]
    cleaned = _strip_edge_repeats(pages)
    assert all("COORDINATE GEOMETRY" not in page and "MATHEMATICS" not in page for page in cleaned)
    assert all(f"Body text {index}" in page for index, page in enumerate(cleaned))


def test_a_repeated_body_line_is_not_taken_for_a_header() -> None:
    from backend.question_banks_cbse.source_text import _strip_edge_repeats

    pages = [
        f"Heading {i}\nIntro {i}\nMore {i}\nSolution :\nWorking {i}\nEnd {i}\nLast {i}\nFoot {i}"
        for i in range(8)
    ]
    assert all("Solution :" in page for page in _strip_edge_repeats(pages))


@pytest.fixture
def coordinate_geometry(tmp_path: Path) -> tuple[SourceDocument, dict]:
    pdf = make_pdf(
        [
            (
                "7.1 Introduction",
                "You have studied how to locate a point on axes in a plane. " * 12,
            ),
            (
                "7.2 Distance Formula",
                "The distance between two points uses Pythagoras theorem. " * 12,
            ),
            (
                "Exercises",
                "Check whether the points form a triangle or a square and are collinear. " * 10,
            ),
            (
                "7.3 Section Formula",
                "A point divides the segment internally in the ratio m : n. " * 12,
            ),
            ("Examples", "Find the mid-point and the points of trisection of the segment. " * 10),
        ]
    )
    document = write_doc(tmp_path, pdf, "coordinates.pdf")
    return document, {document.source_id: read_pdf_pages(document)}


@pytest.mark.parametrize(
    ("topic", "expected_page"),
    [
        ("Basics of Coordinate Geometry", 1),
        ("Distance Formula and Its Applications", 2),
        ("Section Formula and Ratio of Division", 4),
    ],
)
def test_topics_named_after_a_heading_find_its_section(
    coordinate_geometry, topic: str, expected_page: int
) -> None:
    document, pages = coordinate_geometry
    context = build_topic_context([document], pages, "Coordinate Geometry", topic, 12000)
    assert context.scope == "topic_section"
    assert f"[p.{expected_page}]" in context.text


def test_topic_words_match_other_forms_of_the_word(coordinate_geometry) -> None:
    document, pages = coordinate_geometry
    collinear = build_topic_context(
        [document],
        pages,
        "Coordinate Geometry",
        "Collinearity and Identification of Geometrical Figures",
        12000,
    )
    midpoint = build_topic_context(
        [document], pages, "Coordinate Geometry", "Midpoint Formula and Division", 12000
    )
    assert "[p.3]" in collinear.text, "collinear, triangle and square are on page 3"
    assert "[p.5]" in midpoint.text, "the book writes mid-point"


def test_correct_questions_one_level_easier_fill_a_hard_request(
    document: SourceDocument,
) -> None:
    llm = FakeLLM()
    llm.verify_actual_difficulty = {"scenario": "MEDIUM"}  # every fake item is rated Medium

    outcome = run(job_for(document, {"MCQ": 2}, difficulty="hard"), llm)

    assert len(outcome.questions) == 2
    assert {item["difficulty"] for item in outcome.questions} == {"MEDIUM"}
    assert any("not Hard" in warning for warning in outcome.warnings)
    assert all("_held_reason" not in item for item in outcome.questions)


def test_questions_two_levels_easier_or_wrong_are_never_used(document: SourceDocument) -> None:
    llm = FakeLLM()
    llm.verify_actual_difficulty = {"scenario": "EASY"}
    assert run(job_for(document, {"MCQ": 1}, difficulty="hard"), llm).questions == []

    wrong = FakeLLM()
    wrong.verify_actual_difficulty = {"scenario": "MEDIUM"}
    wrong.verify_failures = ["scenario"]
    assert run(job_for(document, {"MCQ": 1}, difficulty="hard"), wrong).questions == []


def test_reserve_questions_wait_for_the_retries(document: SourceDocument) -> None:
    llm = FakeLLM()
    medium = good_item("MCQ", 0, 120) | {"question": "MEDIUMONLY Which option fits the ray?"}
    hard = good_item("MCQ", 1, 121) | {
        "question": "Two students compare refraction results. Which holds?"
    }
    llm.authoring_override = [json.dumps({"mcq": [medium]}), json.dumps({"mcq": [hard]})]
    llm.verify_actual_difficulty = {"MEDIUMONLY": "MEDIUM"}

    outcome = run(job_for(document, {"MCQ": 1}, difficulty="hard"), llm)

    assert [item["question_text"] for item in outcome.questions] == [hard["question"]]
    assert outcome.questions[0]["difficulty"] == "HARD"
    assert any("classified it as MEDIUM" in item["reason"] for item in outcome.rejected)


def test_no_call_ever_sends_a_thinking_budget_gemini_refuses(document: SourceDocument) -> None:
    """Gemini rejects 1-511. A one-question maths retry once sent 400 and stopped the run."""
    llm = FakeLLM()
    run(job_for(document, {"LA_5": 1}, subject_name="Mathematics"), llm)
    budgets = [call["thinking_budget"] for call in llm.calls]
    assert budgets and all(budget == 0 or budget >= 512 for budget in budgets), budgets


def test_the_gemini_client_raises_a_too_small_thinking_budget() -> None:
    import inspect

    from backend.question_banks_cbse import gemini_client

    assert "max(thinking_budget, 512)" in inspect.getsource(gemini_client.GeminiClient.generate)


def test_long_answers_from_a_very_short_topic_are_warned_about(tmp_path: Path) -> None:
    short = write_doc(tmp_path, make_pdf([("Basics", "Points have coordinates. " * 60)]), "b.pdf")
    job = job_for(short, {"MCQ": 1, "LA_5": 2}, topic_name="Overall", chapter_name="Coordinates")
    warnings = estimate_generation(job, CONFIG).context.warnings
    assert any("too little" in warning and "long answers" in warning for warning in warnings)
    short_only = job_for(short, {"MCQ": 2}, topic_name="Overall", chapter_name="Coordinates")
    assert not any(
        "too little" in w for w in estimate_generation(short_only, CONFIG).context.warnings
    )


# --- Class 6 Science, 25 Nov 2026: 14 asked, 6 then 2 then 1 came back ----------------------


def test_each_round_drafts_spares_so_one_run_fills_the_count(document: SourceDocument) -> None:
    llm = FakeLLM()
    # Half the first round's drafts fail; the spares make up for them in the same round.
    bad = good_item("MCQ", 9, 40) | {"options": ["only", "three", "options"]}
    llm.authoring_override = [
        json.dumps({"mcq": [good_item("MCQ", 0, 41), bad, good_item("MCQ", 1, 42), bad]})
    ]

    outcome = run(job_for(document, {"MCQ": 2}), llm)

    assert len(outcome.questions) == 2
    assert outcome.shortfall == {}
    assert len(authoring_calls(llm)) == 1, "no second round was needed"
    assert "- 3 × MCQ" in authoring_calls(llm)[0]["prompt"], "2 needed plus 1 spare"


def test_spares_that_pass_are_dropped_not_returned(document: SourceDocument) -> None:
    llm = FakeLLM()
    llm.authoring_override = [
        json.dumps({"mcq": [good_item("MCQ", index, 60 + index) for index in range(3)]})
    ]

    outcome = run(job_for(document, {"MCQ": 2}), llm)

    assert len(outcome.questions) == 2
    assert not any("spare" in item["reason"] for item in outcome.rejected)


def test_many_saved_questions_warn_that_new_ones_will_repeat(document: SourceDocument) -> None:
    estimate = estimate_generation(
        job_for(document, {"MCQ": 5}, existing_questions=["x"] * 28, saved_count=28), CONFIG
    )
    assert any("already has 28 saved questions" in item for item in estimate.context.warnings)


# --- Class 7 "Ever-Evolving World of Science" review, 25 Nov 2026 ---------------------------


def _written(question: str, points: int = 2) -> dict:
    return good_item("SA_3", 0, 7) | {
        "question": question,
        "marking_points": [{"point": f"idea {n}", "marks": 1} for n in range(points)],
    }


@pytest.mark.parametrize(
    ("question", "points", "reason"),
    [
        ("Suggest two guiding questions about heat.", 3, "asks for 2"),
        ("Outline at least three questions about static charge.", 2, "asks for 3"),
        ("What question could a teacher ask about ice?", 2, "teacher"),
        ("Explain the changes as presented in the context of materials.", 2, "narrates"),
        ("Suggest two guiding questions about heat.", 2, None),
        ("Outline at least three questions about static charge.", 5, None),
        ("State two ways and explain why they work.", 3, None),
    ],
)
def test_written_questions_match_their_scheme_and_address_the_student(
    question: str, points: int, reason: str | None
) -> None:
    result = validate_item(_written(question, points), "SA_3", "medium", PHYSICS)
    if reason is None:
        assert result.question is not None, result.reason
    else:
        assert reason in str(result.reason)


def test_how_science_works_is_not_one_scenario() -> None:
    from backend.question_banks_cbse.validators import scenarios_match

    assert not scenarios_match("Scientific exploration", "General scientific exploration")
    assert scenarios_match("wilting houseplant", "houseplant with yellow leaves")


def test_written_answers_telling_the_same_process_are_repeats() -> None:
    from backend.question_banks_cbse.validators import repeats_an_answer

    first = {
        "marking_scheme": [{}],
        "answer": "The Sun's heat causes water to evaporate from seas. This water vapour rises, "
        "cools, and forms clouds, which then fall as rain on land.",
    }
    second = {
        "marking_scheme": [{}],
        "answer": "The Sun's heat causes water from seas and other bodies to evaporate, turning "
        "into water vapour. This vapour rises and condenses to form clouds and rain on land.",
    }
    other = {
        "marking_scheme": [{}],
        "answer": "Grouping materials with similar properties organises knowledge, shows "
        "patterns and lets us predict how metals and non-metals behave.",
    }
    assert repeats_an_answer(second, [first])
    assert not repeats_an_answer(other, [first])


def test_evidence_must_really_be_in_the_source() -> None:
    from backend.question_banks_cbse.validators import evidence_in_source

    source = "We will look at how heat \ufb02 ows. Even the Earth and the\nMoon can cast shadows."
    assert evidence_in_source("look at how heat flows", source)
    assert evidence_in_source("the Earth and the Moon can cast shadows", source)
    assert not evidence_in_source("Metals are better conductors of heat than wood", source)
    assert not evidence_in_source("", source)


class _EvidenceLLM(FakeLLM):
    evidence = ""

    def _verify(self, prompt: str):
        result = super()._verify(prompt)
        rows = json.loads(result.text)["results"]
        for row in rows:
            row["evidence"] = self.evidence
        result.text = json.dumps({"results": rows})
        return result


@pytest.mark.parametrize(
    ("subject", "evidence", "kept"),
    [
        ("Science", "", 0),
        ("Science", "light travels from a denser medium to a rarer medium", 1),
        ("English", "", 1),
        ("Physics", "", 1),
    ],
)
def test_an_answer_without_words_in_the_source_is_rejected(
    document: SourceDocument, subject: str, evidence: str, kept: int
) -> None:
    llm = _EvidenceLLM()
    llm.evidence = evidence
    job = job_for(document, {"MCQ": 1}, subject_name=subject)
    outcome = run(job, llm, EngineConfig(max_retries=0))
    assert len(outcome.questions) == kept


def test_one_part_of_a_chapter_cannot_take_over_an_overall_set(document: SourceDocument) -> None:
    llm = FakeLLM()
    same = [good_item("MCQ", n, 33) | {"subtopic": "water cycle"} for n in range(9)]
    llm.authoring_override = [json.dumps({"mcq": same})]
    job = job_for(document, {"MCQ": 6}, subject_name="Science", topic_name="Overall")

    outcome = run(job, llm)

    assert any("this part of the chapter" in item["reason"] for item in outcome.rejected)
    assert len(outcome.questions) == 6, "later rounds fill the rest from other parts"
    assert all("_subtopic" not in item for item in outcome.questions)
