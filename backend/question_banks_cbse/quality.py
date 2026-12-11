"""Deterministic quality rules for generated CBSE/NEET MCQs.

The language model and QC pass remain useful for subject-matter review, but
these checks are the final non-negotiable gate before a question reaches the
database.
"""

from __future__ import annotations

import re

SELF_CORRECTION_PATTERNS = (
    r"\bno[,;:]?\s+this\s+is\s+(?:in)?correct\b",
    r"\blet me re[ -]?check\b",
    r"\blet me re[ -]?evaluate\b",
    r"\blet me re[ -]?examine\b",
    r"\blet'?s assume\b",
    r"\bif (?:we are )?forced to choose\b",
    r"\bmaybe (?:the )?(?:source|question|problem) intended\b",
    r"\bthere (?:seems|appears) to be (?:an? )?(?:error|issue|mismatch|discrepancy)\b",
)

SOURCE_REFERENCE_PATTERNS = (
    r"\bpdf\b",
    r"\bsource material\b",
    r"\bprovided (?:material|text|source)\b",
    r"\btextbook\b",
    r"\bchapter\b",
    r"\bpage\s+\d+\b",
    r"\bfig(?:ure)?\.?\s*\d+(?:\.\d+)*\b",
    r"\b(?:the|this|above) (?:figure|diagram|image|table)\b",
)

# These references expose the PDF's internal layout to students. They are
# invalid even when the referenced paragraph/page exists in the source.
STUDENT_INTERNAL_REFERENCE_PATTERNS = (
    r"\bparagraphs?\b",
    r"\bpages?\s+\d+\b",
    r"\blines?\s+\d+\b",
    r"\bsections?\s+\d+\b",
    r"\bchunks?\b",
    r"\baccording to the (?:passage|text|extract) above\b",
    r"\bin the (?:passage|text|extract) above\b",
)

# Student-facing content must state the fact directly. It must not narrate
# the act of consulting the lesson or PDF. The lesson title itself remains
# allowed when it is needed to make context clear.
STUDENT_SOURCE_NARRATION_PATTERNS = (
    r"\b(?:the|this|that)\s+text\s+(?:says|states|explains|mentions|describes|shows|tells|suggests|emphasizes)\b",
    r"\b(?:the|this|that)\s+(?:passage|extract|source)\s+(?:says|states|explains|mentions|describes|shows|tells|suggests|emphasizes)\b",
    r"\baccording\s+to\s+(?:the\s+)?(?:text|passage|extract|source)\b",
    r"\b(?:the|this|that)\s+lesson\s+(?:says|states|explains|mentions|describes|shows|tells)\b",
    r"\bas\s+(?:the\s+)?(?:text|passage|lesson)\s+(?:says|states|explains|mentions|describes|shows)\b",
    r"\busing examples from (?:the|this) text\b",
)

BEFORE_YOU_READ_PATTERNS = (
    r"\bbefore\s+you\s+read\b",
    r"\bbefore-reading\b",
    r"\bpre[- ]reading\s+(?:section|activity|question|exercise)\b",
)

IMAGE_DEPENDENCY_PATTERNS = (
    r"\b(?:table|figure|diagram|graph)\s*\d+(?:\.\d+)*\b",
    r"\baccording to (?:the )?(?:above )?(?:figure|graph|diagram|image|table)\b",
    r"\bfrom (?:the )?(?:above )?(?:figure|graph|diagram|image|table)\b",
    r"\brefer to (?:the )?(?:above )?(?:figure|graph|diagram|image|table)\b",
    r"\b(?:see|shown in) (?:the )?(?:above )?(?:figure|graph|diagram|image|table)\b",
    r"\b(?:figure|graph|diagram|image|table) shown (?:above|below|elsewhere)\b",
    r"\b(?:the|this) (?:above )?(?:figure|graph|diagram|image|table) (?:shown|given|provided|displayed)\b",
    r"\bin the above (?:figure|graph|diagram|image|table)\b",
    r"\bfrom (?:the )?line\s+[A-Z]{2}\b",
    r"\bfig(?:ure)?\.?\s*\d+(?:\.\d+)*\b",
)

DISALLOWED_EXPLANATION_LABELS = (
    "answer",
    "key concept",
    "quick method",
    "common mistake",
    "solution approach",
)

_DIRECT_QUESTION_RE = re.compile(
    r"\b(?:what (?:is|does)|which (?:term|quantity|statement)|define|represents?)\b",
    re.IGNORECASE,
)


def normalize_match_text(value) -> str:
    return re.sub(r"\s+", " ", str(value or "").strip()).casefold()


def has_image_dependency(question) -> bool:
    text = str(question or "")
    return any(re.search(pattern, text, re.IGNORECASE) for pattern in IMAGE_DEPENDENCY_PATTERNS)


def explanation_format_errors(explanation) -> list[str]:
    text = str(explanation or "").strip()
    errors = []
    if not text:
        return ["Explanation is missing."]

    if any(re.search(pattern, text, re.IGNORECASE) for pattern in SELF_CORRECTION_PATTERNS):
        errors.append("Explanation contains AI self-correction or forced-assumption text.")
    if any(re.search(pattern, text, re.IGNORECASE) for pattern in SOURCE_REFERENCE_PATTERNS):
        errors.append("Explanation refers to source material instead of being self-contained.")
    if re.search(r"```|^\s*#{1,6}\s|\*\*|[✅✓❌⚠️📌⚡]", text, re.MULTILINE):
        errors.append("Explanation contains headings, Markdown emphasis, or emojis.")
    if any(
        re.search(rf"(?:^|\n)\s*{re.escape(label)}\s*:", text, re.IGNORECASE)
        for label in DISALLOWED_EXPLANATION_LABELS
    ):
        errors.append("Explanation contains a disallowed label.")

    paragraphs = [part for part in re.split(r"\n\s*\n", text) if part.strip()]
    if len(paragraphs) > 2:
        errors.append("Explanation has more than two paragraphs.")
    return errors


def physics_concept_errors(question, correct_answer) -> list[str]:
    """Validate direct graph-concept questions with unambiguous wording."""
    stem = normalize_match_text(question).replace("–", "-").replace("—", "-")
    answer = normalize_match_text(correct_answer)
    errors = []

    mappings = (
        (("slope", "position-time"), ("velocity",), "The slope of a position-time graph is velocity."),
        (("slope", "velocity-time"), ("acceleration",), "The slope of a velocity-time graph is acceleration."),
        (("area", "velocity-time"), ("displacement",), "The area under a velocity-time graph is displacement."),
        (("area", "force-time"), ("impulse",), "The area under a force-time graph is impulse."),
    )
    canonical_stem = stem.replace("position time", "position-time").replace("velocity time", "velocity-time").replace("force time", "force-time")
    for required_stem, required_answers, message in mappings:
        if all(token in canonical_stem for token in required_stem):
            if not any(token in answer for token in required_answers):
                errors.append(message)

    if "horizontal" in canonical_stem and "velocity-time" in canonical_stem:
        if not (
            "constant velocity" in answer
            or "zero acceleration" in answer
            or ("constant" in answer and "zero" in answer and "acceleration" in answer)
        ):
            errors.append("A horizontal velocity-time graph means constant velocity and zero acceleration.")

    if "horizontal" in canonical_stem and "position-time" in canonical_stem:
        if not (
            "constant position" in answer
            or "at rest" in answer
            or "rest" == answer
            or "zero velocity" in answer
        ):
            errors.append("A horizontal position-time graph means constant position or rest.")
    return errors


def validate_mcq(entry, expected_difficulty=None) -> list[str]:
    errors = []
    question = str(entry.get("question") or "").strip()
    options = [str(option or "").strip() for option in (entry.get("options") or [])]
    correct_answer = str(entry.get("correct_answer") or "").strip()
    student_text = " ".join([question, *options, str(entry.get("explanation") or "")])
    if any(re.search(pattern, student_text, re.IGNORECASE) for pattern in BEFORE_YOU_READ_PATTERNS):
        errors.append("Question must use poem content, not the 'Before You Read' activity.")
    if any(re.search(pattern, student_text, re.IGNORECASE) for pattern in STUDENT_SOURCE_NARRATION_PATTERNS):
        errors.append("Question, options, and explanation must state the lesson fact directly, without narrating what the text says or explains.")
    if any(re.search(pattern, student_text, re.IGNORECASE) for pattern in STUDENT_INTERNAL_REFERENCE_PATTERNS):
        errors.append("Question contains a paragraph, page, line, section, chunk, or passage reference unavailable to students.")

    if not question:
        errors.append("Question is missing.")
    elif has_image_dependency(question):
        errors.append("Question depends on an unseen figure, graph, diagram, image, table, or line.")

    if len(options) != 4:
        errors.append("A single-correct MCQ must have exactly four options.")
    else:
        normalized_options = [normalize_match_text(option) for option in options]
        if any(not option for option in normalized_options):
            errors.append("Options cannot be empty.")
        if len(set(normalized_options)) != 4:
            errors.append("All four options must be unique.")

        exact_matches = [index for index, option in enumerate(options) if option == correct_answer]
        if len(exact_matches) != 1:
            errors.append("correct_answer must exactly equal one and only one option.")

    errors.extend(explanation_format_errors(entry.get("explanation")))
    errors.extend(physics_concept_errors(question, correct_answer))

    difficulty = normalize_match_text(expected_difficulty or entry.get("difficulty"))
    if difficulty in {"hard", "difficult", "3"} and _DIRECT_QUESTION_RE.search(question):
        word_count = len(re.findall(r"\b\w+\b", question))
        has_calculation_data = bool(re.search(r"\d", question))
        if word_count < 30 and not has_calculation_data:
            errors.append("A direct definition or recall question cannot be labelled hard.")

    return errors


_SEMANTIC_STOPWORDS = {
    "a", "an", "and", "are", "at", "be", "by", "do", "does", "following", "for",
    "from", "given", "in", "is", "it", "of", "on", "quantity", "represent",
    "represents", "the", "to", "what", "which", "with", "why", "how", "describe",
    "explain", "imagine", "statement", "student", "best", "most", "role", "quality",
    "fundamental", "required", "journey", "terms", "answer", "option", "fits",
    "as", "our", "this", "you", "your",
}


_SEMANTIC_NORMALIZATIONS = {
    "fertilisation": "fertilization",
    "gametes": "gamete",
    "ova": "ovum",
    "sperms": "sperm",
    "mitochondria": "mitochondrion",
    "embryos": "embryo",
    "chromosomes": "chromosome",
    "organisms": "organism",
    "animals": "animal",
    "processes": "method",
    "antibiotics": "antibiotic",
    "bacteria": "bacterium",
    "bacterial": "bacterium",
    "viruses": "virus",
    "viral": "virus",
    "colds": "cold",
    "influenza": "flu",
    "scientific": "science",
    "discoveries": "discovery",
    "observations": "observation",
    "understanding": "understand",
    "tyres": "tyre",
    "tires": "tyre",
    "tire": "tyre",
    "puzzles": "puzzle",
    "process": "method",
    "figure": "find",
}


def semantic_question_signature(question):
    """A conservative bag-of-terms signature for close conceptual rewrites."""
    text = normalize_match_text(question)
    replacements = {
        "v-t": "velocity time",
        "velocity-time": "velocity time",
        "x-t": "position time",
        "position-time": "position time",
        "f-t": "force time",
        "force-time": "force time",
        "rate of change": "slope",
        "indicate": "represent",
        "indicates": "represent",
        "shown": "",
        "graph": "graph",
    }
    for source, replacement in replacements.items():
        text = text.replace(source, replacement)
    terms = [
        term for term in re.findall(r"[a-z0-9]+", text)
        if term not in _SEMANTIC_STOPWORDS
    ]
    return ("semantic_question", *sorted(terms))


def semantic_question_terms(question) -> set[str]:
    """Return normalized content words used by the deterministic duplicate gate."""
    return {
        _SEMANTIC_NORMALIZATIONS.get(term, term)
        for term in semantic_question_signature(question)[1:]
    }


def question_semantic_similarity(first, second) -> float:
    """Conservative token-overlap score for obvious near-rewrites.

    This is deliberately only a first gate. The generator also performs an LLM
    batch review because a token metric cannot reliably identify every
    paraphrase of the same learning objective.
    """
    first_terms = semantic_question_terms(first)
    second_terms = semantic_question_terms(second)
    if not first_terms or not second_terms:
        return 0.0
    overlap = len(first_terms & second_terms)
    union = len(first_terms | second_terms)
    return overlap / union if union else 0.0


def question_concept_similarity(first, second) -> float:
    """Overlap coefficient for the core terms of differently worded learning objectives."""
    first_terms = semantic_question_terms(first)
    second_terms = semantic_question_terms(second)
    if not first_terms or not second_terms:
        return 0.0
    overlap = len(first_terms & second_terms)
    if overlap < 2:
        return 0.0
    return overlap / min(len(first_terms), len(second_terms))


def mcqs_same_concept(first, second, threshold=0.72) -> bool:
    """Catch repeated answers to the same question even when stems are padded.

    The answer check is deliberately paired with stem overlap so questions
    sharing a short answer but testing different relationships can survive.
    """
    stem_similarity = question_semantic_similarity(
        first.get("question"), second.get("question")
    )
    if stem_similarity >= threshold:
        return True
    first_answer = semantic_question_terms(first.get("correct_answer"))
    second_answer = semantic_question_terms(second.get("correct_answer"))
    if not first_answer or not second_answer:
        return False
    answer_similarity = len(first_answer & second_answer) / len(first_answer | second_answer)
    answer_contained = (
        min(len(first_answer), len(second_answer)) >= 2
        and (first_answer <= second_answer or second_answer <= first_answer)
    )
    return (
        (answer_similarity >= 0.8 and stem_similarity >= 0.22)
        or (answer_similarity >= 0.6 and stem_similarity >= 0.25)
        or (answer_similarity >= 0.25 and stem_similarity >= 0.24)
        or (answer_contained and stem_similarity >= 0.1)
    )


def filter_near_duplicate_questions(items, threshold=0.72):
    """Keep the first question and reject later lexical near-duplicates."""
    kept = []
    duplicates = []
    for item in items:
        question = str(item.get("question") or "")
        if any(mcqs_same_concept(item, saved, threshold) for saved in kept):
            duplicates.append(item)
            continue
        kept.append(item)
    return kept, duplicates
