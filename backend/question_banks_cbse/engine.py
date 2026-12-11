"""Low-cost question generation for every format.

A run works in six steps:

1. Read the chapter's source PDFs locally. A scanned PDF is transcribed once, then cached.
2. Keep only the text about the selected topic, within a budget set by the request.
3. Ask the model for the requested formats, in as few calls as possible.
4. Check each returned item locally and repair what can be repaired for free.
5. Have the model independently check the answers, which costs far less than a wrong question.
6. Ask again only for what is still missing, a limited number of times.

This module knows nothing about FastAPI or the database, so it can be tested with a fake model.
"""

import asyncio
import json
import logging
import math
import re
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

import pymupdf

from backend.question_banks_cbse.figures import (
    Figure,
    cached_figures,
    image_bytes,
    is_searching,
    read_figures,
)
from backend.question_banks_cbse.formats import ALL_FORMAT_CODES, FORMATS, profile_for
from backend.question_banks_cbse.gemini_client import (
    GeneratorServiceError,
    LLMClient,
    LLMResult,
)
from backend.question_banks_cbse.prompt_builder import (
    ARRAY_BY_KIND,
    IMAGE_SYSTEM_PROMPT,
    IMAGE_VERIFY_RULES,
    OCR_PROMPT,
    SYSTEM_PROMPT,
    VERIFY_SYSTEM_PROMPT,
    build_user_prompt,
    build_verify_prompt,
    response_schema,
    verify_schema,
)
from backend.question_banks_cbse.quality import semantic_question_terms
from backend.question_banks_cbse.scope import is_overall_topic
from backend.question_banks_cbse.source_text import (
    SourceDocument,
    SourcePages,
    TopicContext,
    build_topic_context,
    read_pdf_pages,
    save_pages,
)
from backend.question_banks_cbse.validators import (
    evidence_in_source,
    is_duplicate,
    repeated_tag,
    repeats_an_answer,
    subtopic_is_full,
    theme_terms,
    validate_item,
)

logger = logging.getLogger(__name__)

CONTEXT_BASE_CHARS = 1500
MAX_BATCH_OUTPUT_TOKENS = 4000
OUTPUT_HEADROOM = 1.7
OCR_CHUNK_PAGES = 10
# Rough planning figures for a scanned page. Gemini counts a PDF page as about 258 input tokens.
OCR_INPUT_TOKENS_PER_PAGE = 258
OCR_OUTPUT_TOKENS_PER_PAGE = 600
CHARS_PER_TOKEN = 4
# Tested on real questions: a budget below about 256 tokens per question caught conceptual
# errors but missed arithmetic ones, and 256 caught both at about $0.0001 per question.
VERIFY_THINKING_PER_QUESTION = 256
VERIFY_THINKING_MIN = 1024
VERIFY_THINKING_MAX = 2560
# Calculations need the check to re-solve each item. A wrong Class 10 section-formula key
# (k = 1/5 for a segment that never meets the y-axis) passed at the standard budget.
NUMERICAL_THINKING_FACTOR = 2
NUMERICAL_SUBJECTS = {"maths", "physics", "chemistry"}
# Writing calculations: a little thinking lets the model solve before it writes, and small
# batches mean a question that still loops to the output cap costs only its batch.
# Seen in maths (Class 10 Coordinate Geometry); physics and chemistry keep the old setup.
SOLVE_FIRST_SUBJECTS = {"maths"}
NUMERICAL_AUTHOR_THINKING_PER_QUESTION = 400
# Gemini refuses a thinking budget between 1 and 511: a one-question retry asked for
# 400 and stopped the whole run.
MIN_THINKING_BUDGET = 512
NUMERICAL_MAX_BATCH_SIZE = 4
# Room for each verdict after the thinking: six fields and an 18-word reason are about 90
# tokens. At 45 the verdicts of long maths batches were cut off (4,736 of 4,756 tokens used).
# The quoted evidence adds about 50 more.
VERIFY_OUTPUT_PER_QUESTION = 170
VERIFY_OUTPUT_BASE = 500
# Treat a PDF as scanned only when most of it has no text. A text PDF with a few full-page
# pictures is left alone, as paying to transcribe those pages would add little.
SCANNED_SHARE = 0.5
# About how much source text one distinct question needs. Measured on a Grade 6 introduction
# chapter: 9,000 characters gave about 15 good questions, and asking for 33 gave many repeats.
CHARS_PER_DISTINCT_QUESTION = 600
MIN_RECOMMENDED_QUESTIONS = 5
# Long answers and case studies need several connected ideas. Class 10 Coordinate Geometry's
# 1,900-character Introduction gave 3 good short questions, but every 5-mark draft
# borrowed untaught material and was rejected.
LONG_FORMATS = ("LA_5", "LA_6", "LA_8", "CASE")
LONG_ANSWER_MIN_CHARS = 3000
# Assertion-Reason questions appear in CBSE board papers from Class 9.
ASSERTION_REASON_FROM_CLASS = 9
_ROMAN = {"VI": 6, "VII": 7, "VIII": 8, "IX": 9, "X": 10, "XI": 11, "XII": 12}
_DIFFICULTY_RANK = {"EASY": 0, "MEDIUM": 1, "HARD": 2}


@dataclass(frozen=True)
class EngineConfig:
    context_char_limit: int = 12000
    max_batch_size: int = 10
    # Rounds after the first, inside one click. Each round drafts spares (see _draft_counts),
    # so three rounds in all reach the requested count without the user regenerating.
    max_retries: int = 2
    ocr_max_pages: int = 60
    verify_answers: bool = True
    input_usd_per_million: float = 0.10
    cached_input_usd_per_million: float = 0.01
    output_usd_per_million: float = 0.40


@dataclass
class GenerationJob:
    class_name: str
    subject_name: str
    chapter_name: str
    topic_name: str
    difficulty: str
    counts: dict[str, int]
    documents: list[SourceDocument]
    existing_questions: list[str] = field(default_factory=list)
    # Questions already saved in this chapter. Each one uses up part of what the source
    # can still be asked about, so many of them leave little room for new questions.
    saved_count: int = 0
    # How many of each type are image-based, out of `counts`, not in addition to it.
    image_counts: dict[str, int] = field(default_factory=dict)


@dataclass
class Usage:
    input_tokens: int = 0
    cached_tokens: int = 0
    output_tokens: int = 0
    api_calls: int = 0

    def add(self, result: LLMResult) -> None:
        self.input_tokens += result.input_tokens
        self.cached_tokens += result.cached_tokens
        self.output_tokens += result.output_tokens
        self.api_calls += 1

    def cost_usd(self, config: EngineConfig) -> float:
        uncached = max(self.input_tokens - self.cached_tokens, 0)
        return (
            uncached * config.input_usd_per_million
            + self.cached_tokens * config.cached_input_usd_per_million
            + self.output_tokens * config.output_usd_per_million
        ) / 1_000_000


@dataclass
class GenerationOutcome:
    questions: list[dict[str, Any]]
    shortfall: dict[str, int]
    rejected: list[dict[str, str]]
    usage: Usage
    context: TopicContext
    answers_checked: bool
    difficulty_checked: bool
    source_total_chars: int
    warnings: list[str]
    # The part of `shortfall` that was to be image-based.
    image_shortfall: dict[str, int] = field(default_factory=dict)


@dataclass
class GenerationEstimate:
    input_tokens: int
    output_tokens: int
    api_calls: int
    cost_usd: float
    context: TopicContext
    source_total_chars: int
    ocr_pages: int
    figures_for_topic: int = 0


def ordered_counts(counts: dict[str, int]) -> dict[str, int]:
    return {code: counts[code] for code in ALL_FORMAT_CODES if counts.get(code, 0) > 0}


def context_char_budget(counts: dict[str, int], limit: int) -> int:
    wanted = sum(FORMATS[code].context_chars * count for code, count in counts.items())
    return min(CONTEXT_BASE_CHARS + wanted, limit)


def _context_budget(job: "GenerationJob", counts: dict[str, int], config: "EngineConfig") -> int:
    """Overall sends the whole chapter, up to the limit: the per-question budget was made for
    one topic, and on a whole chapter it cut every page down to an excerpt."""
    if is_overall_topic(job.topic_name):
        return config.context_char_limit
    return context_char_budget(counts, config.context_char_limit)


def plan_batches(counts: dict[str, int], max_batch_size: int) -> list[dict[str, int]]:
    """Group the request into as few calls as fit within safe output limits."""
    batches: list[dict[str, int]] = []
    current: dict[str, int] = {}
    questions = 0
    tokens = 0
    for code, count in ordered_counts(counts).items():
        cost = FORMATS[code].est_output_tokens
        for _ in range(count):
            if current and (questions >= max_batch_size or tokens + cost > MAX_BATCH_OUTPUT_TOKENS):
                batches.append(current)
                current, questions, tokens = {}, 0, 0
            current[code] = current.get(code, 0) + 1
            questions += 1
            tokens += cost
    if current:
        batches.append(current)
    return batches


SUBTOPIC_SHARE = 1 / 6
# Half as many again as needed in the first round, and twice as many in later rounds, which
# only ask for the types that were hard to get. About half the drafts on a short chapter fail
# the repeat and answer checks; asking for exactly the number needed left most runs short.
FIRST_ROUND_SPARE_SHARE = 0.5
LATER_ROUND_SPARE_SHARE = 1.0


def _draft_counts(remaining: dict[str, int], attempt: int) -> dict[str, int]:
    """How many of each type to draft this round: what is still needed plus spares.

    Spares that pass every check after the count is reached are dropped, never returned."""
    share = FIRST_ROUND_SPARE_SHARE if attempt == 0 else LATER_ROUND_SPARE_SHARE
    return {
        code: count + max(1, math.ceil(count * share))
        for code, count in ordered_counts(remaining).items()
    }


def _batch_output_tokens(batch: dict[str, int]) -> int:
    return sum(FORMATS[code].est_output_tokens * count for code, count in batch.items())


def _batch_size(profile: Any, config: "EngineConfig") -> int:
    if profile.key in SOLVE_FIRST_SUBJECTS:
        return min(config.max_batch_size, NUMERICAL_MAX_BATCH_SIZE)
    return config.max_batch_size


def _author_thinking(profile: Any, batch: dict[str, int]) -> int:
    if profile.key not in SOLVE_FIRST_SUBJECTS:
        return 0
    return max(MIN_THINKING_BUDGET, NUMERICAL_AUTHOR_THINKING_PER_QUESTION * sum(batch.values()))


def _max_output_tokens(batch: dict[str, int]) -> int:
    return int(_batch_output_tokens(batch) * OUTPUT_HEADROOM) + 300


_TYPE_BY_ARRAY = {
    ARRAY_BY_KIND["objective"]: "MCQ",
    ARRAY_BY_KIND["assertion"]: "AR",
    ARRAY_BY_KIND["case"]: "CASE",
}
_ARRAY_START = re.compile(rf'"({"|".join(ARRAY_BY_KIND.values())})"\s*:\s*\[')


def _tag_item(item: Any, array: str) -> Any:
    """Record each item's format. Written answers name their own; the others follow the array."""
    if isinstance(item, dict) and array in _TYPE_BY_ARRAY:
        return item | {"type": _TYPE_BY_ARRAY[array]}
    return item


# The model writes LaTeX with one backslash inside JSON strings, and JSON reads "\t", "\b",
# "\f", "\n" and "\r" as control characters: "$1.6\times10^{-19}$" arrived as a TAB followed by
# "imes", and showed as "1.6imes10⁻¹⁹". Those characters are put back as the backslash and
# letter they came from. Inside $...$ every one of them is such a mistake; outside it, only
# where a LaTeX command name follows.
_CONTROL_TO_LETTER = {"\t": "t", "\b": "b", "\f": "f", "\n": "n", "\r": "r"}
_MATH_SPAN = re.compile(r"\$[^$]*\$|\\\(.*?\\\)", re.DOTALL)
_BROKEN_COMMAND = re.compile(
    r"\t(?=(?:imes|heta|ext\{|riangle|herefore)(?![a-z]))"
    r"|\x08(?=(?:eta|egin\{|oldsymbol|inom|ullet|ecause)(?![a-z]))"
    r"|\x0c(?=rac\{)"
    r"|\n(?=(?:abla|eq)(?![a-z]))"
    r"|\r(?=(?:ightarrow|ho)(?![a-z]))"
)
_CONTROL_LEFT = re.compile(r"[\b\f]")


def _repair_text(text: str) -> str:
    if not any(char in text for char in _CONTROL_TO_LETTER):
        return text
    text = _MATH_SPAN.sub(
        lambda span: "".join(
            "\\" + _CONTROL_TO_LETTER[char] if char in _CONTROL_TO_LETTER else char
            for char in span.group()
        ),
        text,
    )
    text = _BROKEN_COMMAND.sub(lambda match: "\\" + _CONTROL_TO_LETTER[match.group()], text)
    # A backspace or form feed never belongs in a question.
    return _CONTROL_LEFT.sub("", text)


def repair_latex_escapes(value: Any) -> Any:
    """Every string in a parsed item, with LaTeX commands that JSON turned into control
    characters put back."""
    if isinstance(value, str):
        return _repair_text(value)
    if isinstance(value, list):
        return [repair_latex_escapes(item) for item in value]
    if isinstance(value, dict):
        return {key: repair_latex_escapes(item) for key, item in value.items()}
    return value


def parse_items(text: str) -> list[Any]:
    """Read the model's JSON. If the output was cut off, keep the questions that are complete."""
    cleaned = text.strip().removeprefix("```json").removeprefix("```").removesuffix("```").strip()
    try:
        data = json.loads(cleaned)
    except ValueError:
        return [repair_latex_escapes(item) for item in _salvage_items(cleaned)]
    if not isinstance(data, dict):
        return []
    return [
        repair_latex_escapes(_tag_item(item, array))
        for array, values in data.items()
        if isinstance(values, list)
        for item in values
    ]


def _salvage_items(text: str) -> list[Any]:
    decoder = json.JSONDecoder()
    items: list[Any] = []
    for match in _ARRAY_START.finditer(text):
        position = match.end()
        while position < len(text):
            while position < len(text) and text[position] in " \r\n\t,":
                position += 1
            if position >= len(text) or text[position] == "]":
                break
            try:
                item, position = decoder.raw_decode(text, position)
            except ValueError:
                return items
            items.append(_tag_item(item, match.group(1)))
    return items


def _verify_payload(number: int, question: dict[str, Any]) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "id": number,
        "type": question["question_type"],
        "question": question["question_text"],
    }
    if question.get("options"):
        payload["options"] = question["options"]
    if question.get("explanation"):
        payload["explanation"] = question["explanation"]
    if question.get("marking_scheme"):
        payload["marking_scheme"] = question["marking_scheme"]
    payload["marks"] = question["marks"]
    if question.get("sub_parts"):
        payload["parts"] = [
            {
                "text": part["text"],
                "options": part.get("options"),
                "answer": part["answer"],
            }
            for part in question["sub_parts"]
        ]
    else:
        payload["answer"] = question["answer"]
    return payload


def _verify_thinking_budget(count: int, *, numerical: bool = False) -> int:
    factor = NUMERICAL_THINKING_FACTOR if numerical else 1
    budget = max(VERIFY_THINKING_PER_QUESTION * count, VERIFY_THINKING_MIN)
    return min(budget * factor, VERIFY_THINKING_MAX * factor)


async def _check_answers(
    questions: list[dict[str, Any]],
    source_text: str,
    llm: LLMClient,
    usage: Usage,
    *,
    class_name: str,
    requested_difficulty: str,
    existing_questions: list[str],
    numerical: bool = False,
    needs_evidence: bool = True,
    figures: dict[str, bytes] | None = None,
) -> tuple[dict[int, str], dict[int, str], set[int]]:
    """Check answers, source support, grade fit, difficulty and conceptual repetition.

    `figures` (id to PNG) is given for image-based questions: the check sees each figure too.

    Returns the failures by item, the difficulty the check measured for each item, and the
    items whose only fault is being one level easier than requested.
    """
    budget = _verify_thinking_budget(len(questions), numerical=numerical or bool(figures))
    payloads = [_verify_payload(index, item) for index, item in enumerate(questions)]
    images: list[tuple[str, bytes]] = []
    if figures:
        for payload, item in zip(payloads, questions, strict=True):
            payload["figure"] = item.get("_figure")
        used = dict.fromkeys(item.get("_figure") for item in questions)
        images = [(name, figures[name]) for name in used if name in figures]
    prompt = build_verify_prompt(
        source_text,
        payloads,
        class_name=class_name,
        requested_difficulty=requested_difficulty,
        existing_questions=existing_questions,
    )
    output_cap = budget + VERIFY_OUTPUT_BASE + VERIFY_OUTPUT_PER_QUESTION * len(questions)
    if figures:
        # Looking at figures, the check thought past its budget and its verdicts were cut off
        # twice running (chemistry, 26 Nov 2026). Only tokens written are billed.
        output_cap += budget
    rows: list[Any] = []
    # A reply cut off by the output cap used to count as a pass, so a whole batch could
    # reach the bank unchecked. Now it is read as far as it goes and asked again once.
    for _ in range(VERIFY_ATTEMPTS):
        result = await llm.generate(
            system=VERIFY_SYSTEM_PROMPT + (IMAGE_VERIFY_RULES if figures else ""),
            prompt=prompt,
            schema=verify_schema(len(questions), figures=bool(figures)),
            max_output_tokens=output_cap,
            temperature=0.0,
            thinking_budget=budget,
            images=images or None,
        )
        usage.add(result)
        rows = _verify_rows(result.text)
        if {row["id"] for row in rows} >= set(range(len(questions))):
            break
        logger.warning("The answer check reply was incomplete; asking again")
        output_cap = int(output_cap * 1.5)
    difficulty_rank = _DIFFICULTY_RANK
    requested = requested_difficulty.upper()
    failures: dict[int, str] = {}
    measured: dict[int, str] = {}
    one_level_below: set[int] = set()
    for row in rows:
        if not isinstance(row, dict) or not isinstance(row.get("id"), int):
            continue
        index = int(row["id"])
        reasons = []
        if row.get("ok") is False:
            reasons.append(str(row.get("reason") or "the check found a problem"))
        if row.get("source_supported") is False:
            reasons.append("it uses facts not supported by the source")
        # The check must point at the words an answer rests on; a verdict alone passed heat
        # conduction in a chapter that never teaches it. Calculations have no such sentence.
        elif (
            needs_evidence
            and "evidence" in row
            and not evidence_in_source(str(row["evidence"] or ""), source_text)
        ):
            reasons.append("no words in the source support its answer")
        if figures and row.get("needs_figure") is False:
            reasons.append("it can be answered without its figure")
        if row.get("grade_appropriate") is False:
            reasons.append(f"it is not appropriate for Class {class_name}")
        actual = str(row.get("actual_difficulty") or "").upper()
        if actual in difficulty_rank:
            measured[index] = actual
        level_reason = None
        if actual in difficulty_rank and difficulty_rank[actual] < difficulty_rank[requested]:
            level_reason = f"difficulty QC classified it as {actual}"
            reasons.append(level_reason)
        question_type = questions[index]["question_type"] if 0 <= index < len(questions) else ""
        if question_type in {"MCQ", "AR", "CASE"} and row.get("distractors_plausible") is False:
            reasons.append("its distractors are not plausible")
        if reasons:
            failures[index] = "; ".join(dict.fromkeys(reasons))
        if (
            reasons == [level_reason]
            and difficulty_rank[requested] - difficulty_rank.get(actual, -9) == 1
        ):
            one_level_below.add(index)
    checked = {row["id"] for row in rows}
    for index in range(len(questions)):
        if index not in checked:
            failures[index] = "the answer check could not be completed for it"
            one_level_below.discard(index)
    return failures, measured, one_level_below


VERIFY_ATTEMPTS = 2
_VERIFY_ROW = re.compile(r'\{[^{}]*"id"\s*:\s*\d+[^{}]*\}')


def _verify_rows(text: str) -> list[dict[str, Any]]:
    """Read the check's verdicts, keeping every complete one from a cut-off reply."""
    try:
        rows = json.loads(text).get("results", [])
    except (ValueError, AttributeError):
        rows = []
        for match in _VERIFY_ROW.finditer(text or ""):
            try:
                rows.append(json.loads(match.group()))
            except ValueError:
                continue
    return [row for row in rows if isinstance(row, dict) and isinstance(row.get("id"), int)]


def _class_number(class_name: str) -> int | None:
    text = class_name.strip().upper().removeprefix("CLASS").strip()
    digits = re.match(r"\d+", text)
    if digits:
        return int(digits.group())
    return _ROMAN.get(text)


def recommended_question_count(source_chars: int) -> int:
    return max(MIN_RECOMMENDED_QUESTIONS, source_chars // CHARS_PER_DISTINCT_QUESTION)


def request_warnings(job: GenerationJob, context: TopicContext) -> list[str]:
    """Problems with the request itself, shown before anything is spent."""
    warnings = []
    wanted = sum(ordered_counts(job.counts).values())
    if context.text:
        enough = recommended_question_count(len(context.text))
        if wanted > enough:
            warnings.append(
                f"This source has about {len(context.text):,} characters of text, enough for "
                f"about {enough} distinct questions. Asking for {wanted} is likely to give "
                "repeats or fewer questions than requested. Ask for fewer, or add another source."
            )
        long_formats = [code for code in LONG_FORMATS if job.counts.get(code)]
        if long_formats and len(context.text) < LONG_ANSWER_MIN_CHARS:
            names = ", ".join(FORMATS[code].label for code in long_formats)
            warnings.append(
                f"This topic has only about {len(context.text):,} characters of text, too little "
                f"for {names} questions: they need more taught material than it has, so the "
                "check is likely to reject them. Ask for MCQ and short answers here, or choose a "
                "longer topic for the long answers."
            )
        room = recommended_question_count(len(context.text)) - job.saved_count
        if job.saved_count and wanted > room:
            warnings.append(
                f"This chapter already has {job.saved_count} saved questions, and they use up "
                f"{'all' if room <= 0 else 'most'} of what this source can be asked about, so "
                "new questions are often rejected as repeats of them. For a fresh sample set, "
                'untick "Avoid questions already saved".'
            )
    number = _class_number(job.class_name)
    if job.counts.get("AR") and number is not None and number < ASSERTION_REASON_FROM_CLASS:
        warnings.append(
            f"Assertion-Reason questions appear in CBSE papers from Class "
            f"{ASSERTION_REASON_FROM_CLASS}. Check that the school uses them for Class "
            f"{job.class_name}."
        )
    return warnings


_LIST_OPTION = re.compile(
    r"\b(?:all|none|both|neither) of (?:the|these)\b|\bboth\b.+\band\b", re.IGNORECASE
)


def balance_answer_positions(questions: list[dict[str, Any]]) -> None:
    """Spread MCQ answers across A to D. Models put most correct answers in A or B."""
    position = 0
    for question in questions:
        options = question.get("options")
        if question.get("question_type") != "MCQ" or not options or len(options) != 4:
            continue
        # Options that refer to other options only make sense in their written order.
        if any(_LIST_OPTION.search(option) for option in options):
            continue
        answer = question["answer"]
        if answer not in options:
            continue
        others = [option for option in options if option != answer]
        others.insert(position % 4, answer)
        question["options"] = others
        position += 1


def _answer_key_warnings(questions: list[dict[str, Any]]) -> list[str]:
    keys = [item["answer"] for item in questions if item.get("question_type") == "AR"]
    if len(keys) >= 3 and len(set(keys)) == 1:
        return [
            f"All {len(keys)} Assertion-Reason questions have the same answer. Students could "
            "guess the pattern; replace one or two before using them together."
        ]
    return []


REJECTION_NOTES_MAX = 6


def _rejection_notes(rejected: list[dict[str, str]]) -> list[str]:
    """The distinct reasons earlier drafts failed, newest first, so a retry can avoid them."""
    notes: list[str] = []
    for item in reversed(rejected):
        reason = item["reason"].removeprefix("it failed answer check/difficulty QC: ")
        note = f"{item['type']}: {reason}"
        if note not in notes:
            notes.append(note)
        if len(notes) == REJECTION_NOTES_MAX:
            break
    return notes


def _coverage_focuses(context: TopicContext, count: int) -> list[list[str] | None]:
    if count <= 0:
        return []
    if context.scope != "whole_pdf" or not context.coverage_units:
        return [None] * count
    return [context.coverage_units[index::count] for index in range(count)]


# Every Assertion-Reason item carries these labels. Left in, they make any two items that
# share one more word look like repeats.
_AR_LABELS = re.compile(r"\b(?:assertion|reason)\s*\(\s*[ar]\s*\)\s*:?", re.IGNORECASE)


def _question_similarity_text(question: dict[str, Any]) -> str:
    parts = [question.get("question_text", "")]
    parts.extend(part.get("text", "") for part in question.get("sub_parts") or [])
    return _AR_LABELS.sub(" ", " ".join(str(part) for part in parts if part)).strip()


def _is_scanned(source_pages: SourcePages) -> bool:
    return (
        source_pages.page_count > 0
        and len(source_pages.image_pages) / source_pages.page_count > SCANNED_SHARE
    )


def _pending_ocr_pages(source_pages: SourcePages, ocr_max_pages: int) -> list[int]:
    return source_pages.image_pages[:ocr_max_pages] if _is_scanned(source_pages) else []


def _pdf_subset(path: Path, indexes: list[int]) -> bytes:
    with pymupdf.open(path) as source, pymupdf.open() as subset:
        for index in indexes:
            subset.insert_pdf(source, from_page=index, to_page=index)
        return subset.tobytes(garbage=3, deflate=True)


def _split_transcript(text: str, expected: int) -> list[str]:
    pieces = re.split(r"^\s*=+\s*PAGE\s*\d+\s*=+\s*$", text, flags=re.IGNORECASE | re.MULTILINE)
    pages = [piece.strip() for piece in pieces[1:]]
    if len(pages) < expected:
        pages += [""] * (expected - len(pages))
    return pages[:expected]


async def _transcribe_scanned_pages(
    document: SourceDocument,
    source_pages: SourcePages,
    llm: LLMClient,
    config: EngineConfig,
    usage: Usage,
    warnings: list[str],
) -> SourcePages:
    pending = _pending_ocr_pages(source_pages, config.ocr_max_pages)
    if not pending:
        return source_pages
    skipped = len(source_pages.image_pages) - len(pending)
    if skipped:
        warnings.append(
            f"{document.file_name} is scanned: only its first {len(pending)} scanned pages were "
            f"read, {skipped} were skipped. Raise CBSE_OCR_MAX_PAGES to read more."
        )

    for start in range(0, len(pending), OCR_CHUNK_PAGES):
        chunk = pending[start : start + OCR_CHUNK_PAGES]
        pdf_bytes = await asyncio.to_thread(_pdf_subset, document.path, chunk)
        result = await llm.generate(
            prompt=OCR_PROMPT.format(count=len(chunk)),
            max_output_tokens=OCR_CHUNK_PAGES * 1500,
            temperature=0.0,
            pdf_bytes=pdf_bytes,
        )
        usage.add(result)
        for index, text in zip(chunk, _split_transcript(result.text, len(chunk)), strict=True):
            if text:
                source_pages.pages[index] = text
        source_pages.image_pages = [
            index for index in source_pages.image_pages if not source_pages.pages[index]
        ]
        # Saved after every chunk, so that work already paid for survives a later failure.
        save_pages(document.sha256, source_pages)
    return source_pages


def _gather_pages(documents: list[SourceDocument]) -> dict[int | str, SourcePages]:
    return {document.source_id: read_pdf_pages(document) for document in documents}


def _total_chars(pages_by_document: dict[int | str, SourcePages]) -> int:
    return sum(len(text) for pages in pages_by_document.values() for text in pages.pages)


# --- Figures for image-based questions ------------------------------------------------------

# Figures sent with one call. Each costs about 258 input tokens per 768-pixel tile.
MAX_FIGURES_PER_CALL = 6
IMAGE_MAX_BATCH_SIZE = 5
# Reading a circuit or a graph correctly needs a little thinking, in every subject.
IMAGE_AUTHOR_THINKING_PER_QUESTION = 300


def topic_figures(
    documents: list[SourceDocument], context: TopicContext, *, wait: bool = True
) -> list[Figure]:
    """The figures on the pages the questions come from: the topic's pages, or every page
    for the whole chapter. With wait=False, a PDF not searched yet counts as having none."""
    pages: dict[int | str, set[int]] = {}
    for source_id, index in context.page_refs:
        pages.setdefault(source_id, set()).add(index)
    found: list[Figure] = []
    for document in documents:
        indexes = pages.get(document.source_id)
        if not indexes:
            continue
        figures = read_figures(document) if wait else (cached_figures(document) or [])
        # A topic found by its heading runs over a range of pages, and a page that is all
        # figure has too little text to be listed itself.
        if context.scope == "topic_section":
            indexes = set(range(min(indexes), max(indexes) + 2))
        found.extend(figure for figure in figures if figure.page - 1 in indexes)
    return found


def _figure_ref(figure: Figure) -> dict[str, Any]:
    """How a question records its figure, in the shape the question bank stores."""
    return {
        "sha256": figure.sha256,
        "width": figure.width,
        "height": figure.height,
        "figure_label": figure.label,
        "caption": figure.caption or None,
        "source_id": figure.source_id if isinstance(figure.source_id, int) else None,
        "page_no": figure.page,
    }


def _pick_figures(
    run_figures: dict[str, Figure], used: dict[str, int], batch_number: int
) -> list[str]:
    """The least-used figures for the next call, starting at a different one each batch, so
    that a run spreads its questions across the chapter's figures."""
    names = list(run_figures)
    start = (batch_number * MAX_FIGURES_PER_CALL) % len(names)
    rotated = names[start:] + names[:start]
    rotated.sort(key=lambda name: used.get(name, 0))
    chosen = rotated[:MAX_FIGURES_PER_CALL]
    return sorted(chosen, key=names.index)


def _image_tokens(figures: list[Figure]) -> int:
    """Input tokens for one call's figures, taking the largest ones a call could carry."""
    sizes = sorted((figure.input_tokens for figure in figures), reverse=True)
    return sum(sizes[:MAX_FIGURES_PER_CALL])


def split_images(
    plan: dict[str, dict[str, int]], image_counts: dict[str, int]
) -> dict[str, dict[str, int]]:
    """Share each type's image-based questions across the levels in proportion to how many
    questions of that type each level has. A level never gets more than it has of a type."""
    result: dict[str, dict[str, int]] = {level: {} for level in plan}
    for code, wanted in ordered_counts(image_counts).items():
        weights = {level: float(counts.get(code, 0)) for level, counts in plan.items()}
        shares = _largest_remainder(min(wanted, int(sum(weights.values()))), weights)
        for level, count in shares.items():
            if count:
                result[level][code] = count
    return result


def estimate_generation(job: GenerationJob, config: EngineConfig) -> GenerationEstimate:
    """Work out what a run should cost without calling the model."""
    counts = ordered_counts(job.counts)
    profile = profile_for(job.subject_name)
    pages_by_document = _gather_pages(job.documents)
    ocr_pages = sum(
        len(_pending_ocr_pages(pages, config.ocr_max_pages)) for pages in pages_by_document.values()
    )
    budget = _context_budget(job, counts, config)
    context = build_topic_context(
        job.documents, pages_by_document, job.chapter_name, job.topic_name, budget
    )
    # A scanned PDF has no text to locate yet, so assume the budget would be used in full.
    source_text = context.text or "x" * (budget if ocr_pages else 0)

    input_tokens = 0
    output_tokens = 0
    batches = plan_batches(_draft_counts(counts, 0), _batch_size(profile, config))
    focuses = _coverage_focuses(context, len(batches))
    for batch, coverage_focus in zip(batches, focuses, strict=True):
        prompt = build_user_prompt(
            class_name=job.class_name,
            subject_name=job.subject_name,
            chapter_name=job.chapter_name,
            topic_name=job.topic_name,
            difficulty=job.difficulty,
            profile=profile,
            source_text=source_text,
            batch=batch,
            avoid=job.existing_questions,
            coverage_focus=coverage_focus,
        )
        input_tokens += (len(SYSTEM_PROMPT) + len(prompt)) // CHARS_PER_TOKEN
        output_tokens += _batch_output_tokens(batch) + _author_thinking(profile, batch)
    input_tokens += ocr_pages * OCR_INPUT_TOKENS_PER_PAGE
    output_tokens += ocr_pages * OCR_OUTPUT_TOKENS_PER_PAGE

    verify_calls = 0
    if config.verify_answers:
        for batch in batches:
            count = sum(batch.values())
            verify_calls += 1
            # An item's text plus its answer is about as long as the output that produced it.
            input_tokens += (
                len(VERIFY_SYSTEM_PROMPT) + len(source_text)
            ) // CHARS_PER_TOKEN + _batch_output_tokens(batch)
            output_tokens += (
                VERIFY_OUTPUT_PER_QUESTION * count + VERIFY_THINKING_PER_QUESTION * count
            )

    # Image-based questions are written in their own calls, each carrying its figures, and
    # checked in calls that carry them again.
    image_total = sum(ordered_counts(job.image_counts).values())
    figures: list[Figure] = []
    image_calls = 0
    image_warnings: list[str] = []
    if image_total:
        figures = topic_figures(job.documents, context, wait=False)
        image_batches = plan_batches(
            _draft_counts(ordered_counts(job.image_counts), 0),
            min(config.max_batch_size, IMAGE_MAX_BATCH_SIZE),
        )
        image_calls = 2 * len(image_batches)
        input_tokens += 2 * len(image_batches) * _image_tokens(figures)
        output_tokens += sum(
            IMAGE_AUTHOR_THINKING_PER_QUESTION * sum(batch.values()) for batch in image_batches
        )
        if any(is_searching(document) for document in job.documents):
            image_warnings.append(
                "The chapter's PDF is still being searched for figures. Wait a few seconds and "
                "the count of figures will appear."
            )
        elif not figures:
            image_warnings.append(
                "No captioned figures were found on this topic's pages, so image-based questions "
                "cannot be written for it. Choose Overall, or another topic with figures."
            )

    planned = Usage(input_tokens=input_tokens, output_tokens=output_tokens)
    ocr_calls = (ocr_pages + OCR_CHUNK_PAGES - 1) // OCR_CHUNK_PAGES
    if ocr_pages:
        context.warnings = [
            f"{ocr_pages} scanned pages will be transcribed once, on the first run. After that "
            "the text is reused for free."
        ]
    context.warnings = list(context.warnings) + request_warnings(job, context) + image_warnings
    return GenerationEstimate(
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        api_calls=len(batches) + ocr_calls + verify_calls + image_calls,
        cost_usd=planned.cost_usd(config),
        context=context,
        source_total_chars=_total_chars(pages_by_document),
        ocr_pages=ocr_pages,
        figures_for_topic=len(figures),
    )


def _requested_code(raw: Any, batch: dict[str, int]) -> str | None:
    if isinstance(raw, dict):
        code = str(raw.get("type") or "").strip().upper().replace(" ", "_").replace("-", "_")
        if code in batch:
            return code
    # A single-format batch cannot be ambiguous, whatever label the model used.
    return next(iter(batch)) if len(batch) == 1 else None


def _combine(
    outcomes: list[GenerationOutcome], image_shortfall: dict[str, int]
) -> GenerationOutcome:
    """One outcome from the text-only and image-based parts of a request."""
    usage = Usage()
    shortfall: dict[str, int] = {}
    for outcome in outcomes:
        usage.input_tokens += outcome.usage.input_tokens
        usage.cached_tokens += outcome.usage.cached_tokens
        usage.output_tokens += outcome.usage.output_tokens
        usage.api_calls += outcome.usage.api_calls
        for code, count in outcome.shortfall.items():
            shortfall[code] = shortfall.get(code, 0) + count
    questions = [question for outcome in outcomes for question in outcome.questions]
    questions.sort(key=lambda item: ALL_FORMAT_CODES.index(item["question_type"]))
    checked = [outcome for outcome in outcomes if outcome.questions]
    return GenerationOutcome(
        questions=questions,
        shortfall=ordered_counts(shortfall),
        rejected=[item for outcome in outcomes for item in outcome.rejected],
        usage=usage,
        context=outcomes[0].context,
        answers_checked=bool(checked) and all(outcome.answers_checked for outcome in checked),
        difficulty_checked=bool(checked) and all(outcome.difficulty_checked for outcome in checked),
        source_total_chars=outcomes[0].source_total_chars,
        warnings=list(
            dict.fromkeys(warning for outcome in outcomes for warning in outcome.warnings)
        ),
        image_shortfall=ordered_counts(image_shortfall),
    )


async def generate_questions(
    job: GenerationJob,
    llm: LLMClient,
    config: EngineConfig,
) -> GenerationOutcome:
    """Write the questions of one level. Image-based ones go through their own pipeline: their
    calls carry the chapter's figures, and they are checked against those figures."""
    image_counts = ordered_counts(
        {code: min(count, job.counts.get(code, 0)) for code, count in job.image_counts.items()}
    )
    if not image_counts:
        return await _generate_set(job, llm, config)
    text_counts = ordered_counts(
        {code: count - image_counts.get(code, 0) for code, count in job.counts.items()}
    )
    outcomes: list[GenerationOutcome] = []
    failure: GeneratorServiceError | None = None
    existing = list(job.existing_questions)
    if text_counts:
        try:
            text = await _generate_set(
                replace(job, counts=text_counts, image_counts={}), llm, config
            )
        except GeneratorServiceError as exc:
            failure = exc
        else:
            outcomes.append(text)
            existing += [_question_similarity_text(item) for item in text.questions]
    image_job = replace(job, counts=image_counts, image_counts={}, existing_questions=existing)
    try:
        images = await _generate_set(image_job, llm, config, with_figures=True)
    except GeneratorServiceError as exc:
        if not outcomes:
            raise
        outcomes[0].warnings.append(f"The image-based questions failed: {exc}")
        outcomes[0].shortfall = ordered_counts(
            {
                code: outcomes[0].shortfall.get(code, 0) + image_counts.get(code, 0)
                for code in set(outcomes[0].shortfall) | set(image_counts)
            }
        )
        return _combine(outcomes, image_counts)
    outcomes.append(images)
    image_missing = dict(images.shortfall)
    if failure:
        images.warnings.append(f"The questions without images failed: {failure}")
        images.shortfall = ordered_counts(
            {
                code: images.shortfall.get(code, 0) + text_counts.get(code, 0)
                for code in set(images.shortfall) | set(text_counts)
            }
        )
    return _combine(outcomes, image_missing)


async def _generate_set(
    job: GenerationJob,
    llm: LLMClient,
    config: EngineConfig,
    *,
    with_figures: bool = False,
) -> GenerationOutcome:
    counts = ordered_counts(job.counts)
    if not counts:
        raise GeneratorServiceError("Choose at least one question type.")
    profile = profile_for(job.subject_name)
    usage = Usage()
    warnings: list[str] = []

    pages_by_document = await asyncio.to_thread(_gather_pages, job.documents)
    for document in job.documents:
        pages_by_document[document.source_id] = await _transcribe_scanned_pages(
            document, pages_by_document[document.source_id], llm, config, usage, warnings
        )

    budget = _context_budget(job, counts, config)
    context = await asyncio.to_thread(
        build_topic_context,
        job.documents,
        pages_by_document,
        job.chapter_name,
        job.topic_name,
        budget,
    )
    warnings.extend(context.warnings)
    if not with_figures:  # the text-only part of the same request has already said them
        warnings.extend(request_warnings(job, context))
    if not context.text:
        raise GeneratorServiceError(
            "No readable text was found in this chapter's source PDFs. Upload a clearer copy."
        )

    # Image-based questions: the figures on the topic's pages, named F1, F2... for the model.
    run_figures: dict[str, Figure] = {}
    pngs: dict[str, bytes] = {}
    figure_cap = 0
    if with_figures:
        for figure in await asyncio.to_thread(topic_figures, job.documents, context):
            png = image_bytes(figure.sha256)
            if png:
                name = f"F{len(run_figures) + 1}"
                run_figures[name], pngs[name] = figure, png
        if not run_figures:
            return GenerationOutcome(
                questions=[],
                shortfall=counts,
                rejected=[],
                usage=usage,
                context=context,
                answers_checked=False,
                difficulty_checked=False,
                source_total_chars=_total_chars(pages_by_document),
                warnings=[
                    "No captioned figures were found on this topic's pages, so the image-based "
                    "questions were not written. Choose Overall, or another topic with figures."
                ],
                image_shortfall=counts,
            )
        # Each figure carries an equal share of the questions, so a set uses many figures.
        figure_cap = max(1, math.ceil(sum(counts.values()) / len(run_figures)))

    accepted: list[dict[str, Any]] = []
    rejected: list[dict[str, str]] = []
    # Correct questions one level easier than asked. Used only for gaps left after the retries,
    # labelled with their real level: a Hard request on a short topic used to return nothing.
    reserve: list[dict[str, Any]] = []
    remaining = dict(counts)
    seen = list(job.existing_questions)
    themes = theme_terms(context.text)
    if with_figures:
        # Questions on figures share the figures' own words ("circuit", "resistor"): those
        # say which figure was used, not that two questions test the same thing.
        themes = themes | {
            term
            for figure in run_figures.values()
            for term in semantic_question_terms(f"{figure.caption}")
        }
    numerical = profile.key in NUMERICAL_SUBJECTS
    # For a whole chapter, about a sixth of the questions for each part of it.
    spread_cap = 0
    if is_overall_topic(job.topic_name) and not numerical and not with_figures:
        spread_cap = max(1, math.ceil(sum(counts.values()) * SUBTOPIC_SHARE))
    batch_number = 0

    # On a paid-for failure part-way through, return what was already generated.
    failure: GeneratorServiceError | None = None
    answers_checked = config.verify_answers
    difficulty_checked = config.verify_answers
    for attempt in range(config.max_retries + 1):
        if not remaining:
            break
        drafted: list[dict[str, Any]] = []
        batch_size = _batch_size(profile, config)
        if with_figures:
            batch_size = min(batch_size, IMAGE_MAX_BATCH_SIZE)
        batches = plan_batches(_draft_counts(remaining, attempt), batch_size)
        focuses = (
            [None] * len(batches) if with_figures else _coverage_focuses(context, len(batches))
        )
        for batch, coverage_focus in zip(batches, focuses, strict=True):
            figure_names: list[str] = []
            if with_figures:
                used: dict[str, int] = {}
                for item in accepted + reserve + drafted:
                    used[item["_figure"]] = used.get(item["_figure"], 0) + 1
                figure_names = _pick_figures(run_figures, used, batch_number)
                batch_number += 1
            prompt = build_user_prompt(
                class_name=job.class_name,
                subject_name=job.subject_name,
                chapter_name=job.chapter_name,
                topic_name=job.topic_name,
                difficulty=job.difficulty,
                profile=profile,
                source_text=context.text,
                batch=batch,
                avoid=seen,
                coverage_focus=coverage_focus,
                rejection_notes=_rejection_notes(rejected),
                figures=[
                    {
                        "id": name,
                        "label": run_figures[name].label,
                        "caption": run_figures[name].caption,
                    }
                    for name in figure_names
                ]
                or None,
            )
            thinking = _author_thinking(profile, batch)
            if with_figures:
                thinking = max(
                    thinking,
                    MIN_THINKING_BUDGET,
                    IMAGE_AUTHOR_THINKING_PER_QUESTION * sum(batch.values()),
                )
            try:
                result = await llm.generate(
                    system=IMAGE_SYSTEM_PROMPT if with_figures else SYSTEM_PROMPT,
                    prompt=prompt,
                    schema=response_schema(batch, figure_names or None),
                    # Only tokens written are billed, so generous room after thinking is free.
                    max_output_tokens=_max_output_tokens(batch) + 2 * thinking,
                    # A little more variety on a retry avoids the same rejected item.
                    temperature=0.4 + 0.2 * attempt,
                    thinking_budget=thinking,
                    images=[(name, pngs[name]) for name in figure_names] or None,
                )
            except GeneratorServiceError as exc:
                failure = exc
                break
            usage.add(result)
            if result.finish_reason == "MAX_TOKENS":
                logger.info("Output hit the token cap; keeping the complete questions")

            taken = dict(batch)
            for raw in parse_items(result.text):
                code = _requested_code(raw, taken)
                if code is None or taken.get(code, 0) <= 0:
                    continue
                outcome = validate_item(
                    raw,
                    code,
                    job.difficulty,
                    profile,
                    figure_ids=set(figure_names) if with_figures else None,
                )
                if outcome.question is None:
                    rejected.append({"type": code, "reason": str(outcome.reason)})
                    continue
                similarity_text = _question_similarity_text(outcome.question)
                if is_duplicate(similarity_text, seen, ignore=themes):
                    rejected.append(
                        {"type": code, "reason": "it repeats an existing concept or scenario"}
                    )
                    continue
                repeat = repeated_tag(outcome.question, accepted + reserve + drafted)
                pool = accepted + reserve + drafted
                if not repeat and not numerical and repeats_an_answer(outcome.question, pool):
                    repeat = "its answer repeats the answer of another question"
                # Reaching the count matters more than spread, so the last round is exempt.
                if not repeat and spread_cap and attempt < config.max_retries:
                    if subtopic_is_full(outcome.question, pool, spread_cap):
                        repeat = "too many questions already use this part of the chapter"
                if not repeat and with_figures and attempt < config.max_retries:
                    figure = outcome.question["_figure"]
                    if sum(1 for item in pool if item.get("_figure") == figure) >= figure_cap:
                        repeat = "its figure already has its share of the questions"
                if repeat:
                    rejected.append({"type": code, "reason": repeat})
                    continue
                drafted.append(outcome.question)
                seen.append(similarity_text)
                taken[code] -= 1

        failed_checks: dict[int, str] = {}
        measured: dict[int, str] = {}
        below_level: set[int] = set()
        if drafted and config.verify_answers:
            # A check that cannot run must not throw away questions already paid for.
            try:
                failed_checks, measured, below_level = await _check_answers(
                    drafted,
                    context.text,
                    llm,
                    usage,
                    class_name=job.class_name,
                    requested_difficulty=job.difficulty,
                    existing_questions=(
                        job.existing_questions
                        + [_question_similarity_text(item) for item in accepted]
                    ),
                    numerical=numerical,
                    # Inference and grammar in English rest on no single sentence either, and
                    # an image question rests on its figure.
                    needs_evidence=not numerical and profile.key != "english" and not with_figures,
                    figures=pngs if with_figures else None,
                )
            except GeneratorServiceError as exc:
                answers_checked = False
                difficulty_checked = False
                warnings.append(f"The answer and difficulty QC could not run: {exc}")
        for index in failed_checks:
            if index in below_level:
                continue  # Held in reserve, so later drafts must still not repeat it.
            if 0 <= index < len(drafted):
                text = _question_similarity_text(drafted[index])
                if text in seen:
                    seen.remove(text)
        for index, question in enumerate(drafted):
            code = question["question_type"]
            if index in below_level:
                question["difficulty"] = measured[index]
                question["_held_reason"] = failed_checks[index]
                reserve.append(question)
                continue
            if index in failed_checks:
                rejected.append(
                    {
                        "type": code,
                        "reason": f"it failed answer check/difficulty QC: {failed_checks[index]}",
                    }
                )
                continue
            if remaining.get(code, 0) <= 0:
                # A spare not needed: free its concept for later rounds and other runs.
                text = _question_similarity_text(question)
                if text in seen:
                    seen.remove(text)
                continue
            # Store the level the check measured, so a label never claims less than it is.
            if measured.get(index) in _DIFFICULTY_RANK:
                question["difficulty"] = measured[index]
            accepted.append(question)
            remaining[code] -= 1
            if remaining[code] == 0:
                del remaining[code]
        if failure:
            break

    if failure and not accepted:
        raise failure
    if failure:
        warnings.append(f"Generation stopped early: {failure}")

    filled_levels: list[str] = []
    for question in reserve:
        code = question["question_type"]
        held_reason = question.pop("_held_reason")
        if remaining.get(code, 0) > 0:
            accepted.append(question)
            filled_levels.append(question["difficulty"].title())
            remaining[code] -= 1
            if remaining[code] == 0:
                del remaining[code]
        else:
            rejected.append(
                {"type": code, "reason": f"it failed answer check/difficulty QC: {held_reason}"}
            )
    filled = len(filled_levels)
    if filled:
        levels = sorted(set(filled_levels))
        warnings.append(
            f"{filled} question{'s are' if filled > 1 else ' is'} {' or '.join(levels)}, "
            f"not {job.difficulty.title()}: this topic gave too little material for more "
            f"{job.difficulty.title()} questions. They are correct and labelled with their real "
            "difficulty; untick any you do not want."
        )

    accepted.sort(key=lambda item: ALL_FORMAT_CODES.index(item["question_type"]))
    balance_answer_positions(accepted)
    warnings.extend(_answer_key_warnings(accepted))
    for question in accepted:
        question.pop("_concept", None)
        question.pop("_scenario", None)
        question.pop("_subtopic", None)
        figure = question.pop("_figure", None)
        if figure in run_figures:
            question["images"] = [_figure_ref(run_figures[figure])]
    return GenerationOutcome(
        questions=accepted,
        shortfall=remaining,
        rejected=rejected,
        usage=usage,
        context=context,
        answers_checked=answers_checked and bool(accepted),
        difficulty_checked=difficulty_checked and bool(accepted),
        source_total_chars=_total_chars(pages_by_document),
        warnings=warnings,
        image_shortfall=dict(remaining) if with_figures else {},
    )


# ----------------------------------------------------------------------------------------
# Difficulty mix: one request split across Easy, Medium and Hard.

DIFFICULTY_LEVELS = ("easy", "medium", "hard")


def _largest_remainder(total: int, weights: dict[str, float]) -> dict[str, int]:
    """Whole numbers in proportion to `weights` that add up to exactly `total`."""
    weight_sum = sum(weights.values())
    if total <= 0 or weight_sum <= 0:
        return {key: 0 for key in weights}
    exact = {key: total * weight / weight_sum for key, weight in weights.items()}
    result = {key: int(value) for key, value in exact.items()}
    short = total - sum(result.values())
    by_remainder = sorted(weights, key=lambda key: (exact[key] - result[key], weights[key]))
    for key in by_remainder[len(by_remainder) - short :]:
        result[key] += 1
    return result


def split_by_difficulty(counts: dict[str, int], mix: dict[str, int]) -> dict[str, dict[str, int]]:
    """Split the question-type counts across levels by the percentages in `mix`.

    The level totals follow the percentages (30/20/50 of 10 gives 3, 2 and 5), and every
    question type is spread across the levels in the same proportion as far as whole numbers
    allow, so a mix never puts all the MCQs at one level and all the long answers at another.
    """
    left = {code: count for code, count in ordered_counts(counts).items() if count > 0}
    total = sum(left.values())
    weights = {level: float(mix.get(level, 0)) for level in DIFFICULTY_LEVELS}
    level_totals = _largest_remainder(total, weights)
    plan: dict[str, dict[str, int]] = {level: {} for level in DIFFICULTY_LEVELS}
    deficits = dict(level_totals)
    fractions: list[tuple[float, str, str]] = []
    codes = list(left)
    for position, (code, count) in enumerate(list(left.items())):
        # 0 for the lightest type asked for, 1 for the heaviest: leftovers lean towards
        # short questions at Easy and long ones at Hard.
        weight = position / (len(codes) - 1) if len(codes) > 1 else 0.5
        for rank, level in enumerate(DIFFICULTY_LEVELS):
            share = count * level_totals[level] / total if total else 0.0
            whole = int(share)
            if whole:
                plan[level][code] = whole
                deficits[level] -= whole
                left[code] -= whole
            fractions.append((share - whole - 0.5 * abs(weight - rank / 2), code, level))
    # Hand the remaining questions of each type to the levels still short, preferring the
    # level that type came closest to reaching, and the level that suits its length.
    for _fraction, code, level in sorted(fractions, key=lambda item: -item[0]):
        if left[code] > 0 and deficits[level] > 0:
            plan[level][code] = plan[level].get(code, 0) + 1
            left[code] -= 1
            deficits[level] -= 1
    for code in left:
        for level in DIFFICULTY_LEVELS:
            while left[code] > 0 and deficits[level] > 0:
                plan[level][code] = plan[level].get(code, 0) + 1
                deficits[level] -= 1
                left[code] -= 1
    return {level: ordered_counts(counts) for level, counts in plan.items() if counts}


def _level_jobs(job: GenerationJob, plan: dict[str, dict[str, int]]) -> list[GenerationJob]:
    images = split_images(plan, job.image_counts)
    return [
        replace(
            job,
            difficulty=level,
            counts=dict(plan[level]),
            image_counts=dict(images.get(level, {})),
        )
        for level in DIFFICULTY_LEVELS
        if sum(plan.get(level, {}).values())
    ]


def estimate_mixed_generation(
    job: GenerationJob, plan: dict[str, dict[str, int]], config: EngineConfig
) -> GenerationEstimate:
    """Add up the estimates of the separate runs a mixed request makes, one per level."""
    estimates = [estimate_generation(level_job, config) for level_job in _level_jobs(job, plan)]
    if not estimates:
        raise GeneratorServiceError("Choose at least one question type.")
    first = estimates[0]
    first.context.warnings = list(
        dict.fromkeys(warning for item in estimates for warning in item.context.warnings)
    )
    return GenerationEstimate(
        input_tokens=sum(item.input_tokens for item in estimates),
        output_tokens=sum(item.output_tokens for item in estimates),
        api_calls=sum(item.api_calls for item in estimates),
        cost_usd=sum(item.cost_usd for item in estimates),
        context=first.context,
        source_total_chars=first.source_total_chars,
        ocr_pages=first.ocr_pages,
        figures_for_topic=max(item.figures_for_topic for item in estimates),
    )


@dataclass
class MixedOutcome:
    outcome: GenerationOutcome
    shortfall_by_difficulty: dict[str, dict[str, int]]


async def generate_mixed_questions(
    job: GenerationJob,
    plan: dict[str, dict[str, int]],
    llm: LLMClient,
    config: EngineConfig,
) -> MixedOutcome:
    """Run the generator once per level and merge the results into one outcome.

    Each level avoids the questions the levels before it produced. A level that fails does
    not lose the levels that worked: its questions are reported as missing instead.
    """
    level_jobs = _level_jobs(job, plan)
    if not level_jobs:
        raise GeneratorServiceError("Choose at least one question type.")
    outcomes: list[GenerationOutcome] = []
    shortfall_by_difficulty: dict[str, dict[str, int]] = {}
    warnings: list[str] = []
    seen = list(job.existing_questions)
    last_failure: GeneratorServiceError | None = None
    image_shortfall: dict[str, int] = {}
    for level_job in level_jobs:
        level_job.existing_questions = list(seen)
        try:
            outcome = await generate_questions(level_job, llm, config)
        except GeneratorServiceError as exc:
            last_failure = exc
            shortfall_by_difficulty[level_job.difficulty] = dict(level_job.counts)
            # A level that failed outright missed its image-based questions too.
            for code, count in level_job.image_counts.items():
                image_shortfall[code] = image_shortfall.get(code, 0) + count
            warnings.append(f"The {level_job.difficulty.title()} questions failed: {exc}")
            continue
        outcomes.append(outcome)
        seen.extend(_question_similarity_text(item) for item in outcome.questions)
        if outcome.shortfall:
            shortfall_by_difficulty[level_job.difficulty] = dict(outcome.shortfall)
        warnings.extend(outcome.warnings)
    if not outcomes:
        raise last_failure or GeneratorServiceError("No questions could be generated.")

    usage = Usage()
    questions: list[dict[str, Any]] = []
    rejected: list[dict[str, str]] = []
    key_warnings: set[str] = set()
    for outcome in outcomes:
        questions.extend(outcome.questions)
        rejected.extend(outcome.rejected)
        usage.input_tokens += outcome.usage.input_tokens
        usage.cached_tokens += outcome.usage.cached_tokens
        usage.output_tokens += outcome.usage.output_tokens
        usage.api_calls += outcome.usage.api_calls
        key_warnings.update(_answer_key_warnings(outcome.questions))
    questions.sort(
        key=lambda item: (
            ALL_FORMAT_CODES.index(item["question_type"]),
            _DIFFICULTY_RANK.get(str(item.get("difficulty", "")).upper(), 1),
        )
    )
    balance_answer_positions(questions)
    # Answer-key warnings were worked out per level; replace them with ones for the whole set.
    warnings = [warning for warning in warnings if warning not in key_warnings]
    warnings.extend(_answer_key_warnings(questions))
    shortfall: dict[str, int] = {}
    for level_shortfall in shortfall_by_difficulty.values():
        for code, count in level_shortfall.items():
            shortfall[code] = shortfall.get(code, 0) + count
    for outcome in outcomes:
        for code, count in outcome.image_shortfall.items():
            image_shortfall[code] = image_shortfall.get(code, 0) + count
    return MixedOutcome(
        outcome=GenerationOutcome(
            questions=questions,
            shortfall=ordered_counts(shortfall),
            rejected=rejected,
            usage=usage,
            context=outcomes[0].context,
            answers_checked=all(item.answers_checked for item in outcomes) and bool(questions),
            difficulty_checked=(
                all(item.difficulty_checked for item in outcomes) and bool(questions)
            ),
            source_total_chars=outcomes[0].source_total_chars,
            warnings=list(dict.fromkeys(warnings)),
            image_shortfall=ordered_counts(image_shortfall),
        ),
        shortfall_by_difficulty={
            level: ordered_counts(counts) for level, counts in shortfall_by_difficulty.items()
        },
    )
