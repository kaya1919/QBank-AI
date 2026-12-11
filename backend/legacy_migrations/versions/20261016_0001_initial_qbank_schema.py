"""Initial CBSE question bank schema."""

from alembic import op
import sqlalchemy as sa

revision = "20261016_0001"
down_revision = None
branch_labels = None
depends_on = None


def audit_columns() -> list[sa.Column]:
    return [
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("CURRENT_TIMESTAMP"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("CURRENT_TIMESTAMP"), nullable=False),
    ]


def upgrade() -> None:
    op.create_table(
        "curriculum_versions",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("code", sa.String(100), nullable=False, unique=True),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("academic_session", sa.String(20)),
        sa.Column("status", sa.String(30), nullable=False, server_default="draft"),
        *audit_columns(),
    )
    op.create_table(
        "subjects",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("curriculum_version_id", sa.String(36), sa.ForeignKey("curriculum_versions.id"), nullable=False),
        sa.Column("code", sa.String(50), nullable=False),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("class_level", sa.Integer, nullable=False),
        *audit_columns(),
        sa.UniqueConstraint("curriculum_version_id", "code", name="uq_subject_version_code"),
    )
    op.create_table(
        "curriculum_units",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("subject_id", sa.String(36), sa.ForeignKey("subjects.id"), nullable=False),
        sa.Column("code", sa.String(100), nullable=False),
        sa.Column("title", sa.String(500), nullable=False),
        sa.Column("sequence", sa.Integer),
        *audit_columns(),
        sa.UniqueConstraint("subject_id", "code", name="uq_unit_subject_code"),
    )
    op.create_table(
        "topics",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("curriculum_unit_id", sa.String(36), sa.ForeignKey("curriculum_units.id"), nullable=False),
        sa.Column("code", sa.String(100), nullable=False),
        sa.Column("title", sa.String(500), nullable=False),
        *audit_columns(),
        sa.UniqueConstraint("curriculum_unit_id", "code", name="uq_topic_unit_code"),
    )
    op.create_table(
        "source_documents",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("filename", sa.String(500), nullable=False),
        sa.Column("sha256", sa.String(64), nullable=False, unique=True),
        sa.Column("lifecycle_status", sa.String(30), nullable=False, server_default="provisional"),
        sa.Column("rights_status", sa.String(30), nullable=False, server_default="unverified"),
        sa.Column("storage_key", sa.String(1000)),
        *audit_columns(),
    )
    op.create_table(
        "questions",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("curriculum_unit_id", sa.String(36), sa.ForeignKey("curriculum_units.id"), nullable=False),
        sa.Column("current_revision_id", sa.String(36), unique=True),
        sa.Column("lifecycle_status", sa.String(30), nullable=False, server_default="draft"),
        *audit_columns(),
    )
    op.create_table(
        "question_revisions",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("question_id", sa.String(36), sa.ForeignKey("questions.id"), nullable=False),
        sa.Column("source_document_id", sa.String(36), sa.ForeignKey("source_documents.id")),
        sa.Column("topic_id", sa.String(36), sa.ForeignKey("topics.id")),
        sa.Column("revision_number", sa.Integer, nullable=False),
        sa.Column("content_hash", sa.String(64), nullable=False),
        sa.Column("question_type", sa.String(30), nullable=False),
        sa.Column("marks", sa.Integer, nullable=False),
        sa.Column("difficulty", sa.String(30)),
        sa.Column("stem", sa.Text, nullable=False),
        sa.Column("answer_key", sa.Text, nullable=False),
        sa.Column("rubric", sa.Text),
        *audit_columns(),
        sa.UniqueConstraint("question_id", "revision_number", name="uq_question_revision_number"),
    )
    op.create_table(
        "assets",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("sha256", sa.String(64), nullable=False, unique=True),
        sa.Column("media_type", sa.String(100), nullable=False),
        sa.Column("byte_size", sa.Integer, nullable=False),
        sa.Column("storage_key", sa.String(1000), nullable=False),
        sa.Column("alt_text", sa.Text, nullable=False),
        sa.Column("accessible_equivalent", sa.Text),
        *audit_columns(),
    )
    op.create_table(
        "reviews",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("question_revision_id", sa.String(36), sa.ForeignKey("question_revisions.id"), nullable=False),
        sa.Column("reviewer_id", sa.String(255), nullable=False),
        sa.Column("review_type", sa.String(30), nullable=False),
        sa.Column("decision", sa.String(30), nullable=False),
        sa.Column("notes", sa.Text),
        *audit_columns(),
    )
    op.create_table(
        "publications",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("question_revision_id", sa.String(36), sa.ForeignKey("question_revisions.id"), nullable=False),
        sa.Column("audience", sa.String(50), nullable=False),
        sa.Column("status", sa.String(30), nullable=False, server_default="draft"),
        sa.Column("published_at", sa.DateTime(timezone=True)),
        *audit_columns(),
        sa.UniqueConstraint("question_revision_id", "audience", name="uq_publication_revision_audience"),
    )


def downgrade() -> None:
    op.drop_table("publications")
    op.drop_table("reviews")
    op.drop_table("assets")
    op.drop_table("question_revisions")
    op.drop_table("questions")
    op.drop_table("source_documents")
    op.drop_table("topics")
    op.drop_table("curriculum_units")
    op.drop_table("subjects")
    op.drop_table("curriculum_versions")
