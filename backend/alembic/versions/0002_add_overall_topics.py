"""Add the automatic Overall topic to every existing chapter.

Revision ID: 0002_overall_topics
Revises: baseline_2026_11
Create Date: 2026-11-10
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0002_overall_topics"
down_revision: str | None = "baseline_2026_11"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        sa.text(
            """
            UPDATE topics
            SET topic_name = 'Overall', code = '__OVERALL__', order_no = 0, status = 'ACTIVE'
            WHERE LOWER(topic_name) = 'overall'
            """
        )
    )
    op.execute(
        sa.text(
            """
            INSERT INTO topics
                (chapter_id, topic_name, code, order_no, status, created_at, updated_at)
            SELECT
                chapters.chapter_id, 'Overall', '__OVERALL__', 0, 'ACTIVE',
                CURRENT_TIMESTAMP, CURRENT_TIMESTAMP
            FROM chapters
            WHERE NOT EXISTS (
                SELECT 1
                FROM topics
                WHERE topics.chapter_id = chapters.chapter_id
                  AND LOWER(topics.topic_name) = 'overall'
            )
            """
        )
    )


def downgrade() -> None:
    # Keep Overall rows that have questions or generation history attached.
    op.execute(
        sa.text(
            """
            DELETE FROM topics
            WHERE code = '__OVERALL__'
              AND NOT EXISTS (
                  SELECT 1 FROM questions WHERE questions.topic_id = topics.topic_id
              )
              AND NOT EXISTS (
                  SELECT 1 FROM generation_runs
                  WHERE generation_runs.topic_id = topics.topic_id
              )
            """
        )
    )
