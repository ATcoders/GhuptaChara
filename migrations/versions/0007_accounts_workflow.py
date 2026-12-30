"""Add named accounts, provenance, grades, claim history and approval workflow."""
from alembic import op
import sqlalchemy as sa

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None


def upgrade():
    from app.provenance import content_hash
    op.add_column("articles", sa.Column("first_seen_at", sa.DateTime(timezone=True)))
    op.add_column("articles", sa.Column("content_sha256", sa.String(64)))
    conn = op.get_bind()
    articles = sa.Table("articles", sa.MetaData(), autoload_with=conn)
    last = 0
    while True:
        rows = conn.execute(sa.select(articles.c.id, articles.c.title, articles.c.summary,
                                     articles.c.canonical_url, articles.c.original_url, articles.c.published_at,
                                     articles.c.collected_at).where(articles.c.id > last).order_by(articles.c.id).limit(1000)).all()
        if not rows:
            break
        conn.execute(articles.update().where(articles.c.id == sa.bindparam("row_id")).values(
            first_seen_at=sa.bindparam("seen"), content_sha256=sa.bindparam("digest")),
            [{"row_id": r.id, "seen": r.collected_at,
              "digest": content_hash(r.title, r.summary, r.canonical_url, r.original_url, r.published_at)} for r in rows])
        last = rows[-1].id
    # Explicit reviewed revision table definitions (no dependence on future ORM).
    def pk():
        return sa.Column("id", sa.Integer(), primary_key=True)
    def fk(name, table, unique=False):
        return sa.Column(name, sa.Integer(), sa.ForeignKey(table+".id"), nullable=False, unique=unique)
    def string(name, size, **kwargs):
        return sa.Column(name, sa.String(size), nullable=False, **kwargs)
    def txt(name):
        return sa.Column(name, sa.Text(), nullable=False)
    def at():
        return sa.Column("created_at", sa.DateTime(timezone=True), nullable=False)
    def js(name):
        return sa.Column(name, sa.JSON(), nullable=False)
    op.create_table("accounts", pk(), string("username", 64, unique=True), string("password_hash", 256),
                    string("role", 16), sa.Column("enabled", sa.Boolean(), server_default=sa.true(), nullable=False), at())
    op.create_table("auth_throttles", sa.Column("key", sa.String(80), primary_key=True),
                    sa.Column("window", sa.Integer(), nullable=False), sa.Column("attempts", sa.Integer(), nullable=False))
    op.create_table("audit_events", pk(), string("actor", 100), string("action", 16), string("entity", 64),
                    string("entity_id", 100), js("details"), at())
    op.create_table("source_grades", pk(), fk("source_id", "sources"), string("grade", 1), js("captured_source"),
                    txt("reason"), fk("analyst_id", "accounts"), at())
    op.create_table("information_grades", pk(), fk("article_id", "articles"), sa.Column("grade", sa.Integer(), nullable=False),
                    txt("reason"), fk("analyst_id", "accounts"), js("captured_article"), at())
    op.create_table("claims", pk(), fk("case_id", "research_cases"), txt("statement"), fk("analyst_id", "accounts"), at())
    op.create_table("claim_assessments", pk(), fk("claim_id", "claims"), string("status", 16), string("confidence", 16),
                    txt("reason"), js("evidence"), fk("analyst_id", "accounts"), at())
    op.create_table("case_notes", pk(), fk("case_id", "research_cases"), txt("note"), fk("analyst_id", "accounts"), at())
    op.create_table("report_submissions", pk(), fk("case_id", "research_cases"), fk("submitted_by", "accounts"),
                    js("payload"), string("sha256", 64), at())
    op.create_table("report_decisions", pk(), fk("submission_id", "report_submissions", unique=True), fk("reviewer_id", "accounts"),
                    string("status", 16), txt("reason"), at())
    for table, col in (("audit_events", "entity"), ("audit_events", "created_at"), ("source_grades", "source_id"),
                       ("information_grades", "article_id"), ("claims", "case_id"), ("claim_assessments", "claim_id"),
                       ("case_notes", "case_id"), ("report_submissions", "case_id")):
        op.create_index(f"ix_{table}_{col}", table, [col])


def downgrade():
    for table in ("report_decisions", "report_submissions", "case_notes", "claim_assessments", "claims",
                  "information_grades", "source_grades", "audit_events", "auth_throttles", "accounts"):
        op.drop_table(table)
    op.drop_column("articles", "content_sha256")
    op.drop_column("articles", "first_seen_at")
