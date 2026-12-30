"""Source scheduling, durable leases, validators and host rate limits."""
from alembic import op
import sqlalchemy as sa

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade():
    # Additive changes preserve existing source IDs, records and constraints.
    op.add_column("sources", sa.Column("enabled", sa.Boolean(), server_default=sa.true(), nullable=False))
    op.add_column("sources", sa.Column("schedule_enabled", sa.Boolean(), server_default=sa.false(), nullable=False))
    op.add_column("sources", sa.Column("interval_seconds", sa.Integer(), server_default="1800", nullable=False))
    op.add_column("sources", sa.Column("failure_count", sa.Integer(), server_default="0", nullable=False))
    for name in ("next_run_at", "retry_not_before", "last_attempt_at", "lease_until"):
        op.add_column("sources", sa.Column(name, sa.DateTime(timezone=True)))
    for name, size in (("lease_token", 36), ("etag", 1024), ("last_modified", 128), ("validator_url", 2048)):
        op.add_column("sources", sa.Column(name, sa.String(size)))
    # SQLite lacks ADD CONSTRAINT; application validates limits there, and use
    # portable constraints installed on PostgreSQL without rebuilding source FKs.
    if op.get_bind().dialect.name != "sqlite":
        op.create_check_constraint("ck_sources_interval", "sources", "interval_seconds >= 300 AND interval_seconds <= 86400")
        op.create_check_constraint("ck_sources_failures", "sources", "failure_count >= 0")
    op.create_index("ix_sources_due", "sources", ["schedule_enabled", "enabled", "next_run_at"])
    op.create_index("ix_articles_source_collected", "articles", ["source_id", "collected_at"])
    op.add_column("collection_runs", sa.Column("lease_token", sa.String(36)))
    op.add_column("collection_runs", sa.Column("trigger", sa.String(16)))
    op.add_column("collection_runs", sa.Column("http_status", sa.Integer()))
    op.add_column("collection_runs", sa.Column("retry_after_at", sa.DateTime(timezone=True)))
    op.create_index("ix_collection_runs_lease_token", "collection_runs", ["lease_token"])
    op.create_table("host_throttles", sa.Column("host", sa.String(253), primary_key=True),
                    sa.Column("next_request_at", sa.DateTime(timezone=True), nullable=False))
    # Do not activate schedules or infer success history. Recover the known last attempt.
    op.execute(sa.text("UPDATE sources SET last_attempt_at = (SELECT MAX(started_at) FROM collection_runs WHERE source_id = sources.id)"))
    # Known consecutive failed attempts since last completed run; no inferred failures.
    op.execute(sa.text("""UPDATE sources SET failure_count = (SELECT COUNT(*) FROM collection_runs r
        WHERE r.source_id = sources.id AND r.status = 'failed' AND r.id > COALESCE(
        (SELECT MAX(ok.id) FROM collection_runs ok WHERE ok.source_id = sources.id AND ok.status = 'completed'), 0))"""))


def downgrade():
    op.drop_table("host_throttles")
    op.drop_index("ix_collection_runs_lease_token", table_name="collection_runs")
    for name in ("retry_after_at", "http_status", "trigger", "lease_token"):
        op.drop_column("collection_runs", name)
    op.drop_index("ix_articles_source_collected", table_name="articles")
    op.drop_index("ix_sources_due", table_name="sources")
    if op.get_bind().dialect.name != "sqlite":
        op.drop_constraint("ck_sources_interval", "sources", type_="check")
        op.drop_constraint("ck_sources_failures", "sources", type_="check")
    for name in ("validator_url", "last_modified", "etag", "lease_token", "lease_until", "last_attempt_at",
                 "retry_not_before", "next_run_at", "failure_count", "interval_seconds", "schedule_enabled", "enabled"):
        op.drop_column("sources", name)
