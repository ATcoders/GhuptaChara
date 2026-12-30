"""Legacy database upgrade regression; migrations rather than create_all."""
import os
import sqlite3
import subprocess
import sys


def test_upgrade_preserves_original_records(tmp_path):
    path = tmp_path / "legacy.db"
    env = {**os.environ, "GC_DATABASE_URL": f"sqlite:///{path}"}

    def alembic(*args):
        subprocess.run([sys.executable, "-m", "alembic", *args], env=env, check=True,
                       capture_output=True, text=True)

    alembic("upgrade", "0001")
    with sqlite3.connect(path) as db:
        db.execute("INSERT INTO sources (id, name, url) VALUES (1, 'Legacy', 'https://example.org/rss')")
        db.execute("""INSERT INTO articles (id, source_id, title, canonical_url, collected_at)
                   VALUES (1, 1, 'Undated', 'https://example.org/article', '2024-01-01 00:00:00')""")
        db.execute("""INSERT INTO collection_runs (id, started_at, status, found_count, inserted_count, error_count)
                   VALUES (1, '2024-01-01 00:00:00', 'completed', 1, 1, 0)""")
    alembic("upgrade", "head")
    with sqlite3.connect(path) as db:
        assert db.execute("SELECT title, published_at FROM articles").fetchone() == ("Undated", None)
        assert db.execute("SELECT status, source_id, error_kind FROM collection_runs").fetchone() == ("completed", None, None)
        assert db.execute("SELECT name FROM sources").fetchone() == ("Legacy",)
        assert db.execute("SELECT original_url, analysis_version, tone FROM articles").fetchone() == (
            None, "keyword-v2", "no_signal")
        assert db.execute("SELECT skipped_count FROM collection_runs").fetchone() == (None,)
    alembic("check")
