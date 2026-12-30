"""Add location-assessment history and redacted image inspection records."""
from alembic import op
import sqlalchemy as sa

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "location_assessments",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("story_id", sa.Integer(), sa.ForeignKey("stories.id"), nullable=False),
        sa.Column("region", sa.String(80), nullable=False),
        sa.Column("confidence", sa.String(16), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("analyst_id", sa.Integer(), sa.ForeignKey("accounts.id"), nullable=False),
        sa.Column("citations", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_location_story_region", "location_assessments", ["story_id", "region", "id"])
    op.create_table(
        "image_inspections",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("article_id", sa.Integer(), sa.ForeignKey("articles.id"), nullable=False),
        sa.Column("analyst_id", sa.Integer(), sa.ForeignKey("accounts.id"), nullable=False),
        sa.Column("captured_article", sa.JSON(), nullable=False),
        sa.Column("sha256", sa.String(64), nullable=False),
        sa.Column("pixel_sha256", sa.String(64), nullable=False),
        sa.Column("visual_hash", sa.String(16)),
        sa.Column("format", sa.String(8), nullable=False),
        sa.Column("width", sa.Integer(), nullable=False),
        sa.Column("height", sa.Integer(), nullable=False),
        sa.Column("byte_size", sa.Integer(), nullable=False),
        sa.Column("metadata_clues", sa.JSON(), nullable=False),
        sa.Column("method_version", sa.String(32), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("article_id", "sha256", name="uq_image_article_sha"),
    )
    op.create_index("ix_image_inspections_sha", "image_inspections", ["sha256"])
    op.create_index("ix_image_inspections_pixels", "image_inspections", ["pixel_sha256"])
    op.create_index("ix_image_inspections_article", "image_inspections", ["article_id"])


def downgrade():
    conn = op.get_bind()
    if (conn.scalar(sa.text("SELECT COUNT(*) FROM image_inspections"))
            or conn.scalar(sa.text("SELECT COUNT(*) FROM location_assessments"))):
        raise RuntimeError("Downgrade would discard analyst evidence; restore pre-upgrade backup instead")
    op.drop_index("ix_image_inspections_article", table_name="image_inspections")
    op.drop_index("ix_image_inspections_pixels", table_name="image_inspections")
    op.drop_index("ix_image_inspections_sha", table_name="image_inspections")
    op.drop_table("image_inspections")
    op.drop_index("ix_location_story_region", table_name="location_assessments")
    op.drop_table("location_assessments")
