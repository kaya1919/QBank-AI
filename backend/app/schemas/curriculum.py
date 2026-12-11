from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

Status = Literal["ACTIVE", "INACTIVE"]


class _CurriculumInput(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)


class SubjectCreate(_CurriculumInput):
    subject_name: str = Field(min_length=1, max_length=100)
    class_name: str = Field(min_length=1, max_length=32)
    code: str | None = Field(default=None, max_length=64)
    order_no: int | None = Field(default=None, ge=0)
    status: Status = "ACTIVE"


class SubjectUpdate(_CurriculumInput):
    subject_name: str | None = Field(default=None, min_length=1, max_length=100)
    class_name: str | None = Field(default=None, min_length=1, max_length=32)
    code: str | None = Field(default=None, max_length=64)
    order_no: int | None = Field(default=None, ge=0)
    status: Status | None = None


class SubjectRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    subject_id: int
    subject_name: str
    class_name: str
    subject_label: str
    code: str | None
    order_no: int | None
    status: str
    chapter_count: int = 0
    source_count: int = 0
    question_count: int = 0
    created_at: datetime
    updated_at: datetime


class ChapterCreate(_CurriculumInput):
    subject_id: int
    chapter_name: str = Field(min_length=1, max_length=200)
    code: str | None = Field(default=None, max_length=64)
    order_no: int | None = Field(default=None, ge=0)
    status: Status = "ACTIVE"


class ChapterUpdate(_CurriculumInput):
    subject_id: int | None = None
    chapter_name: str | None = Field(default=None, min_length=1, max_length=200)
    code: str | None = Field(default=None, max_length=64)
    order_no: int | None = Field(default=None, ge=0)
    status: Status | None = None


class ChapterRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    chapter_id: int
    chapter_name: str
    subject_id: int
    subject_name: str
    subject_label: str
    code: str | None
    order_no: int | None
    status: str
    topic_count: int = 0
    source_count: int = 0
    question_count: int = 0
    created_at: datetime
    updated_at: datetime


class TopicCreate(_CurriculumInput):
    chapter_id: int
    topic_name: str = Field(min_length=1, max_length=200)
    code: str | None = Field(default=None, max_length=64)
    order_no: int | None = Field(default=None, ge=0)
    status: Status = "ACTIVE"


class TopicUpdate(_CurriculumInput):
    chapter_id: int | None = None
    topic_name: str | None = Field(default=None, min_length=1, max_length=200)
    code: str | None = Field(default=None, max_length=64)
    order_no: int | None = Field(default=None, ge=0)
    status: Status | None = None


class TopicRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    topic_id: int
    topic_name: str
    chapter_id: int
    chapter_name: str
    subject_id: int
    subject_name: str
    subject_label: str
    code: str | None
    order_no: int | None
    status: str
    question_count: int = 0
    created_at: datetime
    updated_at: datetime
