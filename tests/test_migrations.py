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


def test_phase2_upgrade_preserves_review_and_does_not_schedule(tmp_path):
    path = tmp_path / "previous.db"
    env = {**os.environ, "GC_DATABASE_URL": f"sqlite:///{path}"}
    def alembic(*args):
        subprocess.run([sys.executable, "-m", "alembic", *args], env=env, check=True, capture_output=True)
    alembic("upgrade", "0004")
    with sqlite3.connect(path) as db:
        db.execute("""INSERT INTO sources(id,name,url,review_status,permission_url,permission_note)
                   VALUES(1,'Legacy','https://example.org/rss','approved','https://example.org/terms','Reviewed')""")
        db.executemany("""INSERT INTO collection_runs(id,source_id,started_at,status,found_count,inserted_count,error_count)
                       VALUES(?,1,'2024-01-01 00:00:00',?,0,0,?)""",
                       [(1, "failed", 1), (2, "completed", 0), (3, "failed", 1), (4, "failed", 1)])
    # Upgrade a distinct backup; preserve the original.
    import shutil
    copy = tmp_path / "copy.db"
    shutil.copy2(path, copy)
    env["GC_DATABASE_URL"] = f"sqlite:///{copy}"
    alembic("upgrade", "head")
    alembic("check")
    with sqlite3.connect(copy) as db:
        assert db.execute("SELECT review_status,permission_note,enabled,schedule_enabled,next_run_at,failure_count FROM sources").fetchone() == (
            "approved", "Reviewed", 1, 0, None, 2)
        assert db.execute("SELECT COUNT(*) FROM collection_runs").fetchone()[0] == 4
    with sqlite3.connect(path) as db:
        assert db.execute("SELECT version_num FROM alembic_version").fetchone()[0] == "0004"
