"""Free, local checks that decide whether a generated question is usable.

Each item is either normalised into the shape the question bank stores, or rejected with
a short reason. Fixable problems are repaired here, because a repair costs nothing and a
regeneration costs tokens.
"""

import re
import unicodedata
from collections.abc import Collection
from dataclasses import dataclass
from typing import Any

from backend.question_banks_cbse.formats import (
    ASSERTION_REASON_OPTIONS,
    FORMATS,
    SubjectProfile,
    marks_for,
    word_limit_for,
    word_range_for,
)
from backend.question_banks_cbse.quality import (
    SELF_CORRECTION_PATTERNS,
    STUDENT_SOURCE_NARRATION_PATTERNS,
    has_image_dependency,
    question_semantic_similarity,
    semantic_question_terms,
)

DUPLICATE_THRESHOLD = 0.72
BLOOM_ALIASES = {
    "remember": "remembering",
    "understand": "understanding",
    "apply": "applying",
    "analyse": "analyzing",
    "analysing": "analyzing",
    "analyze": "analyzing",
    "evaluate": "evaluating",
    "create": "creating",
}
BLOOM_LEVELS = {"remembering", "understanding", "applying", "analyzing", "evaluating", "creating"}
PART_LABELS = ("(i)", "(ii)", "(iii)", "(iv)", "(v)", "(vi)", "(vii)", "(viii)")

_OPTION_PREFIX = re.compile(r"^\s*\(?[A-Da-d]\)?[.):]\s+")
_LETTER_ONLY = re.compile(r"^\s*\(?([A-Da-d])\)?[.)]?\s*$")
_LETTER_LEADING = re.compile(r"^\s*\(?([A-Da-d])\)?[.):]\s+")
_INTERNAL_REFERENCE = re.compile(
    r"\b(?:source text|the pdf|this pdf|the textbook|the document|pages?\s+\d+|lines?\s+\d+|"
    # "In Activity 1.3": the book's numbered activities and examples, seen in a figure question.
    r"sections?\s+\d+|activity\s+\d+(?:\.\d+)*|example\s+\d+\.\d+)\b",
    re.IGNORECASE,
)
# "Use examples from the text" and similar: a student in an exam has no text to refer to.
# A case question's own passage is fine, so "passage" is not listed here.
_TEXT_REFERENCE = re.compile(
    # "the text", "this chapter", "the lesson" in any position ("How does the text suggest...")
    # "the reading of the ammeter" is a meter's reading, not a reading passage.
    r"\b(?:the|this|your)\s+(?:text|chapter|lesson|textbook|reading(?!\s+(?:of|on|shown|in|"
    r"from|taken|is|was|will|would|changes?|increases?|decreases?)\b))\b(?!\s+messages?\b)"
    # "the examples given" or "apart from the examples of cooking": the student never saw them
    r"|\b(?:apart from|other than|besides|except)\s+the\s+examples?\b"
    r"|\bthe\s+examples?\s+(?:given|mentioned|discussed|described|used)\b",
    re.IGNORECASE,
)
_TEACHER_TEMPLATE = re.compile(
    r"\bteachers?\s+(?:\w+\s+)?(?:could|might|can|should|would|may)\s+ask\b"
    r"|\bteachers?\s+(?:could|might|can|should|would|may)\s+(?:\w+\s+)?ask\b"
    r"|\b(?:could|might|can|should|would)\s+(?:a|the)\s+teacher\s+ask\b",
    re.IGNORECASE,
)
_AS_PRESENTED = re.compile(r"\bas\s+(?:presented|described|discussed|mentioned)\s+in\b", re.I)
_NUMBER_WORDS = {"two": 2, "three": 3, "four": 4, "five": 5}
_ASKED_COUNT = re.compile(
    r"\b(?:give|list|state|suggest|name|write|outline|mention|identify)\s+"
    r"(?:any\s+|a series of\s+)?(?P<least>at least\s+)?(?P<n>two|three|four|five)\b"
    r"(?P<rest>[^.?!]*)",
    re.IGNORECASE,
)
_MARKDOWN = re.compile(r"\*\*|__|`|^\s{0,3}#{1,6}\s+", re.MULTILINE)
# CBSE papers use Indian (British) English. Only words with no other meaning are changed.
_SPELLINGS = {
    "analyze": "analyse",
    "analyzed": "analysed",
    "analyzes": "analyses",
    "analyzing": "analysing",
    "color": "colour",
    "colors": "colours",
    "colored": "coloured",
    "favorite": "favourite",
    "behavior": "behaviour",
    "behaviors": "behaviours",
    "organize": "organise",
    "organized": "organised",
    "organizing": "organising",
    "realize": "realise",
    "realized": "realised",
    "recognize": "recognise",
    "recognized": "recognised",
    "center": "centre",
    "centers": "centres",
    "fiber": "fibre",
    "fibers": "fibres",
    "neighbor": "neighbour",
    "neighbors": "neighbours",
    "flavor": "flavour",
    "flavors": "flavours",
    "labor": "labour",
    "humor": "humour",
    "odor": "odour",
    "vapor": "vapour",
}
_SPELLING_RE = re.compile(r"\b(" + "|".join(_SPELLINGS) + r")\b", re.IGNORECASE)


def _british(match: re.Match) -> str:
    word = match.group(0)
    replacement = _SPELLINGS[word.casefold()]
    if word.isupper():
        return replacement.upper()
    return replacement.capitalize() if word[0].isupper() else replacement


def clean_text(value: Any) -> str:
    """Remove Markdown the model slipped in, and use Indian English spelling."""
    if not isinstance(value, str):
        return ""
    text = _MARKDOWN.sub("", value)
    return _SPELLING_RE.sub(_british, text).strip()


_HARD_REASONING = re.compile(
    r"\b(?:analyse|analyze|compare|contrast|evaluate|justify|predict|evidence|results?|"
    r"error|mistake|hypoth(?:esis|eses)|design|investigat|experiment|observations?|data|"
    r"different explanation|two students|two groups|one condition at a time|if .+ then)\b",
    re.IGNORECASE,
)
_DIRECT_RECALL = re.compile(
    r"^\s*(?:what is|what are|which (?:quality|term|statement|process)|define|state|list|"
    r"describe|explain how the text|according to)\b",
    re.IGNORECASE,
)


@dataclass
class ValidationResult:
    question: dict[str, Any] | None = None
    reason: str | None = None


def _text(value: Any) -> str:
    return clean_text(value)


def _clean_options(raw_options: Any) -> list[str]:
    if not isinstance(raw_options, list):
        return []
    return [clean_text(_OPTION_PREFIX.sub("", str(option))) for option in raw_options]


def _option_problem(options: list[str]) -> str | None:
    if len(options) != 4 or any(not option for option in options):
        return "it does not have exactly four options"
    if len({option.casefold() for option in options}) != 4:
        return "its options are not distinct"
    return None


def _answer_option(raw_answer: Any, options: list[str]) -> str | None:
    """Resolve an answer given as a letter, or as the option's own text, to that option."""
    answer = _text(raw_answer)
    match = _LETTER_ONLY.match(answer) or _LETTER_LEADING.match(answer)
    if match:
        index = ord(match.group(1).upper()) - ord("A")
        return options[index] if index < len(options) else None
    for option in options:
        if option.casefold() == answer.casefold():
            return option
    return None


def _bloom(value: Any) -> str | None:
    level = _text(value).casefold()
    level = BLOOM_ALIASES.get(level, level)
    return level if level in BLOOM_LEVELS else None


# An image question is printed with its figure but without the book's number or caption.
_FIGURE_NUMBER = re.compile(r"\b(?:fig(?:ure)?|table)\.?\s*\d+(?:\.\d+)*\b", re.IGNORECASE)
# The ids the model is given (F1, F2) mean nothing to a student, who sees one figure only.
# Not genetics' F1 and F2 generations.
_FIGURE_ID = re.compile(
    r"\b(?:figure\s+)?F\d{1,2}\b(?!\s*(?:generation|progeny|offspring|plants?|hybrids?|"
    r"individuals|seeds?|cross))",
    re.IGNORECASE,
)
# Words that point a reader at the picture. A question with none of them does not use it.
_POINTS_AT_FIGURE = re.compile(
    r"\b(?:figure|diagram|graph|circuit|image|picture|illustration|shown|given|labell?ed|marked|"
    r"drawn|depicted|set-?up|apparatus|arrangement|above|below|plotted|curve|chart|sketch)\b",
    re.IGNORECASE,
)


def _student_text_problem(text: str, *, is_case: bool, with_figure: bool = False) -> str | None:
    if with_figure:
        if _FIGURE_NUMBER.search(text):
            return "it names a figure number the student cannot see"
        if _FIGURE_ID.search(text):
            return "it points at another figure the student cannot see"
    elif has_image_dependency(text):
        return "it depends on a figure, table or diagram"
    if _INTERNAL_REFERENCE.search(text):
        return "it refers to the source document"
    # A case question may properly say "according to the passage": it brings its own passage.
    if not is_case and any(
        re.search(pattern, text, re.IGNORECASE) for pattern in STUDENT_SOURCE_NARRATION_PATTERNS
    ):
        return "it narrates the source instead of asking directly"
    if _TEACHER_TEMPLATE.search(text):
        return "it asks what a teacher would ask instead of asking the student"
    if not is_case and _AS_PRESENTED.search(text):
        return "it narrates the source instead of asking directly"
    if _TEXT_REFERENCE.search(text):
        return "it refers to the source document"
    return None


def _count_problem(question: str, point_count: int) -> str | None:
    """Say so when "suggest two questions" has three marking points. A question that asks for
    something else as well ("two ways and explain why") is left to the answer check."""
    match = _ASKED_COUNT.search(question)
    if not match or re.search(r"\b(?:and|with|each)\b", match["rest"], re.IGNORECASE):
        return None
    asked = _NUMBER_WORDS[match["n"].casefold()]
    # One point worth all the marks ("1 mark for each reason") can also be marked fairly.
    fits = point_count >= asked if match["least"] else point_count % asked == 0
    if point_count == 1 or fits:
        return None
    return f"it asks for {asked} but its marking scheme has {point_count} points"


def _answer_text_problem(text: str) -> str | None:
    if any(re.search(pattern, text, re.IGNORECASE) for pattern in SELF_CORRECTION_PATTERNS):
        return "its answer contains self-correction"
    return None


def _complete_graph_problem(question: dict[str, Any]) -> str | None:
    """Catch explicit Kₙ edge counts even when a model checker accepts the arithmetic."""
    if not re.search(r"complete graph|handshak", question["question_text"], re.IGNORECASE):
        return None
    texts = [question.get("answer") or "", question.get("explanation") or ""]
    texts.extend(point.get("point") or "" for point in question.get("marking_scheme") or [])
    for text in texts:
        for match in re.finditer(
            r"\bK\s*([2-9])\b.{0,45}?\b(?:is|has|as|equals|=)\s*(\d+)\b",
            text,
            re.IGNORECASE,
        ):
            vertices, stated = map(int, match.groups())
            if stated != vertices * (vertices - 1) // 2:
                return f"its K{vertices} edge count is wrong"
    return None


def _round_half(value: float) -> float:
    return round(value * 2) / 2


def _reconcile_marks(values: list[Any], total: int) -> list[float]:
    """Make per-point marks add up to the total, keeping their proportions where possible."""
    count = len(values)
    numbers = [
        float(value)
        if isinstance(value, (int, float)) and not isinstance(value, bool) and value > 0
        else None
        for value in values
    ]
    if all(number is not None for number in numbers) and sum(numbers) == total:
        return numbers
    if any(number is None for number in numbers):
        numbers = [1.0] * count
    scale = total / sum(numbers)
    adjusted = [max(0.5, _round_half(number * scale)) for number in numbers]
    adjusted[-1] = total - sum(adjusted[:-1])
    if adjusted[-1] > 0:
        return adjusted
    share = max(0.5, _round_half(total / count))
    equal = [share] * count
    equal[-1] = total - share * (count - 1)
    # Too many points for the total: the last point would be worthless, so the caller's
    # list is kept but the surplus points carry the smallest possible mark.
    return equal if equal[-1] > 0 else [total / count] * count


def _validate_objective(raw: dict, code: str, base: dict) -> ValidationResult:
    if code == "AR":
        options = list(ASSERTION_REASON_OPTIONS)
        lowered = base["question_text"].casefold()
        if "assertion" not in lowered or "reason" not in lowered:
            return ValidationResult(reason="it is not in Assertion and Reason form")
    else:
        options = _clean_options(raw.get("options"))
        problem = _option_problem(options)
        if problem:
            return ValidationResult(reason=problem)
    answer = _answer_option(raw.get("answer"), options)
    if answer is None:
        return ValidationResult(reason="its keyed answer does not match an option")
    explanation = _text(raw.get("explanation"))
    problem = _answer_text_problem(explanation)
    if problem:
        return ValidationResult(reason=problem)
    return ValidationResult(
        question=base | {"options": options, "answer": answer, "explanation": explanation or None}
    )


def _validate_subjective(
    raw: dict, code: str, base: dict, profile: SubjectProfile
) -> ValidationResult:
    answer = _text(raw.get("answer"))
    if not answer:
        return ValidationResult(reason="it has no model answer")
    problem = _answer_text_problem(answer)
    if problem:
        return ValidationResult(reason=problem)
    word_range = word_range_for(code, profile)
    if profile.enforce_words and word_range and len(answer.split()) < word_range[0] * 0.4:
        return ValidationResult(reason=f"its answer is far below {word_range[0]} words")

    raw_points = raw.get("marking_points")
    points = [
        point
        for point in (raw_points if isinstance(raw_points, list) else [])
        if isinstance(point, dict) and _text(point.get("point"))
    ]
    if not points:
        return ValidationResult(reason="it has no marking scheme")
    problem = _count_problem(base["question_text"], len(points))
    if problem:
        return ValidationResult(reason=problem)
    marks = _reconcile_marks([point.get("marks") for point in points], base["marks"])
    scheme = [
        {"point": _text(point["point"]), "marks": value}
        for point, value in zip(points, marks, strict=True)
    ]
    return ValidationResult(
        question=base
        | {
            "answer": answer,
            "marking_scheme": scheme,
            "word_limit": word_limit_for(code, profile),
            "explanation": _text(raw.get("explanation")) or None,
        }
    )


def _validate_case(raw: dict, base: dict, *, with_figure: bool = False) -> ValidationResult:
    raw_parts = raw.get("parts")
    if not isinstance(raw_parts, list) or len(raw_parts) < 2:
        return ValidationResult(reason="it has fewer than two sub-questions")
    if len(base["question_text"].split()) < 25:
        return ValidationResult(reason="its passage is too short")
    raw_parts = raw_parts[: len(PART_LABELS)]
    marks = _reconcile_marks(
        [part.get("marks") if isinstance(part, dict) else None for part in raw_parts],
        base["marks"],
    )

    parts = []
    for label, part, part_marks in zip(PART_LABELS, raw_parts, marks, strict=False):
        if not isinstance(part, dict) or not _text(part.get("text")):
            return ValidationResult(reason="one of its sub-questions is empty")
        text = _text(part["text"])
        options = _clean_options(part.get("options"))
        answer = _text(part.get("answer"))
        if options:
            problem = _option_problem(options)
            if problem:
                return ValidationResult(reason=f"a sub-question: {problem}")
            answer = _answer_option(answer, options) or ""
        if not answer:
            return ValidationResult(reason="one of its sub-questions has no answer")
        problem = _student_text_problem(text, is_case=True, with_figure=with_figure)
        if problem:
            return ValidationResult(reason=f"a sub-question: {problem}")
        parts.append(
            {
                "label": label,
                "text": text,
                "marks": part_marks,
                "options": options or None,
                "answer": answer,
            }
        )
    combined = "\n".join(f"{part['label']} {part['answer']}" for part in parts)
    return ValidationResult(question=base | {"answer": combined, "sub_parts": parts})


def validate_item(
    raw: Any,
    code: str,
    difficulty: str,
    profile: SubjectProfile,
    figure_ids: Collection[str] | None = None,
) -> ValidationResult:
    """`figure_ids` is given for image-based questions: the figures the item may name."""
    if not isinstance(raw, dict):
        return ValidationResult(reason="it was not a question object")
    question_text = _text(raw.get("question"))
    if len(question_text) < 10:
        return ValidationResult(reason="its question text is missing or too short")

    kind = FORMATS[code].kind
    with_figure = figure_ids is not None
    figure = str(raw.get("figure") or "").strip().upper()
    if with_figure:
        if figure not in figure_ids:
            return ValidationResult(reason="it does not name one of the figures it was given")
        part_texts = [
            str(part.get("text") or "")
            for part in (raw.get("parts") if isinstance(raw.get("parts"), list) else [])
            if isinstance(part, dict)
        ]
        if not _POINTS_AT_FIGURE.search(" ".join([question_text, *part_texts])):
            if kind != "assertion":
                return ValidationResult(reason="it never refers to its figure")
            # The model writes the two statements alone, however it is asked. CBSE sets such
            # items with this lead-in; the answer check still rejects a figure not needed.
            question_text = f"Observe the figure, then read the two statements.\n{question_text}"
    problem = _student_text_problem(question_text, is_case=kind == "case", with_figure=with_figure)
    if problem:
        return ValidationResult(reason=problem)

    base = {
        "question_text": question_text,
        "question_type": code,
        "difficulty": difficulty.upper(),
        "marks": marks_for(code, profile),
        "answer": "",
        "explanation": None,
        "options": None,
        "marking_scheme": None,
        "word_limit": None,
        "sub_parts": None,
        "cognitive_level": _bloom(raw.get("bloom")),
    }
    if kind in {"objective", "assertion"}:
        result = _validate_objective(raw, code, base)
    elif kind == "case":
        result = _validate_case(raw, base, with_figure=with_figure)
    else:
        result = _validate_subjective(raw, code, base, profile)
    if result.question is not None and difficulty.casefold() == "hard":
        text = result.question["question_text"]
        if _DIRECT_RECALL.search(text) and not _HARD_REASONING.search(text):
            return ValidationResult(reason="it is direct recall, not a genuinely HARD question")
    if result.question is not None:
        problem = _complete_graph_problem(result.question)
        if problem:
            return ValidationResult(reason=problem)
    if result.question is not None:
        # Kept only while the run is checked for repeats; removed before the question leaves.
        result.question |= {
            "_concept": _text(raw.get("concept")),
            "_scenario": _text(raw.get("scenario")),
            "_subtopic": _text(raw.get("subtopic")),
        }
        if with_figure:
            # Every question on one circuit shares its setting; the figure cap limits reuse.
            result.question |= {"_figure": figure, "_scenario": ""}
    return result


_TAG_STOPWORDS = set(
    "a an and the of to in on for with by from at is are its it their his her how why what "
    "that this as student students child children someone person people none example".split()
)
# Words that describe any situation, so they cannot show that two situations are the same.
_GENERIC_SCENARIO_WORDS = set(
    "observation investigation experiment study daily life everyday situation scenario "
    "problem test hypothesis question activity simple common real world "
    # "Scientific exploration" is a theme, not a setting. Matching on it rejected every
    # second question about how science works in introductory chapters (25 Nov 2026).
    "science exploration exploring discovery discovering general process scientist inquiry "
    "curiosity learning asking questions nature world around "
    # Abstract maths labels ("point dividing a line segment") name a concept, not a situation.
    "general point points line lines segment segments dividing divides division vertex vertices "
    "coordinate coordinates plane axis axes fixed equidistant ratio formula given unknown".split()
)
_TAG_NORMALISE = {
    "houseplant": "plant", "plants": "plant", "seeds": "seed", "leaves": "leaf",
    "tyres": "tyre", "tire": "tyre", "tires": "tyre", "pens": "pen", "bulbs": "bulb",
    "scientific": "science", "scientists": "scientist", "observing": "observation",
    "observe": "observation", "observations": "observation", "guess": "hypothesis",
    "guessing": "hypothesis", "hypothesise": "hypothesis", "testing": "test", "tests": "test",
    "sunlight": "light", "sun": "light", "watering": "water", "puzzles": "puzzle",
    "jigsaw": "puzzle", "materials": "material", "steps": "step", "melting": "melt",
}  # fmt: skip


def _tag_terms(tag: str, *, ignore: set[str] = frozenset()) -> set[str]:
    words = re.findall(r"[a-z]+", tag.casefold())
    terms = {_TAG_NORMALISE.get(word, word) for word in words if word not in _TAG_STOPWORDS}
    return terms - ignore


def scenarios_match(first: str, second: str) -> bool:
    """Two situations are the same when half of the shorter one's specific words are shared:
    "wilting houseplant" and "houseplant with yellow leaves" are both a struggling plant."""
    one = _tag_terms(first, ignore=_GENERIC_SCENARIO_WORDS)
    two = _tag_terms(second, ignore=_GENERIC_SCENARIO_WORDS)
    if not one or not two:
        return False
    return len(one & two) / min(len(one), len(two)) >= 0.5


def concepts_match(first: str, second: str) -> bool:
    """Concepts must be nearly identical. In a one-topic chapter most of them mention the
    same theme ("scientific method"), and that alone does not make them repeats."""
    one, two = _tag_terms(first), _tag_terms(second)
    if not one or not two:
        return False
    return len(one & two) / len(one | two) >= 0.75


def repeated_tag(question: dict[str, Any], others: list[dict[str, Any]]) -> str | None:
    """Say which label of an earlier question this one repeats, if any."""
    for other in others:
        if scenarios_match(question.get("_scenario") or "", other.get("_scenario") or ""):
            return f"it reuses the scenario of another question ({other['_scenario']})"
        if concepts_match(question.get("_concept") or "", other.get("_concept") or ""):
            return f"it reuses the concept of another question ({other['_concept']})"
    return None


def subtopic_is_full(question: dict[str, Any], others: list[dict[str, Any]], cap: int) -> bool:
    """Whether `cap` other questions already use this part of the source."""
    terms = _tag_terms(question.get("_subtopic") or "")
    if not terms:
        return False
    used = 0
    for other in others:
        theirs = _tag_terms(other.get("_subtopic") or "")
        if theirs and len(terms & theirs) / len(terms | theirs) >= 0.5:
            used += 1
    return used >= cap


ANSWER_REPEAT_MIN_TERMS = 8
ANSWER_REPEAT_OVERLAP = 0.55


def repeats_an_answer(question: dict[str, Any], others: list[dict[str, Any]]) -> bool:
    """Two written questions whose model answers say the same thing test the same thing."""

    def terms(item: dict[str, Any]) -> set[str]:
        if not item.get("marking_scheme"):
            return set()
        return set(semantic_question_terms(item.get("answer") or ""))

    mine = terms(question)
    for other in others:
        theirs = terms(other)
        smaller = min(len(mine), len(theirs))
        if (
            smaller >= ANSWER_REPEAT_MIN_TERMS
            and len(mine & theirs) / smaller >= ANSWER_REPEAT_OVERLAP
        ):
            return True
    return False


def evidence_in_source(evidence: str, source_text: str) -> bool:
    """Whether the quoted words are really in the source. PDF text breaks words and lines, so
    only letters and digits are compared, and a run of 24 of them is enough."""

    def squash(text: str) -> str:
        return re.sub(r"[\W_]+", "", unicodedata.normalize("NFKC", text).casefold())

    quote, source = squash(evidence), squash(source_text)
    if len(quote) < 15:
        return False
    piece = min(len(quote), 24)
    return any(quote[i : i + piece] in source for i in range(len(quote) - piece + 1))


THEME_TERM_COUNT = 12
_COMMON_WORDS = set(
    "about above after again also always because been before being both could does doing done "
    "down each even every from have having here into just like made make many more most much "
    "must need only other over same should some such than that their them then there these "
    "they thing things this those through very want were what when where which while will "
    "with would your yours reprint page chapter grade class textbook".split()
)


def theme_terms(source_text: str) -> set[str]:
    """The source's most frequent content words. Every question about a one-theme chapter
    uses them ("science", "method", "observe"), so sharing them shows nothing."""
    counts: dict[str, int] = {}
    for word in re.findall(r"[a-z]{4,}", source_text.casefold()):
        if word in _COMMON_WORDS:
            continue
        for term in semantic_question_terms(word):
            counts[term] = counts.get(term, 0) + 1
    ranked = sorted(counts, key=lambda term: counts[term], reverse=True)
    return set(ranked[:THEME_TERM_COUNT])


# Words every question uses whatever it tests. In maths they made a distance question and a
# section-formula question look alike: 35 of 66 different Coordinate Geometry pairs matched.
_TASK_WORDS = set(
    "find show prove calculate determine verify check given point points coordinates coordinate "
    "value values line segment joining join between whose such two three four following figure "
    "units unit answer correct statement true false option options using use following hence "
    "also then each other both where which shown below above form".split()
)


def _content_terms(text: str, ignore: set[str] | frozenset) -> set[str]:
    """The words that say what a question is about. Numbers, single letters (point names,
    variables) and task words are left out: changing them does not change the concept."""
    return {
        term
        for term in semantic_question_terms(text)
        if len(term) > 1 and not term.isdigit() and term not in _TASK_WORDS
    } - ignore


def _concept_overlap(first: str, second: str, ignore: set[str] | frozenset) -> float:
    one, two = _content_terms(first, ignore), _content_terms(second, ignore)
    # Identical content words: the same task with new numbers or point names.
    if one and one == two:
        return 1.0
    shared = len(one & two)
    if shared < 2:
        return 0.0
    return shared / min(len(one), len(two))


_SPELLING_VARIANTS = (
    (re.compile(r"\bmid[\s-]+points?\b", re.IGNORECASE), "midpoint"),
    (re.compile(r"\bx[\s-]+axis\b", re.IGNORECASE), "xaxis"),
    (re.compile(r"\by[\s-]+axis\b", re.IGNORECASE), "yaxis"),
)


def _normalise(text: str) -> str:
    for pattern, replacement in _SPELLING_VARIANTS:
        text = pattern.sub(replacement, text)
    return text


def is_duplicate(
    question_text: str, existing: list[str], *, ignore: set[str] | frozenset = frozenset()
) -> bool:
    text = _normalise(question_text)
    return any(
        question_semantic_similarity(text, _normalise(other)) >= DUPLICATE_THRESHOLD
        or _concept_overlap(text, _normalise(other), ignore) >= 0.4
        for other in existing
    )
