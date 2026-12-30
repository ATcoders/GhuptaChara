"""Persist versioned analysis and preserve link provenance; backfill existing rows."""
from alembic import op
import sqlalchemy as sa

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None

COLUMNS = (("original_url", sa.String(2048)), ("matching_key", sa.String(64)),
           ("analysis_version", sa.String(32)), ("tone", sa.String(16)),
           ("positive_hits", sa.Integer()), ("negative_hits", sa.Integer()), ("matched_terms", sa.JSON()))


def upgrade():
    from app.coverage import mentions
    from app.intelligence import ANALYSIS_VERSION, analyze
    from app.matching import matching_key

    for name, typ in COLUMNS:
        op.add_column("articles", sa.Column(name, typ))
    op.add_column("collection_runs", sa.Column("skipped_count", sa.Integer()))
    op.create_index("ix_articles_matching_key", "articles", ["matching_key"])
    for name in ("article_topics", "article_mentions"):
        op.create_table(name, sa.Column("article_id", sa.Integer, sa.ForeignKey("articles.id"), primary_key=True),
                        sa.Column("value", sa.String(64), primary_key=True))
        op.create_index(f"ix_{name}_value", name, ["value"])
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
            a = analyze(row.title, row.summary or "", row.canonical_url)
            updates.append({"row_id": row.id, "matching_key": matching_key(row.canonical_url, row.title),
                                "analysis_version": ANALYSIS_VERSION, "tone": a.sentiment, "positive_hits": a.positive_hits,
                                "negative_hits": a.negative_hits, "matched_terms": list(a.evidence_terms)})
            topic_rows.extend({"article_id": row.id, "value": v} for v in a.topics)
            place_rows.extend({"article_id": row.id, "value": v} for v in mentions(row.title, row.summary or ""))
        conn.execute(articles.update().where(articles.c.id == sa.bindparam("row_id"))
                     .values(**{k: sa.bindparam(k) for k in updates[0] if k != "row_id"}), updates)
        if topic_rows:
            conn.execute(topics.insert(), topic_rows)
        if place_rows:
            conn.execute(places.insert(), place_rows)
        last = batch[-1].id


def downgrade():
    op.drop_table("article_mentions")
    op.drop_table("article_topics")
    op.drop_index("ix_articles_matching_key", table_name="articles")
    op.drop_column("collection_runs", "skipped_count")
    for name, _ in reversed(COLUMNS):
        op.drop_column("articles", name)
