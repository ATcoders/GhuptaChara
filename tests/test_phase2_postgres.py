"""Opt-in real PostgreSQL service test: migrations, transfer and concurrent claims."""
import os
import subprocess
import sys
from datetime import date, datetime, timezone
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest
from sqlalchemy import inspect, select, func
from sqlalchemy.orm import Session

from app.brief import build_brief
from app.db import make_engine
from app.db_transfer import copy_database
from app.models import Article, CollectionRun, Source
from app.scheduling import CollectionUnavailable, HostDeferred, claim_source, lock_owned_source, finish_source, reserve_host
from app.collector import collect_source

pytestmark = pytest.mark.skipif(not os.environ.get("GC_TEST_POSTGRES_URL"),
                                reason="opt-in dedicated, empty PostgreSQL integration database")


def migrate(url, *args):
    subprocess.run([sys.executable, "-m", "alembic", *args],
                   env={**os.environ, "GC_DATABASE_URL": url}, check=True, capture_output=True, text=True)


def test_postgres_upgrade_transfer_brief_and_concurrent_leases(tmp_path):
    target_url = os.environ["GC_TEST_POSTGRES_URL"]
    sqlite_url = f"sqlite:///{tmp_path / 'legacy-copy.db'}"
    pg = make_engine(target_url)
    sqlite = make_engine(sqlite_url)
    try:
        # Never overwrite an existing database. Dedicated service only.
        assert not inspect(pg).get_table_names(), "PostgreSQL integration test requires an empty dedicated database"
        migrate(sqlite_url, "upgrade", "0004")
        with sqlite.begin() as conn:
            # Legacy data is inserted against the actual pre-0005 schema.
            from sqlalchemy import text
            conn.execute(text("INSERT INTO sources(id,name,url,publisher) VALUES(7,'Legacy','https://example.org/rss','Publisher')"))
            conn.execute(text("""INSERT INTO articles(id,source_id,title,canonical_url,collected_at,published_at,
                analysis_version,tone,positive_hits,negative_hits,matched_terms)
                VALUES(42,7,'Trade deal','https://example.org/a','2024-01-02 00:00:00','2024-01-01 12:00:00',
                'keyword-v2','no_signal',0,0,'["trade"]')"""))
            conn.execute(text("INSERT INTO article_topics(article_id,value) VALUES(42,'economy')"))
            conn.execute(text("""INSERT INTO collection_runs(id,source_id,started_at,finished_at,status,found_count,inserted_count,error_count)
                VALUES(5,7,'2024-01-02 00:00:00','2024-01-02 00:00:01','completed',1,1,0)"""))
        migrate(sqlite_url, "upgrade", "head")
        migrate(target_url, "upgrade", "head")
        migrate(target_url, "check")
        counts = copy_database(sqlite, pg)
        assert counts["articles"] == counts["sources"] == counts["collection_runs"] == 1
        with Session(pg) as s:
            assert s.get(Article, 42).canonical_url == "https://example.org/a"
            assert s.get(Source, 7).enabled and not s.get(Source, 7).schedule_enabled
            report = build_brief(s, date(2024, 1, 1), 1)
            assert report["current_total"] == 1 and report["topics"]["economy"]["current"] == 1
        with Session(pg) as s:
            s.add(Source(name="Second", url="https://second.example/rss"))
            s.commit()
            second = s.scalar(select(Source).where(Source.name == "Second"))
            assert second.id > 7
        # Two independently connected transactions compete for the same source.
        barrier = Barrier(2)
        def claim():
            with Session(pg) as s:
                barrier.wait(timeout=5)
                try:
                    return claim_source(s, 7)
                except CollectionUnavailable:
                    return None
        with ThreadPoolExecutor(max_workers=2) as pool:
            pending = [pool.submit(claim), pool.submit(claim)]
            wins = [x.result(timeout=15) for x in pending]
        assert sum(x is not None for x in wins) == 1
        run_id, token, _ = next(x for x in wins if x is not None)
        with Session(pg) as s:
            src = lock_owned_source(s, 7, token)
            run = s.get(CollectionRun, run_id)
            run.status, run.finished_at = "completed", datetime.now(timezone.utc)
            finish_source(src, status="completed", finished=run.finished_at)
            s.commit()
        # Separate-source writes can occur simultaneously without corrupting either.
        barrier = Barrier(2)
        def write(sid):
            with Session(pg) as s:
                barrier.wait(timeout=5)
                body = f"<rss><channel><item><title>Trade</title><link>https://example.org/{sid}</link></item></channel></rss>".encode()
                return collect_source(s, s.get(Source, sid), payload=body).inserted_count
        with ThreadPoolExecutor(max_workers=2) as pool:
            pending = [pool.submit(write, sid) for sid in (7, second.id)]
            assert [x.result(timeout=15) for x in pending] == [1, 1]
        with Session(pg) as s:
            assert s.scalar(select(func.count()).select_from(Article)) == 3
        barrier = Barrier(2)
        def reserve():
            barrier.wait(timeout=5)
            try:
                reserve_host(pg, "example.org")
                return True
            except HostDeferred:
                return False
        with ThreadPoolExecutor(max_workers=2) as pool:
            pending = [pool.submit(reserve), pool.submit(reserve)]
            assert sum(x.result(timeout=15) for x in pending) == 1
        with pytest.raises(ValueError, match="empty"):
            copy_database(sqlite, pg)
    finally:
        sqlite.dispose()
        pg.dispose()
