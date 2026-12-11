"""Core data model; application services and endpoints will be added later."""

from datetime import datetime
from uuid import uuid4

from sqlalchemy import DateTime, ForeignKey, Integer, String, Text, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


def new_uuid() -> str:
    return str(uuid4())


class TimestampedModel:
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class CurriculumVersion(TimestampedModel, Base):
    __tablename__ = "curriculum_versions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    code: Mapped[str] = mapped_column(String(100), unique=True, nullable=False)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    academic_session: Mapped[str | None] = mapped_column(String(20))
    status: Mapped[str] = mapped_column(String(30), default="draft", nullable=False)


class Subject(TimestampedModel, Base):
    __tablename__ = "subjects"
    __table_args__ = (UniqueConstraint("curriculum_version_id", "code", name="uq_subject_version_code"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    curriculum_version_id: Mapped[str] = mapped_column(ForeignKey("curriculum_versions.id"), nullable=False)
    code: Mapped[str] = mapped_column(String(50), nullable=False)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    class_level: Mapped[int] = mapped_column(Integer, nullable=False)


class CurriculumUnit(TimestampedModel, Base):
    __tablename__ = "curriculum_units"
    __table_args__ = (UniqueConstraint("subject_id", "code", name="uq_unit_subject_code"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    subject_id: Mapped[str] = mapped_column(ForeignKey("subjects.id"), nullable=False)
    code: Mapped[str] = mapped_column(String(100), nullable=False)
    title: Mapped[str] = mapped_column(String(500), nullable=False)
    sequence: Mapped[int | None] = mapped_column(Integer)


class Topic(TimestampedModel, Base):
    __tablename__ = "topics"
    __table_args__ = (UniqueConstraint("curriculum_unit_id", "code", name="uq_topic_unit_code"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    curriculum_unit_id: Mapped[str] = mapped_column(ForeignKey("curriculum_units.id"), nullable=False)
    code: Mapped[str] = mapped_column(String(100), nullable=False)
    title: Mapped[str] = mapped_column(String(500), nullable=False)


class SourceDocument(TimestampedModel, Base):
    __tablename__ = "source_documents"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    filename: Mapped[str] = mapped_column(String(500), nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    lifecycle_status: Mapped[str] = mapped_column(String(30), default="provisional", nullable=False)
    rights_status: Mapped[str] = mapped_column(String(30), default="unverified", nullable=False)
    storage_key: Mapped[str | None] = mapped_column(String(1000))


class Question(TimestampedModel, Base):
    __tablename__ = "questions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    curriculum_unit_id: Mapped[str] = mapped_column(ForeignKey("curriculum_units.id"), nullable=False)
    current_revision_id: Mapped[str | None] = mapped_column(String(36), unique=True)
    lifecycle_status: Mapped[str] = mapped_column(String(30), default="draft", nullable=False)


class QuestionRevision(TimestampedModel, Base):
    __tablename__ = "question_revisions"
    __table_args__ = (UniqueConstraint("question_id", "revision_number", name="uq_question_revision_number"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    question_id: Mapped[str] = mapped_column(ForeignKey("questions.id"), nullable=False)
    source_document_id: Mapped[str | None] = mapped_column(ForeignKey("source_documents.id"))
    topic_id: Mapped[str | None] = mapped_column(ForeignKey("topics.id"))
    revision_number: Mapped[int] = mapped_column(Integer, nullable=False)
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    question_type: Mapped[str] = mapped_column(String(30), nullable=False)
    marks: Mapped[int] = mapped_column(Integer, nullable=False)
    difficulty: Mapped[str | None] = mapped_column(String(30))
    stem: Mapped[str] = mapped_column(Text, nullable=False)
    answer_key: Mapped[str] = mapped_column(Text, nullable=False)
    rubric: Mapped[str | None] = mapped_column(Text)


class Asset(TimestampedModel, Base):
    __tablename__ = "assets"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    sha256: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    media_type: Mapped[str] = mapped_column(String(100), nullable=False)
    byte_size: Mapped[int] = mapped_column(Integer, nullable=False)
    storage_key: Mapped[str] = mapped_column(String(1000), nullable=False)
    alt_text: Mapped[str] = mapped_column(Text, nullable=False)
    accessible_equivalent: Mapped[str | None] = mapped_column(Text)


class QuestionRevisionAsset(Base):
    __tablename__ = "question_revision_assets"
    __table_args__ = (UniqueConstraint("question_revision_id", "asset_id", name="uq_revision_asset"),)

    question_revision_id: Mapped[str] = mapped_column(ForeignKey("question_revisions.id"), primary_key=True)
    asset_id: Mapped[str] = mapped_column(ForeignKey("assets.id"), primary_key=True)
    display_order: Mapped[int] = mapped_column(Integer, default=0, nullable=False)


class Review(TimestampedModel, Base):
    __tablename__ = "reviews"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    question_revision_id: Mapped[str] = mapped_column(ForeignKey("question_revisions.id"), nullable=False)
    reviewer_id: Mapped[str] = mapped_column(String(255), nullable=False)
    review_type: Mapped[str] = mapped_column(String(30), nullable=False)
    decision: Mapped[str] = mapped_column(String(30), nullable=False)
    notes: Mapped[str | None] = mapped_column(Text)


class Publication(TimestampedModel, Base):
    __tablename__ = "publications"
    __table_args__ = (UniqueConstraint("question_revision_id", "audience", name="uq_publication_revision_audience"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    question_revision_id: Mapped[str] = mapped_column(ForeignKey("question_revisions.id"), nullable=False)
    audience: Mapped[str] = mapped_column(String(50), nullable=False)
    status: Mapped[str] = mapped_column(String(30), default="draft", nullable=False)
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
