"""Initial schema.

Revision ID: 0001
Revises:
"""
from alembic import op
import sqlalchemy as sa

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None

def upgrade():
    op.create_table("sources", sa.Column("id", sa.Integer(), primary_key=True), sa.Column("name", sa.String(200), nullable=False), sa.Column("url", sa.String(2048), nullable=False, unique=True))
    op.create_table("articles", sa.Column("id", sa.Integer(), primary_key=True), sa.Column("source_id", sa.Integer(), sa.ForeignKey("sources.id"), nullable=False), sa.Column("title", sa.String(1000), nullable=False), sa.Column("canonical_url", sa.String(2048), nullable=False), sa.Column("summary", sa.Text()), sa.Column("published_at", sa.DateTime(timezone=True)), sa.Column("collected_at", sa.DateTime(timezone=True), nullable=False), sa.UniqueConstraint("canonical_url", name="uq_articles_canonical_url"))
    op.create_table("collection_runs", sa.Column("id", sa.Integer(), primary_key=True), sa.Column("started_at", sa.DateTime(timezone=True), nullable=False), sa.Column("finished_at", sa.DateTime(timezone=True)), sa.Column("status", sa.String(32), nullable=False), sa.Column("found_count", sa.Integer(), nullable=False), sa.Column("inserted_count", sa.Integer(), nullable=False), sa.Column("error_count", sa.Integer(), nullable=False))

def downgrade():
    op.drop_table("collection_runs")
    op.drop_table("articles")
    op.drop_table("sources")
