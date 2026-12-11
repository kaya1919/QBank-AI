from datetime import datetime
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field, model_validator

from backend.question_banks_cbse.formats import (
    ASSERTION_REASON_OPTIONS,
    FORMATS,
    valid_marks,
)


class QuestionType(StrEnum):
    MCQ = "MCQ"
    AR = "AR"
    VSA = "VSA"
    SA_2 = "SA_2"
    SA_3 = "SA_3"
    SA_4 = "SA_4"
    LA_5 = "LA_5"
    LA_6 = "LA_6"
    LA_8 = "LA_8"
    CASE = "CASE"


class Difficulty(StrEnum):
    EASY = "EASY"
    MEDIUM = "MEDIUM"
    HARD = "HARD"


class MarkingPoint(BaseModel):
    point: str = Field(min_length=1)
    marks: float | None = Field(default=None, ge=0)


class SubPart(BaseModel):
    label: str = ""
    text: str = Field(min_length=1)
    marks: float = Field(gt=0)
    options: list[str] | None = None
    answer: str = Field(min_length=1)


class QuestionImageRef(BaseModel):
    """A figure printed with a question. The PNG is served at /api/v1/images/{sha256}."""

    model_config = ConfigDict(from_attributes=True)

    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    width: int = Field(gt=0)
    height: int = Field(gt=0)
    figure_label: str | None = Field(default=None, max_length=32)
    caption: str | None = Field(default=None, max_length=2000)
    source_id: int | None = None
    page_no: int | None = None


class QuestionCreate(BaseModel):
    question_text: str = Field(min_length=1, max_length=12000)
    question_type: QuestionType
    difficulty: Difficulty
    # Left out, it takes the standard marks for the format.
    marks: int | None = Field(default=None, gt=0, le=100)
    answer: str = Field(min_length=1, max_length=12000)
    explanation: str | None = Field(default=None, max_length=10000)
    options: list[str] | None = None
    marking_scheme: list[MarkingPoint] | None = None
    word_limit: int | None = Field(default=None, gt=0, le=5000)
    sub_parts: list[SubPart] | None = None
    cognitive_level: str | None = Field(default=None, max_length=32)
    chapter_id: int
    topic_id: int | None = None
    source_id: int | None = None

    @model_validator(mode="after")
    def validate_format_rules(self) -> "QuestionCreate":
        self.question_text = self.question_text.strip()
        self.answer = self.answer.strip()
        self.explanation = self.explanation.strip() if self.explanation else None

        code = self.question_type.value
        if self.marks is None:
            self.marks = FORMATS[code].marks
        elif not valid_marks(code, self.marks):
            raise ValueError(f"{code} questions must carry {FORMATS[code].marks} marks.")

        if self.question_type == QuestionType.AR and not self.options:
            self.options = list(ASSERTION_REASON_OPTIONS)
        if self.question_type in {QuestionType.MCQ, QuestionType.AR}:
            if not self.options or not 2 <= len(self.options) <= 10:
                raise ValueError("MCQ questions require between 2 and 10 options.")
            normalized_options = [option.strip() for option in self.options]
            if any(not option for option in normalized_options):
                raise ValueError("MCQ options cannot be empty.")
            if len({option.casefold() for option in normalized_options}) != len(normalized_options):
                raise ValueError("MCQ options must be unique.")
            if self.answer not in normalized_options:
                raise ValueError("The MCQ answer must exactly match one of the options.")
            self.options = normalized_options
        elif self.options:
            raise ValueError("Options are only supported for MCQ and Assertion-Reason questions.")
        else:
            self.options = None
        return self


class QuestionUpdate(BaseModel):
    question_text: str | None = Field(default=None, min_length=1, max_length=12000)
    question_type: QuestionType | None = None
    difficulty: Difficulty | None = None
    marks: int | None = Field(default=None, gt=0, le=100)
    answer: str | None = Field(default=None, min_length=1, max_length=12000)
    explanation: str | None = Field(default=None, max_length=10000)
    options: list[str] | None = None
    marking_scheme: list[MarkingPoint] | None = None
    word_limit: int | None = Field(default=None, gt=0, le=5000)
    sub_parts: list[SubPart] | None = None
    cognitive_level: str | None = Field(default=None, max_length=32)
    chapter_id: int | None = None
    topic_id: int | None = None


class QuestionRead(BaseModel):
    """Read shape, kept separate from the input rules so old rows can always be listed."""

    model_config = ConfigDict(from_attributes=True)

    question_id: int
    question_text: str
    question_type: str
    difficulty: str
    marks: int
    answer: str
    explanation: str | None
    options: list[str] | None
    marking_scheme: list[dict] | None
    word_limit: int | None
    sub_parts: list[dict] | None
    cognitive_level: str | None
    chapter_id: int
    chapter_name: str
    subject_id: int
    subject_label: str
    topic_id: int | None
    topic_name: str | None
    source_id: int | None
    images: list[QuestionImageRef] = Field(default_factory=list)
    created_at: datetime
    updated_at: datetime


class QuestionPage(BaseModel):
    items: list[QuestionRead]
    total: int
    limit: int
    offset: int
