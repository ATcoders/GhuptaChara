"""Research dossiers, captured evidence, immutable review snapshots, source registry."""
from alembic import op
import sqlalchemy as sa

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("sources", sa.Column("publisher", sa.String(200)))
    op.add_column("sources", sa.Column("source_kind", sa.String(32)))
    op.add_column("sources", sa.Column("permission_url", sa.String(2048)))
    op.add_column("sources", sa.Column("permission_note", sa.Text()))
    op.add_column("sources", sa.Column("reviewed_at", sa.DateTime(timezone=True)))
    op.add_column("sources", sa.Column("review_status", sa.String(32), server_default="unreviewed", nullable=False))
    op.create_table(
        "research_cases", sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("title", sa.String(200), nullable=False),
        sa.Column("question", sa.Text, nullable=False),
        sa.Column("hypothesis", sa.Text, nullable=False),
        sa.Column("query", sa.String(200), nullable=False),
        sa.Column("as_of", sa.Date, nullable=False), sa.Column("days", sa.Integer, nullable=False),
        sa.Column("judgment", sa.Text, nullable=False),
        sa.Column("confidence", sa.String(16), nullable=False),
        sa.Column("rationale", sa.Text, nullable=False),
        sa.Column("gaps", sa.Text, nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_table(
        "research_evidence", sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("case_id", sa.Integer, sa.ForeignKey("research_cases.id"), nullable=False),
        sa.Column("article_id", sa.Integer, sa.ForeignKey("articles.id"), nullable=False),
        sa.Column("assessment", sa.String(16), nullable=False), sa.Column("note", sa.Text, nullable=False),
        sa.Column("captured_article", sa.JSON, nullable=False),
        sa.Column("captured_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("case_id", "article_id", name="uq_case_article"),
    )
    op.create_index("ix_research_evidence_case_id", "research_evidence", ["case_id"])
    op.create_table(
        "research_snapshots", sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("case_id", sa.Integer, sa.ForeignKey("research_cases.id"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("payload", sa.JSON, nullable=False), sa.Column("sha256", sa.String(64), nullable=False),
    )
    op.create_index("ix_research_snapshots_case_id", "research_snapshots", ["case_id"])


def downgrade():
    op.drop_table("research_snapshots")
    op.drop_table("research_evidence")
    op.drop_table("research_cases")
    for name in ("review_status", "reviewed_at", "permission_note", "permission_url", "source_kind", "publisher"):
        op.drop_column("sources", name)
