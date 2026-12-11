"""Link governed assets to immutable question revisions."""

from alembic import op
import sqlalchemy as sa

revision = "20261016_0002"
down_revision = "20261016_0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "question_revision_assets",
        sa.Column("question_revision_id", sa.String(36), sa.ForeignKey("question_revisions.id"), primary_key=True),
        sa.Column("asset_id", sa.String(36), sa.ForeignKey("assets.id"), primary_key=True),
        sa.Column("display_order", sa.Integer, nullable=False, server_default="0"),
        sa.UniqueConstraint("question_revision_id", "asset_id", name="uq_revision_asset"),
    )


def downgrade() -> None:
    op.drop_table("question_revision_assets")
