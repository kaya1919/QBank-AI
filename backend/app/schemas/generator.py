from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from backend.app.schemas.question import MarkingPoint, QuestionImageRef, QuestionType, SubPart
from backend.question_banks_cbse.formats import ALL_FORMAT_CODES

Level = Literal["easy", "medium", "hard"]


class GeneratorStatus(BaseModel):
    configured: bool
    provider: str = "Google Gemini"
    model: str
    message: str
    usd_to_inr: float = 88.0


class FormatOption(BaseModel):
    code: str
    label: str
    short_label: str
    kind: str
    marks: int
    word_range: tuple[int, int] | None
    recommended: bool


class SubjectFormats(BaseModel):
    subject_label: str
    # The CBSE paper pattern, shown only for Class 12, the class the SQPs describe.
    blueprint: str | None
    formats: list[FormatOption]


class GenerationRequest(BaseModel):
    chapter_id: int
    topic_id: int
    difficulty: Level = "medium"
    number_of_questions: int = Field(ge=1)
    question_type_counts: dict[str, int]
    # A mix of levels instead of one: percentages that add up to 100, such as
    # {"easy": 30, "medium": 20, "hard": 50}. The backend splits every question type by them.
    difficulty_mix: dict[Level, Annotated[int, Field(ge=0, le=100)]] | None = None
    # The exact questions per level and type, for a retry of the missing ones of a mixed run.
    # It takes priority over `difficulty_mix` and `difficulty`.
    difficulty_plan: dict[Level, dict[str, Annotated[int, Field(ge=0)]]] | None = None
    # Questions generated earlier but not saved yet, such as the first part of a run whose
    # missing questions are being generated again. They are avoided like saved ones.
    avoid_questions: list[Annotated[str, StringConstraints(max_length=4000)]] = Field(
        default_factory=list, max_length=200
    )
    # Off for a fresh sample set: questions already saved in the chapter are not avoided,
    # only repeats within this set are. On a short chapter with many saved questions, most
    # new drafts would otherwise be rejected as repeats of saved ones.
    avoid_saved: bool = True
    # How many of each type are image-based: printed with a figure cut from the chapter's PDF.
    # Each count is part of that type's count in question_type_counts, not extra to it.
    image_counts: dict[str, Annotated[int, Field(ge=0)]] = Field(default_factory=dict)

    @model_validator(mode="after")
    def validate_counts(self) -> "GenerationRequest":
        unknown = set(self.question_type_counts) - set(ALL_FORMAT_CODES)
        if unknown:
            raise ValueError(f"Unsupported question types: {', '.join(sorted(unknown))}.")
        if any(count < 0 for count in self.question_type_counts.values()):
            raise ValueError("Question counts cannot be negative.")
        for code, count in self.image_counts.items():
            if count > self.question_type_counts.get(code, 0):
                raise ValueError(
                    f"{count} image-based {code} questions were asked for, but only "
                    f"{self.question_type_counts.get(code, 0)} {code} questions in all."
                )
        self.image_counts = {code: count for code, count in self.image_counts.items() if count}
        allocated = sum(self.question_type_counts.values())
        if allocated != self.number_of_questions:
            raise ValueError(
                f"The question types add up to {allocated}, "
                f"but the total is {self.number_of_questions}."
            )
        if self.difficulty_mix is not None and sum(self.difficulty_mix.values()) != 100:
            raise ValueError(
                f"The difficulty mix adds up to {sum(self.difficulty_mix.values())}%, not 100%."
            )
        if self.difficulty_plan is not None:
            planned: dict[str, int] = {}
            for counts in self.difficulty_plan.values():
                for code, count in counts.items():
                    planned[code] = planned.get(code, 0) + count
            wanted = {code: count for code, count in self.question_type_counts.items() if count}
            if {code: count for code, count in planned.items() if count} != wanted:
                raise ValueError("The difficulty plan does not match the question type counts.")
        return self

    def level_plan(self) -> dict[str, dict[str, int]]:
        """The questions to write at each level, whichever way the levels were chosen."""
        from backend.question_banks_cbse.engine import split_by_difficulty

        if self.difficulty_plan is not None:
            return {
                level: {code: count for code, count in counts.items() if count}
                for level, counts in self.difficulty_plan.items()
                if any(counts.values())
            }
        if self.difficulty_mix is not None:
            return split_by_difficulty(self.question_type_counts, self.difficulty_mix)
        return split_by_difficulty(self.question_type_counts, {self.difficulty: 100})


class GeneratedQuestion(BaseModel):
    question_text: str = Field(min_length=1)
    question_type: QuestionType
    difficulty: str
    marks: int = Field(ge=1, le=100)
    answer: str = Field(min_length=1)
    explanation: str | None = None
    options: list[str] | None = None
    marking_scheme: list[MarkingPoint] | None = None
    word_limit: int | None = None
    sub_parts: list[SubPart] | None = None
    cognitive_level: str | None = None
    images: list[QuestionImageRef] | None = None


class RejectedQuestion(BaseModel):
    type: str
    reason: str


class GenerationUsage(BaseModel):
    input_tokens: int = 0
    cached_tokens: int = 0
    output_tokens: int = 0
    total_tokens: int = 0
    api_calls: int = 0
    cost_usd: float = 0.0
    model: str = ""


class ContextSummary(BaseModel):
    # topic_section: the topic's heading was found in the PDF. keyword_pages: pages that
    # mention the topic. chapter_sample: the topic was not found, so the file was sampled.
    scope: str
    chars: int
    source_total_chars: int
    pages: list[str]
    warnings: list[str]


class GenerationEstimate(BaseModel):
    input_tokens: int
    output_tokens: int
    api_calls: int
    cost_usd: float
    ocr_pages: int
    context: ContextSummary
    # Questions per level and type that the run would ask for.
    difficulty_plan: dict[str, dict[str, int]] = Field(default_factory=dict)
    # Figures on the pages the questions come from, for image-based questions.
    figures_for_topic: int = 0


class FigureRead(BaseModel):
    source_id: int
    file_name: str
    page: int
    label: str
    caption: str
    sha256: str
    width: int
    height: int


class ChapterFigures(BaseModel):
    """The captioned figures found in a chapter's PDFs. `searching` is true while a newly
    submitted PDF is still being searched; ask again in a few seconds."""

    searching: bool
    figures: list[FigureRead]


class GenerationResponse(BaseModel):
    generation_run_id: int
    requested_count: int
    generated_count: int
    questions: list[GeneratedQuestion]
    shortfall: dict[str, int]
    # The same missing questions by level, so "Regenerate missed" keeps the mix.
    shortfall_by_difficulty: dict[str, dict[str, int]] = Field(default_factory=dict)
    # The part of the shortfall that was to be image-based.
    image_shortfall: dict[str, int] = Field(default_factory=dict)
    # How many questions were asked for at each level.
    difficulty_plan: dict[str, dict[str, int]] = Field(default_factory=dict)
    rejected: list[RejectedQuestion]
    usage: GenerationUsage
    context: ContextSummary
    answers_checked: bool = False
    difficulty_checked: bool = False
    warnings: list[str]


class SaveBatchRequest(BaseModel):
    generation_run_id: int | None = None
    chapter_id: int
    topic_id: int
    questions: list[GeneratedQuestion] = Field(min_length=1, max_length=200)


class SaveBatchResponse(BaseModel):
    saved_count: int
    skipped_duplicates: int
    question_ids: list[int]
    by_type: dict[str, int]


class GenerationRunRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    generation_run_id: int
    chapter_name: str | None = None
    topic_name: str | None = None
    subject_label: str | None = None
    difficulty: str
    type_counts: dict[str, int]
    status: str
    requested_count: int
    generated_count: int
    saved_count: int
    model: str
    context_scope: str | None
    context_chars: int
    api_calls: int
    input_tokens: int
    cached_tokens: int
    output_tokens: int
    cost_usd: float
    error: str | None
    created_at: datetime
