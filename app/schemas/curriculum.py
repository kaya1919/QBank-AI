from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class ChapterCreate(BaseModel):
    source_id: str
    name: str = Field(min_length=1, max_length=200)
    code: str | None = Field(default=None, max_length=64)


class ChapterRead(ChapterCreate):
    model_config = ConfigDict(from_attributes=True)

    id: str
    created_at: datetime
    updated_at: datetime


class TopicCreate(BaseModel):
    chapter_id: str
    name: str = Field(min_length=1, max_length=200)
    code: str | None = Field(default=None, max_length=64)


class TopicRead(TopicCreate):
    model_config = ConfigDict(from_attributes=True)

    id: str
    created_at: datetime
    updated_at: datetime

