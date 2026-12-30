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
            None, "keyword-v3", "no_signal")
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


def test_phase3_upgrade_preserves_previous_data(tmp_path):
    import shutil
    from sqlalchemy.orm import Session
    from app.db import make_engine
    from app.models import Article, ResearchCase
    from app.monitor import run_analysis
    path = tmp_path / "phase2.db"
    env = {**os.environ, "GC_DATABASE_URL": f"sqlite:///{path}"}
    def migrate(*args):
        subprocess.run([sys.executable, "-m", "alembic", *args], env=env, check=True, capture_output=True, text=True)
    migrate("upgrade", "0005")
    # Use the actual historical schema rather than current ORM mappings/hooks.
    with sqlite3.connect(path) as con:
        con.execute("INSERT INTO sources(id,name,url) VALUES(1,'Legacy','https://example.org/rss')")
        con.execute("""INSERT INTO articles(id,source_id,title,canonical_url,collected_at,analysis_version,tone,positive_hits,negative_hits,matched_terms)
                    VALUES(1,1,'Trade agreement','https://example.org/old','2024-01-01 00:00:00','keyword-v2','no_signal',0,0,'[]')""")
        con.execute("""INSERT INTO research_cases(id,title,question,hypothesis,query,as_of,days,judgment,confidence,rationale,gaps,status,created_at,updated_at)
                       VALUES(1,'Legacy case','Question','Hypothesis','trade','2024-01-01',7,'','unassessed','','','draft','2024-01-01 00:00:00','2024-01-01 00:00:00')""")
    copied = tmp_path / "phase3-copy.db"
    shutil.copy2(path, copied)
    env["GC_DATABASE_URL"] = f"sqlite:///{copied}"
    migrate("upgrade", "head")
    migrate("check")
    engine = make_engine(env["GC_DATABASE_URL"])
    with Session(engine) as s:
        assert s.get(Article, 1).title == "Trade agreement"
        assert s.get(ResearchCase, 1).title == "Legacy case"
        assert run_analysis(s)["processed"] == 1
    engine.dispose()
    with sqlite3.connect(path) as con:
        assert con.execute("SELECT version_num FROM alembic_version").fetchone()[0] == "0005"
        assert not con.execute("SELECT name FROM sqlite_master WHERE name='stories'").fetchone()


def test_phase4_upgrade_preserves_phase3_watchlist_and_provenance(tmp_path):
    import shutil
    from sqlalchemy.orm import Session
    from app.db import make_engine
    from app.models import Article, Watchlist, AuditEvent
    from app.provenance import content_hash
    path = tmp_path / "phase3.db"
    env = {**os.environ, "GC_DATABASE_URL": f"sqlite:///{path}"}
    def migrate(*args):
        subprocess.run([sys.executable, "-m", "alembic", *args], env=env, check=True, capture_output=True, text=True)
    migrate("upgrade", "0006")
    with sqlite3.connect(path) as con:
        con.execute("INSERT INTO sources(id,name,url) VALUES(1,'Legacy','https://example.org/rss')")
        con.execute("""INSERT INTO articles(id,source_id,title,summary,canonical_url,collected_at,original_url)
                       VALUES(1,1,'Undated','Captured excerpt','https://example.org/old','2024-01-01 00:00:00','https://example.org/old?ref=x')""")
        con.execute("""INSERT INTO watchlists(id,name,rules,revision,created_at,updated_at)
                       VALUES(1,'Legacy watch','{"topics":["economy"]}',1,'2024-01-01 00:00:00','2024-01-01 00:00:00')""")
    copied=tmp_path/"phase4-copy.db"
    shutil.copy2(path,copied)
    env["GC_DATABASE_URL"]=f"sqlite:///{copied}"
    migrate("upgrade","head")
    migrate("check")
    engine=make_engine(env["GC_DATABASE_URL"])
    with Session(engine) as s:
        a=s.get(Article,1)
        assert a.first_seen_at==a.collected_at and a.published_at is None
        assert a.content_sha256==content_hash(a.title,a.summary,a.canonical_url,a.original_url,None)
        assert s.get(Watchlist,1).name=="Legacy watch"
        assert not s.query(AuditEvent).count()  # no invented historical audit actor/events
    engine.dispose()
    with sqlite3.connect(path) as con:
        assert con.execute("SELECT version_num FROM alembic_version").fetchone()[0]=="0006"
