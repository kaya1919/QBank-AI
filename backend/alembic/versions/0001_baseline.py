"""Baseline: every table, with numbered keys named after each table.

This replaces the four earlier revisions (kept in backups/2026-11-09_before_mysql). A database
made by those revisions is not upgraded in place; its data is copied into a new database with
`python -m backend.app.db.copy_from_sqlite`.

Revision ID: baseline_2026_11
Revises:
Create Date: 2026-11-09
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import mysql

revision: str = "baseline_2026_11"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _timestamps() -> list[sa.Column]:
    stamp = sa.DateTime(timezone=True).with_variant(mysql.DATETIME(fsp=6), "mysql")
    return [
        sa.Column("created_at", stamp, nullable=False),
        sa.Column("updated_at", stamp, nullable=False),
    ]


def _key(name: str) -> sa.Column:
    return sa.Column(name, sa.Integer(), primary_key=True, autoincrement=True)


def upgrade() -> None:
    op.create_table(
        "subjects",
        _key("subject_id"),
        sa.Column("subject_name", sa.String(100), nullable=False),
        sa.Column("class_name", sa.String(32), nullable=False),
        sa.Column("code", sa.String(64)),
        sa.Column("order_no", sa.Integer()),
        sa.Column("status", sa.String(16), nullable=False),
        *_timestamps(),
        sa.UniqueConstraint("class_name", "subject_name", name="uq_subjects_class_subject_name"),
    )

    op.create_table(
        "chapters",
        _key("chapter_id"),
        sa.Column("subject_id", sa.Integer(), sa.ForeignKey("subjects.subject_id"), nullable=False),
        sa.Column("chapter_name", sa.String(200), nullable=False),
        sa.Column("code", sa.String(64)),
        sa.Column("order_no", sa.Integer()),
        sa.Column("status", sa.String(16), nullable=False),
        *_timestamps(),
        sa.UniqueConstraint("subject_id", "chapter_name", name="uq_chapters_subject_chapter_name"),
    )
    op.create_index("ix_chapters_subject_id", "chapters", ["subject_id"])

    op.create_table(
        "topics",
        _key("topic_id"),
        sa.Column("chapter_id", sa.Integer(), sa.ForeignKey("chapters.chapter_id"), nullable=False),
        sa.Column("topic_name", sa.String(200), nullable=False),
        sa.Column("code", sa.String(64)),
        sa.Column("order_no", sa.Integer()),
        sa.Column("status", sa.String(16), nullable=False),
        *_timestamps(),
        sa.UniqueConstraint("chapter_id", "topic_name", name="uq_topics_chapter_topic_name"),
    )
    op.create_index("ix_topics_chapter_id", "topics", ["chapter_id"])

    op.create_table(
        "sources",
        _key("source_id"),
        sa.Column("file_name", sa.String(255), nullable=False),
        sa.Column("sha256", sa.String(64), nullable=False),
        sa.Column("subject_id", sa.Integer(), sa.ForeignKey("subjects.subject_id"), nullable=False),
        sa.Column("chapter_id", sa.Integer(), sa.ForeignKey("chapters.chapter_id"), nullable=False),
        sa.Column("academic_session", sa.String(32), nullable=False),
        sa.Column("book", sa.String(150)),
        sa.Column("language", sa.String(32), nullable=False),
        sa.Column("lifecycle_status", sa.String(32), nullable=False),
        sa.Column("size_bytes", sa.Integer()),
        sa.Column("page_count", sa.Integer()),
        sa.Column("image_page_count", sa.Integer()),
        *_timestamps(),
        sa.UniqueConstraint("chapter_id", "sha256", name="uq_sources_chapter_sha256"),
    )
    op.create_index("ix_sources_sha256", "sources", ["sha256"])
    op.create_index("ix_sources_subject_id", "sources", ["subject_id"])
    op.create_index("ix_sources_chapter_id", "sources", ["chapter_id"])

    op.create_table(
        "generation_runs",
        _key("generation_run_id"),
        sa.Column("chapter_id", sa.Integer(), sa.ForeignKey("chapters.chapter_id")),
        sa.Column("topic_id", sa.Integer(), sa.ForeignKey("topics.topic_id")),
        sa.Column("source_id", sa.Integer(), sa.ForeignKey("sources.source_id")),
        sa.Column("difficulty", sa.String(16), nullable=False),
        sa.Column("type_counts", sa.JSON(), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("requested_count", sa.Integer(), nullable=False),
        sa.Column("generated_count", sa.Integer(), nullable=False),
        sa.Column("saved_count", sa.Integer(), nullable=False),
        sa.Column("model", sa.String(64), nullable=False),
        sa.Column("context_scope", sa.String(32)),
        sa.Column("context_chars", sa.Integer(), nullable=False),
        sa.Column("api_calls", sa.Integer(), nullable=False),
        sa.Column("input_tokens", sa.Integer(), nullable=False),
        sa.Column("cached_tokens", sa.Integer(), nullable=False),
        sa.Column("output_tokens", sa.Integer(), nullable=False),
        sa.Column("cost_usd", sa.Double(), nullable=False),
        sa.Column("error", sa.Text()),
        *_timestamps(),
    )
    op.create_index("ix_generation_runs_chapter_id", "generation_runs", ["chapter_id"])
    op.create_index("ix_generation_runs_topic_id", "generation_runs", ["topic_id"])
    op.create_index("ix_generation_runs_source_id", "generation_runs", ["source_id"])
    op.create_index("ix_generation_runs_status", "generation_runs", ["status"])

    op.create_table(
        "questions",
        _key("question_id"),
        sa.Column("question_text", sa.Text(), nullable=False),
        sa.Column("question_type", sa.String(16), nullable=False),
        sa.Column("difficulty", sa.String(16), nullable=False),
        sa.Column("marks", sa.Integer(), nullable=False),
        sa.Column("answer", sa.Text(), nullable=False),
        sa.Column("explanation", sa.Text()),
        sa.Column("options", sa.JSON()),
        sa.Column("marking_scheme", sa.JSON()),
        sa.Column("word_limit", sa.Integer()),
        sa.Column("sub_parts", sa.JSON()),
        sa.Column("cognitive_level", sa.String(32)),
        sa.Column("chapter_id", sa.Integer(), sa.ForeignKey("chapters.chapter_id"), nullable=False),
        sa.Column("topic_id", sa.Integer(), sa.ForeignKey("topics.topic_id")),
        sa.Column("source_id", sa.Integer(), sa.ForeignKey("sources.source_id")),
        sa.Column(
            "generation_run_id",
            sa.Integer(),
            sa.ForeignKey("generation_runs.generation_run_id"),
        ),
        *_timestamps(),
        sa.CheckConstraint(
            "question_type IN ('MCQ', 'AR', 'VSA', 'SA_2', 'SA_3', 'SA_4', "
            "'LA_5', 'LA_6', 'LA_8', 'CASE')",
            name="ck_questions_type",
        ),
        sa.CheckConstraint(
            "difficulty IN ('EASY', 'MEDIUM', 'HARD')", name="ck_questions_difficulty"
        ),
        sa.CheckConstraint("marks > 0", name="ck_questions_positive_marks"),
    )
    op.create_index("ix_questions_question_type", "questions", ["question_type"])
    op.create_index("ix_questions_difficulty", "questions", ["difficulty"])
    op.create_index("ix_questions_chapter_id", "questions", ["chapter_id"])
    op.create_index("ix_questions_topic_id", "questions", ["topic_id"])
    op.create_index("ix_questions_source_id", "questions", ["source_id"])
    op.create_index("ix_questions_generation_run_id", "questions", ["generation_run_id"])


def downgrade() -> None:
    for table in ("questions", "generation_runs", "sources", "topics", "chapters", "subjects"):
        op.drop_table(table)
