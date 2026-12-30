"""Upgrade English analysis and source connectors without changing original evidence."""
from alembic import op
import sqlalchemy as sa

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None


def reclassify(classifier, version, mentions):
    conn = op.get_bind()
    articles = sa.Table("articles", sa.MetaData(), autoload_with=conn)
    topics = sa.Table("article_topics", sa.MetaData(), autoload_with=conn)
    places = sa.Table("article_mentions", sa.MetaData(), autoload_with=conn)
    last = 0
    while True:
        batch = conn.execute(sa.select(articles.c.id, articles.c.title, articles.c.summary,
                                      articles.c.canonical_url).where(articles.c.id > last)
                             .order_by(articles.c.id).limit(1000)).all()
        if not batch:
            break
        updates, topic_rows, place_rows = [], [], []
        for row in batch:
            result = classifier(row.title, row.summary or "", row.canonical_url)
            updates.append({"row_id": row.id, "analysis_version": version,
                            "tone": result.sentiment, "positive_hits": result.positive_hits,
                            "negative_hits": result.negative_hits, "matched_terms": list(result.evidence_terms)})
            topic_rows.extend({"article_id": row.id, "value": v} for v in result.topics)
            place_rows.extend({"article_id": row.id, "value": v} for v in mentions(row.title, row.summary or ""))
        for table in (topics, places):
            conn.execute(table.delete().where(table.c.article_id > last, table.c.article_id <= batch[-1].id))
        conn.execute(articles.update().where(articles.c.id == sa.bindparam("row_id"))
                     .values(**{k: sa.bindparam(k) for k in updates[0] if k != "row_id"}), updates)
        if topic_rows:
            conn.execute(topics.insert(), topic_rows)
        if place_rows:
            conn.execute(places.insert(), place_rows)
        last = batch[-1].id


def upgrade():
    from app.intelligence_v3 import analyze, ANALYSIS_VERSION
    from app.entities_v3 import mentions
    op.add_column("sources", sa.Column("connector_kind", sa.String(16), server_default="rss", nullable=False))
    op.create_table("discovery_records",
                    sa.Column("id", sa.Integer(), primary_key=True),
                    sa.Column("source_id", sa.Integer(), sa.ForeignKey("sources.id"), nullable=False),
                    sa.Column("title", sa.String(1000), nullable=False),
                    sa.Column("canonical_url", sa.String(2048), nullable=False),
                    sa.Column("original_url", sa.String(2048), nullable=False),
                    sa.Column("collected_at", sa.DateTime(timezone=True), nullable=False),
                    sa.Column("discovered_at", sa.DateTime(timezone=True)),
                    sa.Column("content_sha256", sa.String(64), nullable=False),
                    sa.UniqueConstraint("source_id", "canonical_url", name="uq_discovery_source_url"))
    op.create_index("ix_discovery_source_seen", "discovery_records", ["source_id", "collected_at"])
    op.add_column("collection_runs", sa.Column("page_fingerprint", sa.String(64)))
    op.add_column("collection_runs", sa.Column("page_changed", sa.Boolean()))
    reclassify(analyze, ANALYSIS_VERSION, mentions)


def downgrade():
    from app.intelligence_v2 import analyze, ANALYSIS_VERSION
    from app.entities_v2 import mentions
    conn = op.get_bind()
    if conn.scalar(sa.text("SELECT COUNT(*) FROM sources WHERE connector_kind != 'rss'")):
        raise RuntimeError("Downgrade would discard connector provenance; restore the pre-upgrade backup instead")
    if conn.scalar(sa.text("SELECT COUNT(*) FROM discovery_records")):
        raise RuntimeError("Downgrade would discard discovery timestamps; restore the pre-upgrade backup instead")
    reclassify(analyze, ANALYSIS_VERSION, mentions)
    op.drop_column("collection_runs", "page_changed")
    op.drop_column("collection_runs", "page_fingerprint")
    op.drop_index("ix_discovery_source_seen", table_name="discovery_records")
    op.drop_table("discovery_records")
    op.drop_column("sources", "connector_kind")
