"""Add question_images: the figures printed with image-based questions.

Revision ID: 0003_question_images
Revises: 0002_overall_topics
Create Date: 2026-11-26
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import mysql

revision: str = "0003_question_images"
down_revision: str | None = "0002_overall_topics"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    stamp = sa.DateTime(timezone=True).with_variant(mysql.DATETIME(fsp=6), "mysql")
    op.create_table(
        "question_images",
        sa.Column("question_image_id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column(
            "question_id",
            sa.Integer(),
            sa.ForeignKey("questions.question_id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("sha256", sa.String(64), nullable=False),
        sa.Column("width", sa.Integer(), nullable=False),
        sa.Column("height", sa.Integer(), nullable=False),
        sa.Column("figure_label", sa.String(32)),
        sa.Column("caption", sa.Text()),
        sa.Column("source_id", sa.Integer(), sa.ForeignKey("sources.source_id")),
        sa.Column("page_no", sa.Integer()),
        sa.Column("order_no", sa.Integer(), nullable=False),
        sa.Column("created_at", stamp, nullable=False),
        sa.Column("updated_at", stamp, nullable=False),
    )
    op.create_index("ix_question_images_question_id", "question_images", ["question_id"])
    op.create_index("ix_question_images_sha256", "question_images", ["sha256"])
    op.create_index("ix_question_images_source_id", "question_images", ["source_id"])


def downgrade() -> None:
    op.drop_table("question_images")
