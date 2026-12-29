"""Source-attributed run health and publication-date index."""
from alembic import op
import sqlalchemy as sa

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table("collection_runs") as batch:
        batch.add_column(sa.Column("source_id", sa.Integer(), nullable=True))
        batch.add_column(sa.Column("error_kind", sa.String(64), nullable=True))
        batch.create_foreign_key("fk_collection_runs_source", "sources", ["source_id"], ["id"])
        batch.create_index("ix_collection_runs_source_id", ["source_id"])
    op.create_index("ix_articles_published_at", "articles", ["published_at"])


def downgrade():
    op.drop_index("ix_articles_published_at", table_name="articles")
    with op.batch_alter_table("collection_runs") as batch:
        batch.drop_index("ix_collection_runs_source_id")
        batch.drop_constraint("fk_collection_runs_source", type_="foreignkey")
        batch.drop_column("error_kind")
        batch.drop_column("source_id")
