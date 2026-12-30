"""Opt-in 100k legacy database upgrade and exact 90-day report benchmark."""
import os
import shutil
import sqlite3
import subprocess
import sys
from datetime import date, timedelta
from time import perf_counter

import pytest
from sqlalchemy.orm import Session

from app.brief import build_brief
from app.db import make_engine


@pytest.mark.skipif(os.environ.get("GC_SCALE_TEST") != "1", reason="opt-in 100k migration benchmark")
def test_100k_legacy_upgrade_and_complete_brief(tmp_path):
    legacy = tmp_path / "legacy.db"
    copy = tmp_path / "upgrade-copy.db"
    def alembic(path, *args):
        subprocess.run([sys.executable, "-m", "alembic", *args], check=True, capture_output=True,
                       env={**os.environ, "GC_DATABASE_URL": f"sqlite:///{path}"})
    alembic(legacy, "upgrade", "0003")
    as_of = date(2024, 6, 30)
    start = as_of - timedelta(days=179)
    titles = ("India China trade tariffs", "Russia diplomatic summit",
              "Climate floods and renewable electricity", "Technology data centre export")
    with sqlite3.connect(legacy) as db:
        db.executemany("INSERT INTO sources(id,name,url,publisher) VALUES(?,?,?,?)",
                       [(i, f"Fixture {i}", f"https://s{i}.example/rss", f"Publisher {i}") for i in range(1, 11)])
        db.executemany("""INSERT INTO articles(id,source_id,title,canonical_url,summary,published_at,collected_at)
                       VALUES(?,?,?,?,?,?,?)""",
                       ((i+1, i%10+1, titles[i%4], f"https://s{i%10+1}.example/{i}", "",
                         str(start + timedelta(days=(i//50000)*90 + i%90))+" 12:00:00",
                         "2024-07-01 00:00:00") for i in range(100000)))
        db.execute("""INSERT INTO articles(id, source_id, title, canonical_url, collected_at)
                   VALUES(100001, 1, 'Undated', 'https://s1.example/undated', '2024-07-01 00:00:00')""")
        db.execute("""INSERT INTO collection_runs(id,source_id,started_at,status,found_count,inserted_count,error_count)
                   VALUES(1,1,'2024-07-01 00:00:00','completed',250,250,0)""")
    shutil.copy2(legacy, copy)
    begin = perf_counter()
    alembic(copy, "upgrade", "head")
    migrate_seconds = perf_counter() - begin
    alembic(copy, "check")
    with sqlite3.connect(copy) as db:
        assert db.execute("SELECT count(*) FROM articles").fetchone()[0] == 100001
        assert db.execute("SELECT title,canonical_url,original_url,analysis_version FROM articles WHERE id=1").fetchone() == (
            titles[0], "https://s1.example/0", None, "keyword-v2")
        assert db.execute("SELECT published_at FROM articles WHERE id=100001").fetchone()[0] is None
        assert db.execute("SELECT skipped_count FROM collection_runs WHERE id=1").fetchone()[0] is None
    with sqlite3.connect(legacy) as db:
        assert db.execute("SELECT version_num FROM alembic_version").fetchone()[0] == "0003"
    engine = make_engine(f"sqlite:///{copy}")
    try:
        times = []
        for _ in range(3):
            with Session(engine) as session:
                begin = perf_counter()
                report = build_brief(session, as_of, 90)
                times.append(perf_counter() - begin)
            assert report["dated_articles_in_windows"] == 100000
            assert report["previous_total"] == report["current_total"] == 50000
            assert report["topics"]["economy"]["current"] == report["topics"]["economy"]["previous"] == 25000
            assert report["undated_articles_excluded"] == 1
            assert report["tone_counts"] == {"no_signal": 50000}
            assert sum(x["articles"] for x in report["daily"]) == 100000
            assert sum(x["topics"].get("economy", 0) for x in report["daily"]) == 50000
            assert report["coverage_explorer"]["co_mentions"][0]["articles"] == 12500
            assert len(report["evidence"]) == 50 and not report["truncated"]
        print(f"100,001 legacy rows migrated in {migrate_seconds:.3f}s; "
              f"100,000 dated rows, three 90-day brief runs: {', '.join(f'{x:.3f}s' for x in times)}")
    finally:
        engine.dispose()
