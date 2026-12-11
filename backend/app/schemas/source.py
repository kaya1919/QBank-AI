from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator


class SourceCreate(BaseModel):
    """Register a source by hash alone. Normal use goes through POST /sources/upload."""

    file_name: str = Field(min_length=1, max_length=255)
    sha256: str = Field(min_length=64, max_length=64)
    chapter_id: int
    academic_session: str = Field(default="2026-27", min_length=1, max_length=32)
    book: str | None = Field(default=None, max_length=150)
    language: str = Field(default="English", min_length=1, max_length=32)

    @field_validator("sha256")
    @classmethod
    def validate_sha256(cls, value: str) -> str:
        normalized = value.lower()
        if any(character not in "0123456789abcdef" for character in normalized):
            raise ValueError("sha256 must contain exactly 64 hexadecimal characters")
        return normalized


class SourceRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    source_id: int
    file_name: str
    sha256: str
    subject_id: int
    subject_label: str
    chapter_id: int
    chapter_name: str
    academic_session: str
    book: str | None
    language: str
    lifecycle_status: str
    size_bytes: int | None
    page_count: int | None
    image_page_count: int | None
    created_at: datetime
    updated_at: datetime


class SourceUploadResponse(BaseModel):
    source: SourceRead
    already_submitted: bool
    message: str
