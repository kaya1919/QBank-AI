from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator


class SourceCreate(BaseModel):
    file_name: str = Field(min_length=1, max_length=255)
    sha256: str = Field(min_length=64, max_length=64)
    academic_session: str = Field(min_length=1, max_length=32)
    class_name: str = Field(min_length=1, max_length=32)
    subject: str = Field(min_length=1, max_length=100)
    book: str | None = Field(default=None, max_length=150)
    language: str = Field(default="English", min_length=1, max_length=32)
    lifecycle_status: str = Field(default="ACTIVE", min_length=1, max_length=32)

    @field_validator("sha256")
    @classmethod
    def validate_sha256(cls, value: str) -> str:
        normalized = value.lower()
        if any(character not in "0123456789abcdef" for character in normalized):
            raise ValueError("sha256 must contain exactly 64 hexadecimal characters")
        return normalized


class SourceRead(SourceCreate):
    model_config = ConfigDict(from_attributes=True)

    id: str
    created_at: datetime
    updated_at: datetime

