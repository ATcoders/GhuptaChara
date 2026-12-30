"""Phase 3 synthetic fixtures: alert arithmetic, evidence, clustering and concurrency."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from threading import Barrier

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from app.api import get_session
from app.db import Base, make_engine
from app.main import app
from app.models import Alert, AlertEvidence, Article, Source, Story, StoryArticle, Watchlist
from app.monitor import run_analysis
from app.watchlists import Rules, scan_matches, validate_selected_sources

NOW = datetime(2024, 1, 15, 12, tzinfo=timezone.utc)
EXCERPT = "Officials reported a major revision of the shared regional tariff proposal during the annual meeting."


@pytest.fixture
def db(tmp_path):
    engine = make_engine(f"sqlite:///{tmp_path / 'monitor.db'}")
    Base.metadata.create_all(engine)
    yield engine
    engine.dispose()


def seed_sources(s):
    sources = [Source(name=f"Feed {i}", url=f"https://feed{i}.example/rss",
               publisher=publisher, review_status="approved" if i < 5 else "unreviewed",
               permission_url=f"https://feed{i}.example/terms", permission_note="Synthetic fixture",
               source_kind="official" if i == 3 else "news")
               for i, publisher in enumerate(["Alpha", "Beta", "Gamma", "Agency", " alpha ", "Unknown"])]
    s.add_all(sources)
    s.flush()
    return sources


def add(s, src, name, published, serial, excerpt="", collected=None):
    row = Article(source_id=src.id, title=name, summary=excerpt, published_at=published,
                  collected_at=collected or NOW,
                  canonical_url=f"https://feed{src.id}.example/{serial}",
                  original_url=f"https://feed{src.id}.example/{serial}?ref=fixture")
    s.add(row)
    s.flush()
    return row


def seed_burst(s):
    sources = seed_sources(s)
    watch = Watchlist(name="Trade coverage", rules=Rules(topics=["economy"]).model_dump())
    s.add(watch)
    for i, days in enumerate((2, 3, 4)):
        add(s, sources[i], f"Trade prior report {chr(65+i)}", NOW-timedelta(days=days, hours=1), f"prior{i}")
    titles = ["Trade ministers review tariff agreement", "India trade council examines new export rules",
              "Shipping industry raises concerns over trade costs", "Trade negotiators discuss import duties",
              "Trade committee proposes customs changes"]
    for i, title in enumerate(titles):
        add(s, sources[i%3], title, NOW-timedelta(hours=5-i), f"current{i}", EXCERPT if i == 0 else "")
    add(s, sources[3], titles[0], NOW-timedelta(hours=2), "copy", EXCERPT)
    add(s, sources[5], "Trade outlook from unreviewed source", NOW-timedelta(hours=1), "unknown")
    add(s, sources[0], "Trade future timestamp", NOW+timedelta(hours=1), "future")
    add(s, sources[0], "Trade undated item", None, "undated")
    s.commit()
    return watch.id, [a.id for a in sources]


def test_story_related_copy_time_separation_and_all_links(db):
    with Session(db) as s:
        sources = seed_sources(s)
        rows = [
            add(s, sources[0], "India trade ministers approve regional tariff agreement", NOW, "a", EXCERPT, NOW),
            add(s, sources[1], "India trade ministers approve regional tariff agreement today", NOW, "b", EXCERPT, NOW+timedelta(hours=1)),
            add(s, sources[2], "India trade ministers approve regional tariff agreement", NOW+timedelta(days=4), "c", EXCERPT),
            add(s, sources[2], "India trade ministers approve regional tariff agreement", None, "d", EXCERPT),
            add(s, sources[0], "Japan earthquake damages coastal roads", NOW, "e"),
        ]
        ids = [x.id for x in rows]
        s.commit()
        result = run_analysis(s, now=NOW)
        assert result["processed"] == 5 and result["stories_created"] == 4
        first, second = [s.get(StoryArticle, x) for x in ids[:2]]
        assert first.story_id == second.story_id
        assert second.similar_article_id == first.article_id and second.copy_reason == "identical_excerpt_candidate"
        assert s.get(Story, first.story_id).latest_seen_at == (NOW+timedelta(hours=1)).replace(tzinfo=None)
        assert run_analysis(s, now=NOW)["processed"] == 0
        story_id = first.story_id
    def override():
        with Session(db) as s:
            yield s
    app.dependency_overrides[get_session] = override
    try:
        with TestClient(app, base_url="http://localhost") as client:
            data = client.get("/api/v1/stories").json()
            assert data["total"] == 1 and data["stories"][0]["reports"] == 2
            result = client.get(f"/api/v1/stories/{story_id}/articles?limit=1&offset=1").json()
            assert result["total"] == 2 and result["articles"][0]["article"]["original_url"].endswith("?ref=fixture")
            assert client.get(f"/api/v1/articles/{ids[0]}").json()["id"] == ids[0]
            assert client.get("/api/v1/stories/999/articles").status_code == 404
            assert client.get("/monitor").headers["content-security-policy"].startswith("default-src 'self'")
    finally:
        app.dependency_overrides.clear()


def test_burst_threshold_frozen_evidence_and_repeat(db):
    with Session(db) as s:
        watch_id, _ = seed_burst(s)
        result = run_analysis(s, now=NOW)
        assert result["alerts_created"] == 1
        alert = s.scalar(select(Alert))
        assert alert.kind == "coverage_burst"
        assert alert.metrics["current_reports"] == 5 and alert.metrics["baseline_reports"] == 3
        assert alert.metrics["current_raw_matches"] == 7 and alert.metrics["current_duplicate_candidates"] == 1
        assert alert.metrics["current_publisher_groups"] == ["alpha", "beta", "gamma"]
        assert alert.metrics["volume_ratio"] == pytest.approx(35/3, abs=.001)
        evidence = s.scalars(select(AlertEvidence).where(AlertEvidence.alert_id == alert.id)).all()
        assert len(evidence) == 10
        assert sum(e.included and e.period == "current" for e in evidence) == 5
        assert {e.exclusion for e in evidence if not e.included} == {"possible_duplicate", "publisher_unreviewed_or_unknown"}
        selected = next(e for e in evidence if e.included)
        original = selected.captured_article["title"]
        s.get(Article, selected.article_id).title = "Edited article title"
        s.commit()
        assert s.get(AlertEvidence, (alert.id, selected.article_id)).captured_article["title"] == original
        assert run_analysis(s, now=NOW)["alerts_created"] == 0
        assert s.get(Watchlist, watch_id).assessment is not None
        assert s.scalar(select(func.count()).select_from(Alert)) == 1


def test_rules_baseline_publisher_scope_and_duplicate_bridge(db, monkeypatch):
    from app import watchlists
    with Session(db) as s:
        sources = seed_sources(s)
        rule = Rules(phrases=["trade"])
        for i, days in enumerate((2, 3, 4)):
            add(s, sources[0], f"Trade previous {i}", NOW-timedelta(days=days), f"p{i}")
        for i in range(5):
            add(s, sources[i%2*4], f"Trade unique headline {i}", NOW-timedelta(hours=1), f"c{i}")
        s.commit()
        metrics, _ = scan_matches(s, rule, NOW)
        assert metrics["current_reports"] == 5 and metrics["current_publisher_groups"] == ["alpha"]
        assert metrics["status"] == "below_threshold"
        metrics, _ = scan_matches(s, Rules(phrases=["nonexistent"]), NOW)
        assert metrics["status"] == "insufficient_baseline" and metrics["volume_ratio"] is None
        # Later bridge merges two previously unrelated fingerprints.
        add(s, sources[0], "Trade bridge headline", NOW, "bridge-a")
        add(s, sources[1], "Trade other headline", NOW, "bridge-b", EXCERPT)
        add(s, sources[2], "Trade bridge headline", NOW, "bridge-c", EXCERPT)
        s.commit()
        metrics, evidence = scan_matches(s, rule, NOW)
        assert metrics["current_reports"] == 6 and sum(e["exclusion"] == "possible_duplicate" for e in evidence) == 2
        monkeypatch.setattr(watchlists, "MATCH_LIMIT", 2)
        metrics, evidence = scan_matches(s, rule, NOW)
        assert metrics["status"] == "scope_too_large" and evidence == [] and "current_reports" not in metrics
    with pytest.raises(ValueError):
        Rules(phrases=["trade"], min_reports=4)
    with pytest.raises(ValueError):
        Rules(phrases=["trade"], official_sources=[1])


def test_official_warning_and_disabled_source(db):
    with Session(db) as s:
        sources = seed_sources(s)
        rule = Rules(places=["India"], official_sources=[sources[3].id], official_phrases=["official warning"])
        validate_selected_sources(s, rule)
        with pytest.raises(ValueError):
            validate_selected_sources(s, Rules(places=["India"], official_sources=[sources[0].id], official_phrases=["warning"]))
        w = Watchlist(name="Warnings", rules=rule.model_dump())
        s.add(w)
        add(s, sources[3], "India official warning for shipping", NOW, "notice")
        add(s, sources[0], "India official warning for other shipping", NOW, "not-official")
        s.commit()
        assert run_analysis(s, now=NOW)["alerts_created"] == 1
        assert s.scalar(select(Alert)).kind == "official_notice"
        assert run_analysis(s, now=NOW)["alerts_created"] == 0
        sources[3].enabled = False
        add(s, sources[3], "India official warning for coastal flooding", NOW, "disabled")
        s.commit()
        assert run_analysis(s, now=NOW)["alerts_created"] == 0


def test_concurrent_analysis_and_cli(db, monkeypatch):
    from app import monitor
    with Session(db) as s:
        watch_id, _ = seed_burst(s)
    gate = Barrier(2)
    def job():
        with Session(db) as s:
            gate.wait(timeout=5)
            return run_analysis(s, now=NOW)
    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(job) for _ in range(2)]
        results = [f.result(timeout=15) for f in futures]
    assert sum(x["alerts_created"] for x in results) == 1
    assert sum(x["processed"] for x in results) == 12
    monkeypatch.setattr(monitor, "SessionLocal", sessionmaker(db))
    assert monitor.main(["add", "New watch", "--place", "India", "--phrase", "shipping"]) == 0
    assert monitor.main(["edit", str(watch_id), "--min-reports", "6"]) == 0
    assert monitor.main(["disable", str(watch_id)]) == 0
    assert monitor.main(["enable", str(watch_id)]) == 0
    with Session(db) as s:
        w = s.get(Watchlist, watch_id)
        assert w.revision == 2 and w.enabled and w.rules["min_reports"] == 6
        alert_id = s.scalar(select(Alert.id))
    assert monitor.main(["ack", str(alert_id)]) == 0
    with Session(db) as s:
        assert s.get(Alert, alert_id).acknowledged_at is not None
    assert monitor.main(["list"]) == 0


def test_watchlist_and_alert_api_readonly(db):
    with Session(db) as s:
        watch_id, _ = seed_burst(s)
        run_analysis(s, now=NOW)
        alert_id = s.scalar(select(Alert.id))
    def override():
        with Session(db) as s:
            yield s
    app.dependency_overrides[get_session] = override
    try:
        with TestClient(app, base_url="http://localhost") as client:
            assert client.get("/api/v1/watchlists").json()["total"] == 1
            assert client.get(f"/api/v1/watchlists/{watch_id}/matches?period=baseline").json()["total"] == 3
            data = client.get("/api/v1/alerts?unread=true").json()
            assert data["total"] == 1
            assert client.get(f"/api/v1/alerts/{alert_id}/evidence?period=baseline").json()["total"] == 3
            assert client.get(f"/api/v1/alerts/{alert_id}/evidence?limit=1&offset=1").json()["total"] == 7
            assert client.post("/api/v1/watchlists", json={}).status_code == 403
            assert client.post("/api/v1/watchlists", json={}, headers={"Origin":"http://localhost","X-GC-Write":"1"}).status_code == 405
    finally:
        app.dependency_overrides.clear()


def test_episode_reset_and_cooldown(db):
    with Session(db) as s:
        watch_id, _ = seed_burst(s)
        assert run_analysis(s, now=NOW)["alerts_created"] == 1
        # Threshold falls below with an adequate historical baseline.
        assert run_analysis(s, now=NOW+timedelta(hours=25))["alerts_created"] == 0
        assert not s.get(Watchlist, watch_id).burst_active
        sources = s.scalars(select(Source).order_by(Source.id)).all()
        for i in range(10):
            add(s, sources[i%3], f"Trade second episode article {i}", NOW+timedelta(hours=26), f"second{i}")
        s.commit()
        assert run_analysis(s, now=NOW+timedelta(hours=27))["alerts_created"] == 1
        assert run_analysis(s, now=NOW+timedelta(hours=27, minutes=30))["alerts_created"] == 0


def test_analysis_rollback_is_atomic(db, monkeypatch):
    from app import monitor
    with Session(db) as s:
        seed_burst(s)
        original = monitor.evaluate_watchlist
        def fail(*args):
            original(*args)
            raise RuntimeError("synthetic failed analysis")
        monkeypatch.setattr(monitor, "evaluate_watchlist", fail)
        with pytest.raises(RuntimeError):
            run_analysis(s, now=NOW)
        assert s.scalar(select(func.count()).select_from(StoryArticle)) == 0
        assert s.scalar(select(func.count()).select_from(Alert)) == 0
        assert s.scalar(select(func.count()).select_from(AlertEvidence)) == 0
        monkeypatch.setattr(monitor, "evaluate_watchlist", original)
        assert run_analysis(s, now=NOW)["alerts_created"] == 1
