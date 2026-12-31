"""Opt-in real PostgreSQL service test: migrations, transfer and concurrent claims."""
import os
import subprocess
import sys
from datetime import date, datetime, timezone
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest
from sqlalchemy import inspect, select, func
from sqlalchemy.orm import Session, sessionmaker

from app.brief import build_brief
from app.db import make_engine
from app.db_transfer import copy_database
from app.models import Account, Alert, AlertEvidence, Article, CollectionRun, DiscoveryRecord, Source, StoryArticle, Watchlist, SourceGrade, LocationAssessment, ImageInspection
from app import auth
from app.config import settings
from app.api import get_session
from app.main import app
from test_phase4 import seed as seed_workflow, client as workflow_client, post as workflow_post, submission as submission_input, PASSWORD
from app.monitor import run_analysis
from app.watchlists import Rules
from test_phase3 import NOW, seed_burst
from app.scheduling import CollectionUnavailable, HostDeferred, claim_source, lock_owned_source, finish_source, reserve_host
from app.collector import collect_source

pytestmark = pytest.mark.skipif(not os.environ.get("GC_TEST_POSTGRES_URL"),
                                reason="opt-in dedicated, empty PostgreSQL integration database")


def migrate(url, *args):
    subprocess.run([sys.executable, "-m", "alembic", *args],
                   env={**os.environ, "GC_DATABASE_URL": url}, check=True, capture_output=True, text=True)


def test_postgres_upgrade_transfer_brief_and_concurrent_leases(tmp_path, monkeypatch):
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
        with Session(sqlite) as s:
            seed_burst(s)
            assert run_analysis(s, now=NOW)["alerts_created"] == 1
            account = Account(username="transfer-admin", role="admin", password_hash=auth.password_hash(PASSWORD))
            s.add(account)
            s.flush()
            s.add(SourceGrade(source_id=7, grade="F", reason="Legacy source not assessed", analyst_id=account.id,
                              captured_source={"id":7,"name":"Legacy"}))
            from app.connectors import gdelt_url
            import json
            gdelt = Source(name="Discovery", url=gdelt_url("trade"), connector_kind="gdelt",
                          review_status="approved", permission_url="https://example.org/terms", permission_note="Fixture")
            s.add(gdelt)
            s.commit()
            collect_source(s, gdelt, payload=json.dumps({"articles": [{"title": "Trade discovery",
                          "url": "https://example.org/a", "language": "English", "seendate": "20240101T120000Z"}]}).encode())
            from app.visual import brief_evidence
            from app.image_clues import inspect_image
            from test_phase6 import image_bytes
            article = s.scalar(select(Article).where(Article.title == "India trade council examines new export rules"))
            assessment = LocationAssessment(story_id=s.get(StoryArticle, article.id).story_id, region="India",
                                            confidence="low", reason="Synthetic cited mention", analyst_id=account.id,
                                            citations=[brief_evidence(article)])
            s.add(assessment)
            s.add(ImageInspection(article_id=article.id, analyst_id=account.id, captured_article=brief_evidence(article),
                                  **inspect_image(image_bytes(), "image/png")))
            s.commit()
        migrate(target_url, "upgrade", "head")
        migrate(target_url, "check")
        counts = copy_database(sqlite, pg)
        assert counts["articles"] == counts["story_articles"] == 13
        assert counts["sources"] == 8 and counts["collection_runs"] == 2
        assert counts["discovery_records"] == 1
        assert counts["location_assessments"] == counts["image_inspections"] == 1
        assert counts["watchlists"] == counts["alerts"] == 1 and counts["alert_evidence"] == 10
        assert counts["accounts"] == counts["source_grades"] == 1 and counts["audit_events"] > 0
        with Session(pg) as s:
            assert s.scalar(select(DiscoveryRecord)).canonical_url == "https://example.org/a"
            assert s.scalar(select(LocationAssessment)).region == "India"
            assert s.scalar(select(ImageInspection)).metadata_clues["recognized_editing_software"] == ["Photoshop"]
            from app.visual import visual_snapshot
            visual = visual_snapshot(s, as_of=NOW.date(), days=7)
            assert any(p["region"] == "India" and p["basis"] == "analyst_assessment" for p in visual["locations"])
            assert s.get(Article, 42).canonical_url == "https://example.org/a"
            assert s.get(Article, 42).content_sha256 and s.get(Article, 42).first_seen_at
            assert s.get(SourceGrade, 1).grade == "F"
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
            assert s.scalar(select(func.count()).select_from(Article)) == 15
            assert s.scalar(select(func.count()).select_from(AlertEvidence)) == 10
            s.add(Watchlist(name="Second watch", rules=Rules(topics=["economy"]).model_dump()))
            s.commit()
        analysis_gate = Barrier(2)
        def analyze():
            with Session(pg) as s:
                analysis_gate.wait(timeout=5)
                return run_analysis(s, now=NOW)
        with ThreadPoolExecutor(max_workers=2) as pool:
            pending = [pool.submit(analyze) for _ in range(2)]
            results = [x.result(timeout=20) for x in pending]
        assert sum(x["processed"] for x in results) == 2
        assert sum(x["alerts_created"] for x in results) == 1
        with Session(pg) as s:
            assert s.scalar(select(func.count()).select_from(StoryArticle)) == 15
            assert s.scalar(select(func.count()).select_from(Alert)) == 2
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
        # Real named-account authorization and release, plus shared PostgreSQL throttle.
        with Session(pg) as s:
            case_id, article_ids, _ = seed_workflow(s)
        factory = sessionmaker(pg, expire_on_commit=False)
        monkeypatch.setattr(auth, "SessionLocal", factory)
        monkeypatch.setattr(settings, "auth_mode", "accounts")
        def override():
            with factory() as session:
                yield session
        app.dependency_overrides[get_session] = override
        try:
            with workflow_client("analyst1") as client:
                report = workflow_post(client, f"/cases/{case_id}/submissions", submission_input(article_ids))
            with workflow_client("reviewer1") as client:
                workflow_post(client, f"/submissions/{report['id']}/decision",
                              {"status":"approved","sha256":report["sha256"],"reason":"Reviewed fixture","confirmed":True})
            with workflow_client("viewer1") as client:
                assert client.get(f"/api/v1/workflow/submissions/{report['id']}/release").status_code == 200
        finally:
            app.dependency_overrides.pop(get_session, None)
        monkeypatch.setattr(auth, "ATTEMPTS", 3)
        def attempt():
            with Session(pg) as s:
                return auth.reserve(s, ["pg-peer", "pg-account"], 1)
        with ThreadPoolExecutor(max_workers=6) as pool:
            assert sum(pool.map(lambda _: attempt(), range(8))) == 3
        # Same robust signal, complete denominator and evidence on PostgreSQL.
        from test_signals import seed_signals
        from app.signals import build_signals, signal_evidence
        signal_date = date(2024, 6, 15)
        with Session(pg) as s:
            seed_signals(s, namespace="signal-pg-", label_prefix="Signal PG Publisher", as_of=signal_date)
        with Session(pg) as s:
            signals = build_signals(s, signal_date, 1, 4)
            security = next(t for t in signals["topics"] if t["topic"] == "security")
            assert signals["eligible_publishers"] == 3 and security["flag"] == "increase"
            assert security["current_units"] == 24 and security["current_share_pct"] == 80
            proof = signal_evidence(s, signal_date, 1, 4, period=4, topic="security")
            assert proof["matching_units"] == proof["total_records"] == 24
        # Concurrent catalog registration uses the unique URL constraint,
        # preserves existing sources and does not schedule or fetch anything.
        from app.source_catalog import seed_catalog, CATALOG
        barrier = Barrier(2)
        def install():
            with Session(pg) as s:
                barrier.wait(timeout=5)
                return seed_catalog(s)["added"]
        with ThreadPoolExecutor(max_workers=2) as pool:
            pending = [pool.submit(install) for _ in range(2)]
            assert sum(x.result(timeout=20) for x in pending) == len(CATALOG)
        with Session(pg) as s:
            rows = list(s.scalars(select(Source).where(Source.url.in_([f.url for f in CATALOG]))))
            assert len(rows) == len(CATALOG)
            assert all(r.review_status == "unreviewed" and not r.schedule_enabled for r in rows)
            assert s.get(Source, 7).name == "Legacy"

    finally:
        sqlite.dispose()
        pg.dispose()
