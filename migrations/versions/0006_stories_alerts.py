"""Additive story, watchlist and evidence-backed alert schema."""
from alembic import op
import sqlalchemy as sa

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def dt(name, nullable=True):
    return sa.Column(name, sa.DateTime(timezone=True), nullable=nullable)


def upgrade():
    op.create_table("stories",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("anchor_article_id", sa.Integer(), sa.ForeignKey("articles.id"), nullable=False, unique=True),
        sa.Column("anchor_title", sa.String(1000), nullable=False), dt("anchor_event_at", False),
        sa.Column("date_basis", sa.String(16), nullable=False),
        sa.Column("anchor_tokens", sa.JSON(), nullable=False), sa.Column("anchor_topics", sa.JSON(), nullable=False),
        dt("first_seen_at", False), dt("latest_seen_at", False))
    op.create_index("ix_stories_event", "stories", ["date_basis", "anchor_event_at"])
    op.create_index("ix_stories_latest_seen_at", "stories", ["latest_seen_at"])
    op.create_table("story_tokens", sa.Column("story_id", sa.Integer(), sa.ForeignKey("stories.id"), primary_key=True),
                    sa.Column("token", sa.String(80), primary_key=True))
    op.create_index("ix_story_tokens_token", "story_tokens", ["token"])
    op.create_table("story_articles",
        sa.Column("article_id", sa.Integer(), sa.ForeignKey("articles.id"), primary_key=True),
        sa.Column("story_id", sa.Integer(), sa.ForeignKey("stories.id"), nullable=False),
        sa.Column("similarity_bp", sa.Integer(), nullable=False),
        sa.Column("copy_key", sa.String(64)), sa.Column("headline_key", sa.String(64), nullable=False),
        sa.Column("similar_article_id", sa.Integer(), sa.ForeignKey("articles.id")),
        sa.Column("copy_reason", sa.String(48)),
        sa.Column("candidate_limited", sa.Boolean(), server_default=sa.false(), nullable=False))
    op.create_index("ix_story_articles_story_id", "story_articles", ["story_id"])
    op.create_index("ix_story_articles_copy", "story_articles", ["story_id", "copy_key"])
    op.create_index("ix_story_articles_headline", "story_articles", ["story_id", "headline_key"])
    op.create_table("watchlists",
        sa.Column("id", sa.Integer(), primary_key=True), sa.Column("name", sa.String(200), unique=True, nullable=False),
        sa.Column("enabled", sa.Boolean(), server_default=sa.true(), nullable=False),
        sa.Column("rules", sa.JSON(), nullable=False), sa.Column("revision", sa.Integer(), nullable=False),
        dt("created_at", False), dt("updated_at", False), dt("last_evaluated_at"),
        sa.Column("assessment", sa.JSON()), sa.Column("burst_active", sa.Boolean(), server_default=sa.false(), nullable=False),
        dt("last_burst_at"))
    op.create_table("alerts",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("watchlist_id", sa.Integer(), sa.ForeignKey("watchlists.id"), nullable=False),
        sa.Column("kind", sa.String(32), nullable=False), sa.Column("dedupe_key", sa.String(64), unique=True, nullable=False),
        dt("created_at", False), dt("acknowledged_at"),
        sa.Column("rule_snapshot", sa.JSON(), nullable=False), sa.Column("metrics", sa.JSON(), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False))
    op.create_index("ix_alerts_created_at", "alerts", ["created_at"])
    op.create_index("ix_alerts_watchlist_created", "alerts", ["watchlist_id", "created_at"])
    op.create_table("alert_evidence",
        sa.Column("alert_id", sa.Integer(), sa.ForeignKey("alerts.id"), primary_key=True),
        sa.Column("article_id", sa.Integer(), sa.ForeignKey("articles.id"), primary_key=True),
        sa.Column("period", sa.String(16), nullable=False), sa.Column("bucket", sa.Integer()),
        sa.Column("included", sa.Boolean(), nullable=False),
        sa.Column("duplicate_of_id", sa.Integer(), sa.ForeignKey("articles.id")),
        sa.Column("exclusion", sa.String(48)), sa.Column("publisher_group", sa.String(200)),
        sa.Column("captured_article", sa.JSON(), nullable=False))
    op.create_index("ix_alert_evidence_period", "alert_evidence", ["alert_id", "period"])
    op.create_table("analysis_state", sa.Column("key", sa.String(32), primary_key=True),
                    sa.Column("revision", sa.Integer(), nullable=False), dt("updated_at", False))


def downgrade():
    for table in ("analysis_state", "alert_evidence", "alerts", "watchlists", "story_articles", "story_tokens", "stories"):
        op.drop_table(table)
