"""Database tables.

Every table's key is a plain number (1, 2, 3...) named after the table, such as subject_id or
topic_id, and every name column says what it names, such as chapter_name. A column that points
at another table uses that table's key name, so chapters.subject_id joins subjects.subject_id.
"""

from datetime import UTC, datetime

from sqlalchemy import (
    JSON,
    CheckConstraint,
    DateTime,
    Double,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects import mysql
from sqlalchemy.orm import Mapped, mapped_column, relationship

from backend.app.db.base import Base

# MySQL's DATETIME drops fractions of a second unless asked, which would tie rows created in
# the same second and make "newest first" lists unstable.
Timestamp = DateTime(timezone=True).with_variant(mysql.DATETIME(fsp=6), "mysql")


def utc_now() -> datetime:
    return datetime.now(UTC)


class TimestampMixin:
    created_at: Mapped[datetime] = mapped_column(Timestamp, default=utc_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        Timestamp, default=utc_now, onupdate=utc_now, nullable=False
    )


class Subject(TimestampMixin, Base):
    __tablename__ = "subjects"
    __table_args__ = (
        UniqueConstraint("class_name", "subject_name", name="uq_subjects_class_subject_name"),
    )

    subject_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    subject_name: Mapped[str] = mapped_column(String(100), nullable=False)
    class_name: Mapped[str] = mapped_column(String(32), nullable=False)
    code: Mapped[str | None] = mapped_column(String(64))
    order_no: Mapped[int | None] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(16), default="ACTIVE", nullable=False)

    chapters: Mapped[list["Chapter"]] = relationship(back_populates="subject")
    sources: Mapped[list["Source"]] = relationship(back_populates="subject")


class Chapter(TimestampMixin, Base):
    __tablename__ = "chapters"
    __table_args__ = (
        UniqueConstraint("subject_id", "chapter_name", name="uq_chapters_subject_chapter_name"),
    )

    chapter_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    subject_id: Mapped[int] = mapped_column(
        ForeignKey("subjects.subject_id"), nullable=False, index=True
    )
    chapter_name: Mapped[str] = mapped_column(String(200), nullable=False)
    code: Mapped[str | None] = mapped_column(String(64))
    order_no: Mapped[int | None] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(16), default="ACTIVE", nullable=False)

    subject: Mapped[Subject] = relationship(back_populates="chapters")
    topics: Mapped[list["Topic"]] = relationship(back_populates="chapter")
    sources: Mapped[list["Source"]] = relationship(back_populates="chapter")
    questions: Mapped[list["Question"]] = relationship(back_populates="chapter")


class Topic(TimestampMixin, Base):
    __tablename__ = "topics"
    __table_args__ = (
        UniqueConstraint("chapter_id", "topic_name", name="uq_topics_chapter_topic_name"),
    )

    topic_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    chapter_id: Mapped[int] = mapped_column(
        ForeignKey("chapters.chapter_id"), nullable=False, index=True
    )
    topic_name: Mapped[str] = mapped_column(String(200), nullable=False)
    code: Mapped[str | None] = mapped_column(String(64))
    order_no: Mapped[int | None] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(16), default="ACTIVE", nullable=False)

    chapter: Mapped[Chapter] = relationship(back_populates="topics")
    questions: Mapped[list["Question"]] = relationship(back_populates="topic")


class Source(TimestampMixin, Base):
    """A PDF submitted to one chapter. A chapter can have several sources."""

    __tablename__ = "sources"
    __table_args__ = (
        UniqueConstraint("chapter_id", "sha256", name="uq_sources_chapter_sha256"),
    )

    source_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    file_name: Mapped[str] = mapped_column(String(255), nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    subject_id: Mapped[int] = mapped_column(
        ForeignKey("subjects.subject_id"), nullable=False, index=True
    )
    chapter_id: Mapped[int] = mapped_column(
        ForeignKey("chapters.chapter_id"), nullable=False, index=True
    )
    academic_session: Mapped[str] = mapped_column(String(32), default="2026-27", nullable=False)
    book: Mapped[str | None] = mapped_column(String(150))
    language: Mapped[str] = mapped_column(String(32), default="English", nullable=False)
    lifecycle_status: Mapped[str] = mapped_column(String(32), default="ACTIVE", nullable=False)
    size_bytes: Mapped[int | None] = mapped_column(Integer)
    page_count: Mapped[int | None] = mapped_column(Integer)
    image_page_count: Mapped[int | None] = mapped_column(Integer)

    subject: Mapped[Subject] = relationship(back_populates="sources")
    chapter: Mapped[Chapter] = relationship(back_populates="sources")


class GenerationRun(TimestampMixin, Base):
    """One generation request: what was asked for, what came back, what it cost."""

    __tablename__ = "generation_runs"

    generation_run_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    # Nullable so that deleting a chapter or topic later does not erase the cost history.
    chapter_id: Mapped[int | None] = mapped_column(ForeignKey("chapters.chapter_id"), index=True)
    topic_id: Mapped[int | None] = mapped_column(ForeignKey("topics.topic_id"), index=True)
    source_id: Mapped[int | None] = mapped_column(ForeignKey("sources.source_id"), index=True)
    difficulty: Mapped[str] = mapped_column(String(16), nullable=False)
    type_counts: Mapped[dict] = mapped_column(JSON, nullable=False)
    status: Mapped[str] = mapped_column(String(16), default="PLANNED", nullable=False, index=True)
    requested_count: Mapped[int] = mapped_column(Integer, nullable=False)
    generated_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    saved_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    model: Mapped[str] = mapped_column(String(64), nullable=False)
    context_scope: Mapped[str | None] = mapped_column(String(32))
    context_chars: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    api_calls: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    input_tokens: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    cached_tokens: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    output_tokens: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    # Double, not Float: MySQL's FLOAT keeps about 7 digits, too few for small costs added up.
    cost_usd: Mapped[float] = mapped_column(Double, default=0.0, nullable=False)
    error: Mapped[str | None] = mapped_column(Text)


class Question(TimestampMixin, Base):
    """Every response format lives here, as the roadmap's question entity describes."""

    __tablename__ = "questions"
    __table_args__ = (
        CheckConstraint(
            "question_type IN ('MCQ', 'AR', 'VSA', 'SA_2', 'SA_3', 'SA_4', "
            "'LA_5', 'LA_6', 'LA_8', 'CASE')",
            name="ck_questions_type",
        ),
        CheckConstraint(
            "difficulty IN ('EASY', 'MEDIUM', 'HARD')",
            name="ck_questions_difficulty",
        ),
        CheckConstraint("marks > 0", name="ck_questions_positive_marks"),
    )

    question_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    question_text: Mapped[str] = mapped_column(Text, nullable=False)
    question_type: Mapped[str] = mapped_column(String(16), nullable=False, index=True)
    difficulty: Mapped[str] = mapped_column(String(16), nullable=False, index=True)
    marks: Mapped[int] = mapped_column(Integer, nullable=False)
    answer: Mapped[str] = mapped_column(Text, nullable=False)
    explanation: Mapped[str | None] = mapped_column(Text)
    options: Mapped[list[str] | None] = mapped_column(JSON)
    marking_scheme: Mapped[list[dict] | None] = mapped_column(JSON)
    word_limit: Mapped[int | None] = mapped_column(Integer)
    sub_parts: Mapped[list[dict] | None] = mapped_column(JSON)
    cognitive_level: Mapped[str | None] = mapped_column(String(32))
    chapter_id: Mapped[int] = mapped_column(
        ForeignKey("chapters.chapter_id"), nullable=False, index=True
    )
    topic_id: Mapped[int | None] = mapped_column(ForeignKey("topics.topic_id"), index=True)
    source_id: Mapped[int | None] = mapped_column(ForeignKey("sources.source_id"), index=True)
    generation_run_id: Mapped[int | None] = mapped_column(
        ForeignKey("generation_runs.generation_run_id"), index=True
    )

    chapter: Mapped[Chapter] = relationship(back_populates="questions")
    topic: Mapped[Topic | None] = relationship(back_populates="questions")
    images: Mapped[list["QuestionImage"]] = relationship(
        back_populates="question",
        cascade="all, delete-orphan",
        order_by="QuestionImage.order_no",
    )


class QuestionImage(TimestampMixin, Base):
    """A figure printed with a question, cut from a source PDF.

    The PNG itself is a file named by its SHA-256 in the image store, so the same figure used
    by several questions is stored once, and a question keeps its figure even after its
    source PDF is removed."""

    __tablename__ = "question_images"

    question_image_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    question_id: Mapped[int] = mapped_column(
        ForeignKey("questions.question_id", ondelete="CASCADE"), nullable=False, index=True
    )
    sha256: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    width: Mapped[int] = mapped_column(Integer, nullable=False)
    height: Mapped[int] = mapped_column(Integer, nullable=False)
    # Where it came from: "Figure 11.2" on page 5 of the source, and the book's caption.
    figure_label: Mapped[str | None] = mapped_column(String(32))
    caption: Mapped[str | None] = mapped_column(Text)
    source_id: Mapped[int | None] = mapped_column(ForeignKey("sources.source_id"), index=True)
    page_no: Mapped[int | None] = mapped_column(Integer)
    order_no: Mapped[int] = mapped_column(Integer, default=0, nullable=False)

    question: Mapped[Question] = relationship(back_populates="images")
