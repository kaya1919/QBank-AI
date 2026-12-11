# ruff: noqa: E501
"""Build compact prompts. Every instruction here is paid for on every call.

The static system prompt and the source text come first, and the per-batch request comes
last. That keeps the opening of the prompt identical across a run's batches, which is what
lets Gemini's implicit caching discount the repeated text when it applies.
"""

import json
from functools import lru_cache
from pathlib import Path
from typing import Any

from backend.question_banks_cbse.formats import (
    FORMATS,
    SubjectProfile,
    label_for,
    marks_for,
    word_range_for,
)
from backend.question_banks_cbse.scope import is_overall_topic

EXEMPLAR_FILE = Path(__file__).resolve().parent / "data" / "exemplars.json"
AVOID_LIST_MAX_ITEMS = 12
AVOID_LIST_MAX_CHARS = 220

SYSTEM_PROMPT = """You are a senior CBSE paper-setter writing for a question bank, in the style of the CBSE 2026-27 Sample Question Papers.
Rules:
1. Use only facts from SOURCE TEXT. In numericals you may choose new, sensible values. Never explain a process, term or fact that the source only names or asks about (if it asks "why does it rain?" without answering, do not test the water cycle).
2. Write original questions. Do not copy exercises from the source.
3. Every question must stand alone. Never mention the source, text, PDF, book, lesson, page, paragraph or chapter: no "from the text", "in the chapter" or "mentioned in the lesson". Never depend on a figure, map, graph or table: state any data in words.
4. Make about half of the questions competency-based, using a real situation, data or reasoning. Use exact command words such as Justify, Differentiate, Analyse or Calculate.
5. Solve each question before writing it. The keyed answer must be correct, and a set of options must have exactly one correct choice. No option may be arguably correct.
6. Each question must test a different concept and use a different scenario. A change of wording, marks or response format does not make a repeated learning objective original. Never reuse a situation (the same plant, pen, tyre, food or object) in two questions.
7. Write math in plain Unicode (×, ², √, π, ⁻¹): "1.6 × 10⁻¹⁹ C", "6.25 × 10¹⁸", "v = u + at". Never write \times, \cdot or ^{...} for these. Use $...$ LaTeX only where Unicode cannot express it (a fraction bar, an integral).
8. Be concise. No Markdown (no ** or #), no filler, no self-correction. Use Indian English spelling: analyse, colour, organise, behaviour. "bloom" is one of remembering, understanding, applying, analyzing, evaluating, creating.
9. Difficulty is about reasoning demand at the stated class level, not vocabulary or higher-grade content. A question answered by recalling or rephrasing one source sentence, or by retelling the source's own example, is EASY. HARD questions require evidence interpretation, competing explanations, error analysis, prediction, experimental design or at least two linked reasoning steps. Direct recall, definitions, obvious options and copied textbook sentences are never HARD.
10. For HARD MCQs, all distractors must be plausible misconceptions. For HARD written questions, the student must apply or evaluate source ideas in a new, fully stated situation.
11. Assertion-Reason: key (A) only when both are true and R actually explains A. Across several Assertion-Reason items, use a mix of keys.
12. Work must match the marks. A question worth 3 or more marks needs at least two distinct steps or ideas; one formula substitution is a 1 or 2 mark question.
13. Do not reproduce a solved example or exercise from SOURCE TEXT with only the story, names or numbers changed. Use the same method on a genuinely new task.
14. Spread the items across the different sub-topics in SOURCE TEXT (for example, in coordinate geometry: distance, collinearity, section formula, midpoint). No sub-topic may take more than a third of a batch.
15. For a calculation, choose numbers that give a clean answer, work it out in the explanation in at most 60 words, then write the options and key from that result. If a calculation does not come out, change the numbers in the question; never correct yourself or start again inside an explanation or answer.
16. Check that every stated situation is possible before using it: a segment said to be cut by an axis must cross it, a triangle's sides must satisfy the triangle inequality.
17. Marking points must match what the question asks for: "give two examples" has exactly two points, "three steps" has three.
18. For every item, "concept" names the single idea tested in at most 8 words, and "scenario" names the real-world setting used in at most 6 words (a surveyor mapping land, a wilting plant), or "none" for a plain mathematical question. No two items may share a concept or a scenario.
19. In counting problems, distinguish the nth term from the total of the first n terms. State the intended sum and starting terms explicitly. For Fibonacci/Virahan-style sequences, provide the first two terms in the question.
20. Every explanation and marking point must agree with the key and be a clean final solution. For a complete graph with n vertices, count n(n-1)/2 edges; K5 has 10, adding a fifth vertex to K4 adds 4 edges. Never include a correction dialogue.
21. Do not refer to numbered tables or diagrams. State all needed data directly in the question. Avoid vague 'best example' choices when multiple options could qualify. Use plausible mathematical errors as distractors.
22. Vary mathematical work across a batch: include generalisation, comparing rules, finding and explaining an error, and multi-step justification. A new story around the same calculation is still a repeat. Keep stories short unless their details affect the maths.
23. Some sources only preview ideas taught later. Test what the source itself states about them and stop there: "a torch battery cannot be used again" does not support asking about chemical changes, and "materials can be classified" does not support conduction. Check every clause of each answer, not just its main point.
24. Address the student. Do not ask what a teacher could ask. Where many answers are acceptable, use a written type, never an MCQ, and say in the marking point that any suitable answer earns the mark. Do not reuse one question pattern across a batch.
25. "subtopic" names the part of the source used, in at most 3 words. Use the same words for the same part (water cycle, kinds of change).
Return only JSON matching the schema, with exactly the requested number of each type."""

DIFFICULTY_GUIDE = {
    "easy": "EASY: one direct fact or a single step. Bloom level remembering or understanding.",
    "medium": (
        "MEDIUM: apply an idea to a new situation or link two details. It must not be answerable "
        "by recalling one source sentence or retelling the source's own example. Bloom level "
        "understanding or applying."
    ),
    "hard": (
        "HARD for this class: use an unfamiliar but age-appropriate situation and require at "
        "least two linked reasoning steps, evidence interpretation, comparison of plausible "
        "explanations, prediction, error analysis, hypothesis evaluation or experimental design. "
        "Do not use direct recall, definitions, copied sentences, obvious distractors, advanced "
        "content or confusing wording. Bloom level alone does not determine difficulty."
    ),
}

# Each kind of question gets its own array holding only the fields it needs. With one shared
# item shape, the model tended to file an MCQ's answer under "parts" and leave "answer" empty.
ARRAY_BY_KIND = {
    "objective": "mcq",
    "assertion": "assertion_reason",
    "subjective": "written",
    "case": "case",
}
_STRING = {"type": "STRING"}
_BLOOM = {
    "type": "STRING",
    "enum": ["remembering", "understanding", "applying", "analyzing", "evaluating", "creating"],
}
_LETTER = {"type": "STRING", "enum": ["A", "B", "C", "D"]}
_OPTIONS = {"type": "ARRAY", "items": _STRING, "minItems": "4", "maxItems": "4"}


def _object(properties: dict[str, Any], optional: tuple[str, ...] = ()) -> dict[str, Any]:
    return {
        "type": "OBJECT",
        "properties": properties,
        "propertyOrdering": list(properties),
        "required": [name for name in properties if name not in optional],
    }


# Short labels the model gives each item, so that repeats can be caught locally for free.
_TAGS = {"concept": _STRING, "scenario": _STRING, "subtopic": _STRING}


def _item_schema(kind: str, codes: list[str]) -> dict[str, Any]:
    if kind == "objective":
        # The explanation comes before the options so the model solves first and builds the
        # options from its result. With options first it wrote options, then found them wrong
        # while explaining and looped until the output cap ("the distance is 26... 52...").
        return _object(
            {
                "question": _STRING,
                "explanation": _STRING,
                "options": _OPTIONS,
                "answer": _LETTER,
                "bloom": _BLOOM,
            }
            | _TAGS
        )
    if kind == "assertion":
        return _object(
            {"question": _STRING, "answer": _LETTER, "explanation": _STRING, "bloom": _BLOOM}
            | _TAGS
        )
    if kind == "case":
        part = _object(
            {"text": _STRING, "marks": {"type": "NUMBER"}, "options": _OPTIONS, "answer": _STRING},
            optional=("options",),
        )
        return _object(
            {
                "question": _STRING,
                "parts": {"type": "ARRAY", "items": part, "minItems": "2"},
                "bloom": _BLOOM,
            }
            | _TAGS
        )
    point = _object({"point": _STRING, "marks": {"type": "NUMBER"}})
    return _object(
        {
            "type": {"type": "STRING", "enum": codes},
            "question": _STRING,
            "answer": _STRING,
            "marking_points": {"type": "ARRAY", "items": point, "minItems": "1"},
            "bloom": _BLOOM,
        }
        | _TAGS
    )


def response_schema(
    batch: dict[str, int], figure_ids: list[str] | None = None
) -> dict[str, Any]:
    """A schema for this batch alone, with an array holding exactly the number requested.

    For image-based questions each item first names its figure, so the model picks the
    figure before it writes about it."""
    by_kind: dict[str, list[str]] = {}
    for code in batch:
        by_kind.setdefault(FORMATS[code].kind, []).append(code)
    properties = {}
    for kind, codes in by_kind.items():
        count = str(sum(batch[code] for code in codes))
        item = _item_schema(kind, codes)
        if figure_ids:
            figure = {"type": "STRING", "enum": list(figure_ids)}
            item = _object({"figure": figure} | item["properties"])
        properties[ARRAY_BY_KIND[kind]] = {
            "type": "ARRAY",
            "items": item,
            "minItems": count,
            "maxItems": count,
        }
    return _object(properties)


VERIFY_SYSTEM_PROMPT = """You are a strict CBSE quality controller. Check answer correctness, source support, grade appropriateness, real difficulty and conceptual repetition before a question enters the bank.
Use only SOURCE TEXT plus sensible new numerical values. Fail unsupported facts, higher-grade concepts, ambiguous premises, wrong answers, weak marking logic or missing information.
source_supported is false when the item tests or explains a process, term or fact that SOURCE TEXT only names or asks about without explaining.
"evidence" is the SOURCE TEXT words, copied exactly (6 to 25 words), that the keyed answer rests on. Leave it empty when no such words exist. Words that only name the subject are not evidence for an explanation of it.
Check every clause of the answer separately: ok is false when any clause is false, even if the main point is right (the Sun does not cast shadows in an eclipse).
ok is false when an MCQ asks for a creative or open response that several options could satisfy.
For Assertion-Reason, ok is false unless the keyed option is exactly right: option (a) needs both statements true and R to actually explain A; two true but unrelated statements are option (b).
ok is false when a marking scheme does not match what the question asks for (for example "two examples" with three points), or when a second option is arguably correct.
For a calculation, re-solve it yourself from the given data before reading the key, and check that the situation is possible (a segment said to be divided by an axis must cross it). ok is false when your result differs from the key or the situation is impossible.
Inspect the explanation and each marking point too. ok is false if either contradicts the key, includes self-correction, refers to missing materials, or contains a false intermediate calculation. For complete graphs, independently use n(n-1)/2; K5 has 10 edges. Distinguish an nth term from a cumulative total, and check sequence starting terms.
ok is false when the item is a SOURCE TEXT solved example or exercise with only the story, names or numbers changed, or when a question worth 3 or more marks needs only one formula substitution.
Classify actual_difficulty independently of the requested label. An item answered by recalling or rephrasing one SOURCE TEXT sentence, or by retelling the source's own example, is EASY. HARD requires age-appropriate unfamiliar application plus evidence interpretation, competing explanations, error analysis, prediction, experimental design or at least two linked reasoning steps. Recall, definitions, direct textbook restatement and obvious options are EASY or MEDIUM, never HARD. Bloom level does not decide difficulty.
For MCQ, Assertion-Reason and case-study options, distractors_plausible is true only when wrong choices are realistic misconceptions and exactly one answer is unambiguous.
Review the batch together and fail later items that repeat the concept, scenario or learning objective of another draft or an item in ALREADY IN THE BANK. Changing wording, marks or format is still repetition, and so is telling the same process from another starting point.
Return exactly one result for every item, using its id, in the order given. Give a specific reason of at most 18 words."""

VERIFY_SCHEMA = _object(
    {
        "results": {
            "type": "ARRAY",
            "items": _object(
                {"id": {"type": "INTEGER"}, "evidence": _STRING, "ok": {"type": "BOOLEAN"}, "reason": _STRING}
                | {
                    "actual_difficulty": {
                        "type": "STRING",
                        "enum": ["EASY", "MEDIUM", "HARD"],
                    },
                    "source_supported": {"type": "BOOLEAN"},
                    "grade_appropriate": {"type": "BOOLEAN"},
                    "distractors_plausible": {"type": "BOOLEAN"},
                }
            ),
        }
    }
)


def verify_schema(count: int, *, figures: bool = False) -> dict[str, Any]:
    """The check's schema for a batch of this size. Without a fixed length the model sometimes
    returned verdicts for only one or two items of a maths batch."""
    schema = json.loads(json.dumps(VERIFY_SCHEMA))
    schema["properties"]["results"] |= {"minItems": str(count), "maxItems": str(count)}
    if figures:
        row = schema["properties"]["results"]["items"]
        row["properties"]["needs_figure"] = {"type": "BOOLEAN"}
        row["propertyOrdering"].append("needs_figure")
        row["required"].append("needs_figure")
    return schema


def build_verify_prompt(
    source_text: str,
    items: list[dict[str, Any]],
    *,
    class_name: str = "",
    requested_difficulty: str = "medium",
    existing_questions: list[str] | None = None,
) -> str:
    existing = "\n".join(f"- {item[:220]}" for item in (existing_questions or [])[-20:])
    existing_block = f"\nALREADY IN THE BANK\n{existing}\n" if existing else ""
    return (
        f"SOURCE TEXT\n{source_text}\nEND SOURCE TEXT\n\n"
        f"CLASS: {class_name}\nREQUESTED DIFFICULTY: {requested_difficulty.upper()}\n"
        f"{existing_block}"
        f"ITEMS\n{json.dumps(items, ensure_ascii=False, separators=(',', ':'))}"
    )


@lru_cache(maxsize=1)
def _load_exemplars() -> dict:
    return json.loads(EXEMPLAR_FILE.read_text(encoding="utf-8"))


def exemplar_for(code: str, profile: SubjectProfile) -> dict | None:
    exemplars = _load_exemplars()
    return exemplars.get(profile.key, {}).get(code) or exemplars.get("general", {}).get(code)


def _render_example(code: str, profile: SubjectProfile) -> str:
    """Show an example in the exact shape of the array it would go in."""
    kind = FORMATS[code].kind
    example = dict(exemplar_for(code, profile) or {})
    if kind != "subjective":
        example.pop("type", None)
    if kind == "case":
        example.pop("answer", None)
    array = ARRAY_BY_KIND[kind]
    return f"{array}: {json.dumps(example, ensure_ascii=False, separators=(',', ':'))}"


def _format_rule(code: str, profile: SubjectProfile) -> str:
    marks = marks_for(code, profile)
    word_range = word_range_for(code, profile)
    heading = f"{code} ({label_for(code, profile)}, {marks} mark{'s' if marks != 1 else ''}"
    if word_range:
        heading += f", answer in {word_range[0]}-{word_range[1]} words"
    rule = f"{heading}): {FORMATS[code].rule}"
    if code == "CASE":
        rule += f" Parts total exactly {marks} marks. {profile.case_note}"
    return rule


def _avoid_block(existing_questions: list[str]) -> str:
    if not existing_questions:
        return ""
    # The most recent ones are the most likely to be repeated. Near-duplicates beyond this
    # short list are caught locally afterwards, which costs nothing.
    recent = existing_questions[-AVOID_LIST_MAX_ITEMS:]
    lines = "\n".join(f"- {item[:AVOID_LIST_MAX_CHARS]}" for item in recent)
    return (
        "\n\nALREADY IN THE BANK, DO NOT REPEAT THEIR CONCEPTS, LEARNING OBJECTIVES "
        f"OR SCENARIOS\n{lines}"
    )


def build_user_prompt(
    *,
    class_name: str,
    subject_name: str,
    chapter_name: str,
    topic_name: str,
    difficulty: str,
    profile: SubjectProfile,
    source_text: str,
    batch: dict[str, int],
    avoid: list[str],
    coverage_focus: list[str] | None = None,
    rejection_notes: list[str] | None = None,
    figures: list[dict[str, str]] | None = None,
) -> str:
    wanted = "\n".join(f"- {count} × {code}" for code, count in batch.items())
    rules = "\n".join(_format_rule(code, profile) for code in batch)
    examples = "\n".join(_render_example(code, profile) for code in batch)
    scope_instruction = (
        "Distribute the questions across different ideas from the whole chapter. First work out "
        "the main message the chapter itself teaches, and give it about a quarter of the "
        "questions. In an introductory chapter that is usually how the subject works (asking, "
        "exploring, testing, linking ideas), not the later topics it only previews."
        if is_overall_topic(topic_name)
        else f'Every question must test the topic "{topic_name}".'
    )
    scope_label = "Whole chapter" if is_overall_topic(topic_name) else f"Topic: {topic_name}"
    coverage = ""
    if coverage_focus:
        labels = ", ".join(coverage_focus)
        coverage = (
            "\nCOVERAGE TARGETS FOR THIS BATCH\n"
            f"Use ideas from every target: {labels}. Spread the questions across these pages; "
            "do not let one repeated theme dominate.\n"
        )
    return (
        f"SOURCE TEXT\n{source_text}\nEND SOURCE TEXT\n\n"
        f"Class {class_name} | {subject_name} | Chapter: {chapter_name} | {scope_label}\n"
        f"{scope_instruction}\n"
        f"{coverage}"
        f"Difficulty: {DIFFICULTY_GUIDE[difficulty]}\n"
        f"Subject style: {profile.style}\n\n"
        f"WRITE EXACTLY\n{wanted}\n\n"
        f"FORMAT RULES\n{rules}\n\n"
        f"STYLE EXAMPLES, copy the shape and standard but not the content\n{examples}"
        f"{figures_block(figures, profile) if figures else ''}"
        f"{_avoid_block(avoid)}"
        f"{_rejection_block(rejection_notes or [])}"
    )


def _rejection_block(notes: list[str]) -> str:
    if not notes:
        return ""
    lines = "\n".join(f"- {note}" for note in notes)
    return f"\n\nEARLIER DRAFTS WERE REJECTED FOR THESE REASONS, DO NOT REPEAT THEM\n{lines}"


# --- Image-based questions ------------------------------------------------------------------
# A different setup, not a few extra lines: the text rules forbid what these questions need.

IMAGE_PATTERN_FILE = Path(__file__).resolve().parent / "data" / "image_question_patterns.json"
_TEXT_ONLY_RULE = "Never depend on a figure, map, graph or table: state any data in words."
_NO_DIAGRAM_RULE = "21. Do not refer to numbered tables or diagrams. State all needed data directly in the question."
assert _TEXT_ONLY_RULE in SYSTEM_PROMPT and _NO_DIAGRAM_RULE in SYSTEM_PROMPT

IMAGE_SYSTEM_PROMPT = (
    SYSTEM_PROMPT.replace(
        _TEXT_ONLY_RULE,
        "Each question is printed with one figure from FIGURES and must need it; state any "
        "other data in words.",
    )
    .replace(
        _NO_DIAGRAM_RULE,
        "21. Never write a figure number (Figure 11.2, Fig. 7.1): the student sees the figure but "
        "not its number or caption. Say \"the figure\", \"the circuit shown\", \"the graph\".",
    )
    .replace(
        "Return only JSON matching the schema",
        """FIGURE RULES
26. "figure" is the id (F1, F2...) of the one figure printed above the question. Look at it closely before writing.
27. The question must need its figure: a student who cannot see it must not be able to answer. Do not restate in words the values, labels, readings or connections the figure shows; the student reads them from it.
28. Do not ask for a word, symbol or value printed on the figure; the student can read it. Ask what a part does, why, what changes if something changes, what the figure shows happening, or to calculate from what it shows.
29. Use only what the figure shows and SOURCE TEXT teaches. Never invent parts, labels, connections or values the figure does not show. If a calculation needs a value the figure does not give, state it in the question ("each resistor is 4 Ω"). A value read off a graph must sit exactly on a grid line or a marked point; read it twice. Never estimate between grid lines.
30. Questions on the same figure must test different things. "scenario" is "none". The student sees only this question's figure: never mention another figure or a figure id (F1, F2) in the question, options or answer.
31. Name what the figure shows in the question itself, in every format: "In the circuit shown...", "The graph shows...". In Assertion-Reason the Assertion is about what the figure shows ("Assertion (A): In the set-up shown, ..."). In a case question the passage refers to the figure.
32. A figure listed as "a symbol" is one symbol cut from a table of symbols; its listing names what it stands for. Never name that in the question: ask which component the symbol shown stands for, what that component does, or how it is used in a circuit ("The symbol shown is used in a circuit diagram. Which component does it represent?"). MCQ options are names, not symbols.
Return only JSON matching the schema""",
    )
)

IMAGE_VERIFY_RULES = """
FIGURES: each item names the figure printed with it ("figure": "F3"); the figures are given before this text, each after a line "FIGURE Fn". Look at the figure before judging the item. The figure is not missing material: the student sees it, but not its number or caption.
ok is false when the question or answer contradicts the figure (a part, label, connection, reading or value it does not show), names a figure number, or asks for a word or value printed on the figure.
Read every value the answer takes from the figure yourself, before reading the key: a graph point, a scale reading, a coordinate, a label. ok is false when your reading differs from the one the answer uses.
needs_figure is false when a student could answer without seeing the figure: the question states in words every value and connection needed, or the figure only decorates it."""


@lru_cache(maxsize=1)
def _image_patterns() -> dict[str, list[str]]:
    return json.loads(IMAGE_PATTERN_FILE.read_text(encoding="utf-8"))


def image_figure_types(profile: SubjectProfile) -> list[str]:
    """The kinds of figure the subject's image questions use. General science gets all three
    sciences, since a Class 6-10 Science chapter can be physics, chemistry or biology."""
    patterns = _image_patterns()
    if profile.key in ("physics", "chemistry", "biology", "maths"):
        return patterns[profile.key]
    if profile.key == "general":
        return patterns["physics"] + patterns["chemistry"] + patterns["biology"]
    return []


def figures_block(figures: list[dict[str, str]], profile: SubjectProfile) -> str:
    """The figures of a batch, and what image questions on them can ask."""
    def describe(figure: dict[str, str]) -> str:
        if figure["label"].casefold().startswith("table") and figure.get("caption"):
            return f"- {figure['id']}: a symbol, standing for: {figure['caption']}"
        caption = f" ({figure['caption']})" if figure.get("caption") else ""
        return f"- {figure['id']}: {figure['label']}{caption}"

    listed = "\n".join(describe(figure) for figure in figures)
    kinds = image_figure_types(profile)
    kind_lines = f"\nCOMMON KINDS OF FIGURE IN THIS SUBJECT\n{'; '.join(kinds)}\n" if kinds else ""
    tasks = "\n".join(f"- {task}" for task in _image_patterns()["tasks"])
    return (
        "\n\nFIGURES (the images given before this text, with the book's captions; the student "
        f"sees only the image)\n{listed}\n"
        f"{kind_lines}"
        "WHAT IMAGE QUESTIONS ASK, vary these across the batch\n"
        f"{tasks}\n"
        "Write every question in this batch as an image-based question on one of these figures, "
        "spread across the figures."
    )


OCR_PROMPT = (
    "Transcribe the printed text of these {count} PDF pages. Before each page write a line "
    '"=== PAGE n ===", with n counting from 1. Keep paragraph order and headings. Write tables '
    "as plain lines. Describe each figure in one short bracketed line. Leave out page numbers "
    "and running headers. Do not add commentary."
)
