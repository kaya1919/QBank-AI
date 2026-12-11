"""Question formats and per-subject paper patterns.

The format codes follow IMPLEMENTATION_ROADMAP.md (MCQ, VSA, SA_2, SA_3, LA_5). AR, CASE and
the 4, 6 and 8 mark answers come from the CBSE Class XII Sample Question Papers for 2026-27,
where History long answers carry 8 marks, Economics long answers 6, and most papers have
case or source-based questions.

This module has no dependencies, so the API schemas and the generator can both import it.
"""

from dataclasses import dataclass, field
from typing import Literal

Kind = Literal["objective", "assertion", "subjective", "case"]

ASSERTION_REASON_OPTIONS = (
    "Both Assertion (A) and Reason (R) are true, and Reason (R) is the correct explanation "
    "of Assertion (A).",
    "Both Assertion (A) and Reason (R) are true, but Reason (R) is not the correct "
    "explanation of Assertion (A).",
    "Assertion (A) is true, but Reason (R) is false.",
    "Assertion (A) is false, but Reason (R) is true.",
)


@dataclass(frozen=True)
class QuestionFormat:
    code: str
    label: str
    short_label: str
    kind: Kind
    marks: int
    word_range: tuple[int, int] | None
    # Planning numbers: expected output tokens per question, and how much source text
    # one question needs. They size the prompt and the output cap, which is what keeps
    # a run cheap, so they stay deliberately tight.
    est_output_tokens: int
    context_chars: int
    rule: str


FORMATS: dict[str, QuestionFormat] = {
    item.code: item
    for item in (
        QuestionFormat(
            "MCQ",
            "Multiple Choice",
            "MCQ",
            "objective",
            1,
            None,
            150,
            500,
            'Exactly four distinct options without letter prefixes. "answer" is the letter of '
            'the correct option. "explanation" is at most 25 words.',
        ),
        QuestionFormat(
            "AR",
            "Assertion-Reason",
            "A-R",
            "assertion",
            1,
            None,
            110,
            500,
            '"question" is two lines: "Assertion (A): ..." then "Reason (R): ...". "answer" is '
            "the letter: A both true and R explains A, B both true but R does not explain A, "
            'C A true and R false, D A false and R true. Vary the keyed letter. "explanation" '
            "is at most 25 words.",
        ),
        QuestionFormat(
            "VSA",
            "Very Short Answer",
            "VSA",
            "subjective",
            1,
            (10, 30),
            90,
            500,
            'A one-line answer. "marking_points" is one point worth 1 mark.',
        ),
        QuestionFormat(
            "SA_2",
            "Short Answer",
            "SA · 2",
            "subjective",
            2,
            (30, 50),
            180,
            700,
            '"answer" is a model answer. "marking_points" total exactly 2 marks; halves allowed.',
        ),
        QuestionFormat(
            "SA_3",
            "Short Answer",
            "SA · 3",
            "subjective",
            3,
            (60, 80),
            250,
            900,
            '"answer" is a model answer. "marking_points" total exactly 3 marks; halves allowed.',
        ),
        QuestionFormat(
            "SA_4",
            "Short Answer",
            "SA · 4",
            "subjective",
            4,
            (80, 100),
            320,
            1000,
            '"answer" is a model answer. "marking_points" total exactly 4 marks; halves allowed.',
        ),
        QuestionFormat(
            "LA_5",
            "Long Answer",
            "LA · 5",
            "subjective",
            5,
            (120, 150),
            430,
            1500,
            '"answer" is a complete model answer. "marking_points" total exactly 5 marks.',
        ),
        QuestionFormat(
            "LA_6",
            "Long Answer",
            "LA · 6",
            "subjective",
            6,
            (100, 150),
            450,
            1600,
            '"answer" is a complete model answer. "marking_points" total exactly 6 marks.',
        ),
        QuestionFormat(
            "LA_8",
            "Long Answer",
            "LA · 8",
            "subjective",
            8,
            (300, 350),
            800,
            2500,
            '"answer" is a complete model answer. "marking_points" total exactly 8 marks.',
        ),
        QuestionFormat(
            "CASE",
            "Case / Source Based",
            "Case",
            "case",
            4,
            None,
            480,
            1500,
            '"question" is a self-contained case or passage of 60 to 120 words. "parts" holds '
            'the sub-questions. Each part has "text", "marks" and "answer"; a part may also '
            'have four "options", and then its "answer" is the letter.',
        ),
    )
}

BASE_FORMATS = ("MCQ", "AR", "VSA", "SA_2", "SA_3", "LA_5", "CASE")
ALL_FORMAT_CODES = tuple(FORMATS)
# A case or source-based item differs by subject: Geography sets 3 marks, English extracts 6.
CASE_MARKS_ALLOWED = range(2, 13)


@dataclass(frozen=True)
class SubjectProfile:
    key: str
    terms: tuple[str, ...]
    blueprint: str
    recommended: tuple[str, ...]
    style: str
    extra_formats: tuple[str, ...] = ()
    word_overrides: dict[str, tuple[int, int]] = field(default_factory=dict)
    case_marks: int = 4
    case_label: str = "Case Based"
    case_note: str = "Use three or four parts whose marks total the item's marks."
    # Numericals have no meaningful word count, so length is checked only when this is set.
    enforce_words: bool = True


_SCIENCE_RECOMMENDED = ("MCQ", "AR", "SA_2", "SA_3", "LA_5", "CASE")

PROFILES: tuple[SubjectProfile, ...] = (
    SubjectProfile(
        key="maths",
        terms=("math",),
        blueprint=(
            "80 marks: 18 MCQ and 2 Assertion-Reason (1 each), 5 VSA (2 each), 6 SA (3 each), "
            "4 LA (5 each), 3 case studies (4 each)."
        ),
        recommended=_SCIENCE_RECOMMENDED,
        style=(
            "Show the key working steps in answers. Prefer applied contexts such as optimisation, "
            "cost and probability from everyday situations."
        ),
        case_note="Use three parts marked 1, 1 and 2, the last needing real working.",
        enforce_words=False,
    ),
    SubjectProfile(
        key="physics",
        terms=("physic",),
        blueprint=(
            "70 marks: 12 MCQ and 4 Assertion-Reason (1 each), 5 questions of 2 marks, "
            "7 of 3 marks, 2 case studies (4 each), 3 long answers (5 each)."
        ),
        recommended=_SCIENCE_RECOMMENDED,
        style=(
            "Use SI units and sensible values. Numericals show formula, substitution and result. "
            "Tie cases to real devices or recent applications."
        ),
        case_note="Use four 1-mark parts: three with options and a final short-answer part.",
        enforce_words=False,
    ),
    SubjectProfile(
        key="chemistry",
        terms=("chem",),
        blueprint=(
            "70 marks: 16 MCQ including 4 Assertion-Reason (1 each), 5 VSA (2 each), 7 SA (3 "
            "each), 2 case or data-based (4 each), 3 LA (5 each)."
        ),
        recommended=_SCIENCE_RECOMMENDED,
        style=(
            "Write balanced equations and correct formulae. Ask for reasons, observations and "
            "conversions, and use small data sets stated in the question."
        ),
        case_note="Use three parts marked 1, 1 and 2, built on stated data or an experiment.",
        enforce_words=False,
    ),
    SubjectProfile(
        key="biology",
        terms=("bio",),
        blueprint=(
            "70 marks: 12 MCQ and 4 Assertion-Reason (1 each), 5 questions of 2 marks, "
            "7 of 3 marks, 2 case-based (4 each), 3 questions of 5 marks."
        ),
        recommended=_SCIENCE_RECOMMENDED,
        style=(
            "Build stems around an observation, an experiment or a clinical situation. Ask for "
            "reasoning rather than bare definitions."
        ),
        case_note="Use three parts marked 1, 1 and 2, built on an observation or an experiment.",
    ),
    SubjectProfile(
        key="economics",
        terms=("econ",),
        blueprint=(
            "80 marks: 20 MCQ including Assertion-Reason (1 each), 4 SA of 3 marks (60-80 words), "
            "6 SA of 4 marks (80-100 words), 4 LA of 6 marks (100-150 words)."
        ),
        recommended=("MCQ", "AR", "SA_3", "SA_4", "LA_6"),
        extra_formats=("SA_4", "LA_6"),
        word_overrides={"SA_3": (60, 80), "SA_4": (80, 100), "LA_6": (100, 150)},
        style=(
            'MCQ stems may use "(Choose the correct option)" or fill-in-the-blank wording. Prefer '
            "Indian policy examples and small hypothetical numerical data."
        ),
    ),
    SubjectProfile(
        key="history",
        terms=("hist",),
        blueprint=(
            "80 marks: 21 MCQ (1 each), 6 SA of 3 marks (60-80 words), 3 LA of 8 marks (300-350 "
            "words), 3 source-based of 4 marks. The 5-mark map question is not generated."
        ),
        recommended=("MCQ", "SA_3", "LA_8", "CASE"),
        extra_formats=("LA_8",),
        word_overrides={"SA_3": (60, 80), "LA_8": (300, 350)},
        case_label="Source Based",
        case_note=(
            "Open with a short extract built only from the source text. Use exactly three parts "
            "marked 1, 1 and 2, the last asking the student to analyse."
        ),
        style=(
            "Use statement-based and pair-matching MCQs. Long answers use Explain, Examine or "
            "Analyse, and draw on evidence from sources."
        ),
    ),
    SubjectProfile(
        key="geography",
        terms=("geog",),
        blueprint=(
            "70 marks: 17 MCQ (1 each), 2 source-based (3 each), 4 SA of 3 marks (80-100 words), "
            "5 LA of 5 marks (120-150 words). The two 5-mark map questions are not generated."
        ),
        recommended=("MCQ", "SA_3", "LA_5", "CASE"),
        word_overrides={"SA_3": (80, 100), "LA_5": (120, 150)},
        case_marks=3,
        case_label="Source Based",
        case_note="Use three 1-mark parts based on a short passage or on data stated in words.",
        style=(
            "Link processes to places in India and the world. State any data in words rather than "
            "relying on a map or a chart."
        ),
    ),
    SubjectProfile(
        key="english",
        terms=("english",),
        blueprint=(
            "80 marks: Reading 22 (two passages), Creative Writing 18 (two tasks of 4 marks in "
            "about 50 words, two of 5 marks in 120-150 words), Literature 40 (extracts of 6 marks "
            "and answers of 2 to 5 marks)."
        ),
        recommended=("MCQ", "SA_2", "SA_4", "LA_5", "CASE"),
        extra_formats=("SA_4",),
        word_overrides={"SA_2": (30, 40), "SA_4": (40, 60), "LA_5": (120, 150)},
        case_marks=6,
        case_label="Extract / Passage Based",
        case_note=(
            "Write an original passage, or a brief paraphrase of the lesson. Never reproduce a "
            "long extract. Use six 1-mark parts mixing completion, options and short answers."
        ),
        style=(
            "Test interpretation, tone and inference rather than plot recall. Writing tasks give a "
            "role, an audience and content cues."
        ),
    ),
)

GENERAL_PROFILE = SubjectProfile(
    key="general",
    terms=(),
    blueprint="",
    recommended=(),
    style="Prefer competency-based questions set in real situations.",
    enforce_words=False,
)


def profile_for(subject_name: str) -> SubjectProfile:
    name = subject_name.casefold()
    for profile in PROFILES:
        if any(term in name for term in profile.terms):
            return profile
    return GENERAL_PROFILE


def marks_for(code: str, profile: SubjectProfile) -> int:
    return profile.case_marks if code == "CASE" else FORMATS[code].marks


def word_range_for(code: str, profile: SubjectProfile) -> tuple[int, int] | None:
    return profile.word_overrides.get(code) or FORMATS[code].word_range


def label_for(code: str, profile: SubjectProfile) -> str:
    return profile.case_label if code == "CASE" else FORMATS[code].label


def word_limit_for(code: str, profile: SubjectProfile) -> int | None:
    word_range = word_range_for(code, profile)
    return word_range[1] if word_range else None


def formats_for_subject(subject_name: str) -> list[dict]:
    """List the formats to offer for a subject, in paper order, for the API and the UI."""
    profile = profile_for(subject_name)
    codes = [
        code for code in ALL_FORMAT_CODES if code in BASE_FORMATS or code in profile.extra_formats
    ]
    return [
        {
            "code": code,
            "label": label_for(code, profile),
            "short_label": FORMATS[code].short_label,
            "kind": FORMATS[code].kind,
            "marks": marks_for(code, profile),
            "word_range": word_range_for(code, profile),
            "recommended": code in profile.recommended,
        }
        for code in codes
    ]


def valid_marks(code: str, marks: int) -> bool:
    if code == "CASE":
        return marks in CASE_MARKS_ALLOWED
    return marks == FORMATS[code].marks
