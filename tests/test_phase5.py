"""Phase 5: English analysis, reviewed connectors, isolated discovery and failures."""
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import os

import pytest
from sqlalchemy import select, func
from sqlalchemy.orm import Session
from fastapi.testclient import TestClient

from app import collector
from app.api import get_session
from app.connector_cli import register, youtube_preview
from app.connectors import gdelt_url, parse_gdelt, parse_page, robots_permission, youtube_url
from app.coverage import mentions, entity_kind
from app.db import Base, make_engine
from app.evaluate import evaluate
from app.intelligence import analyze
from app.models import Article, CollectionRun, DiscoveryRecord, Source
from app.scheduling import CollectionUnavailable
from app.main import app

URL = "https://example.org/a"
PAGE = "https://official.example/notices"
GDELT = gdelt_url("trade policy")
CHANNEL = "UC" + "a" * 22
NEW = b'<main><a href="/notice/one">India and IMF trade update</a></main>'
CHANGED = b'<main><a href="/notice/one">India and IMF trade update</a><a href="/notice/two">New notice</a></main>'
GDELT_PAYLOAD = json.dumps({"articles": [
    {"url": URL, "title": "Ransomware hits India", "language": "English", "seendate": "20261229T153000Z"},
    {"url": "https://example.org/fr", "title": "French article", "language": "French"},
    {"url": "http://127.0.0.1/x", "title": "Invalid", "language": "English"},
    {"url": "https://example.org/unknown", "title": "Unknown language"},
]}).encode()


@pytest.fixture
def db(tmp_path):
    engine = make_engine(f"sqlite:///{tmp_path / 'test.db'}")
    Base.metadata.create_all(engine)
    yield engine
    engine.dispose()


def source(session, kind="gdelt", approved=True):
    row = Source(name=kind, url=GDELT if kind == "gdelt" else PAGE if kind == "page" else "https://example.org/rss",
                 connector_kind=kind, review_status="approved" if approved else "unreviewed",
                 permission_url="https://example.org/terms", permission_note="Synthetic review fixture")
    session.add(row)
    session.commit()
    return row


def reset_cooldown(session, row):
    row.last_attempt_at = datetime.now(timezone.utc) - timedelta(hours=1)
    row.retry_not_before = None
    session.commit()


def test_contextual_analysis_and_entity_types():
    assert analyze("Ransomware infects computer networks", "", URL).topics == ("security", "technology")
    assert analyze("Retail price war continues", "", URL).topics == ("economy",)
    assert analyze("Football players improve their defence", "", URL).topics == ()
    assert analyze("Oil paintings on display", "", URL).topics == ()
    assert analyze("Peace agreement is not yet in sight", "", URL).sentiment != "positive"
    assert analyze("No agreement reached; growth continues", "", URL).sentiment == "positive"
    assert analyze("Not only growth but also cooperation", "", URL).sentiment == "positive"
    assert mentions("The IMF and New Delhi discuss South China Sea", "WHO and us") == [
        "International Monetary Fund", "New Delhi", "South China Sea", "World Health Organization"]
    assert mentions("Please tell us who visited", "Turkey dinner") == []
    assert entity_kind("New Delhi") == "place"
    assert entity_kind("World Health Organization") == "organization"


def test_benchmark_improvement_not_field_accuracy():
    data = Path(__file__).resolve().parents[1] / "evaluation" / "english_challenge.jsonl"
    rows = [json.loads(x) for x in data.read_text().splitlines()]
    before, after = evaluate(rows, version="keyword-v2"), evaluate(rows)
    assert before["records"] == after["records"] == 50
    assert after["micro"]["f1"] > before["micro"]["f1"]
    assert "not field accuracy" in after["method"]


def test_gdelt_discovery_separate_from_rss_and_deduplicated(db):
    records, skipped = parse_gdelt(GDELT_PAYLOAD)
    assert skipped == 3 and records[0]["published_at"] is None
    assert records[0]["discovered_at"] == datetime(2026, 12, 29, 15, 30, tzinfo=timezone.utc)
    with Session(db) as s:
        src = source(s)
        run = collector.collect_source(s, src, payload=GDELT_PAYLOAD)
        assert (run.inserted_count, run.skipped_count) == (1, 3)
        reset_cooldown(s, src)
        run = collector.collect_source(s, src, payload=GDELT_PAYLOAD)
        assert run.inserted_count == 0
        assert s.scalar(select(func.count(Article.id))) == 0
        rss = source(s, "rss")
        payload = b"<rss><channel><item><title>Real publisher title</title><link>https://example.org/a</link><pubDate>Tue, 29 Dec 2026 12:00:00 GMT</pubDate></item></channel></rss>"
        assert collector.collect_source(s, rss, payload=payload).inserted_count == 1
        assert s.scalar(select(Article)).published_at is not None
        assert s.scalar(select(DiscoveryRecord)).title == "Ransomware hits India"
    def override():
        with Session(db) as s:
            yield s
    app.dependency_overrides[get_session] = override
    try:
        with TestClient(app, base_url="http://localhost") as client:
            result = client.get("/api/v1/discoveries?q=Ransomware").json()
            assert result["total"] == 1 and result["records"][0]["published_at"] is None
            assert result["records"][0]["entities"] == [{"name": "India", "kind": "place"}]
            assert client.get("/api/v1/discoveries?q=unknown").json()["total"] == 0
            assert client.get("/api/v1/articles").json()[0]["title"] == "Real publisher title"
    finally:
        app.dependency_overrides.pop(get_session, None)


def test_unapproved_and_bad_gdelt(db):
    with Session(db) as s:
        src = source(s, approved=False)
        with pytest.raises(CollectionUnavailable):
            collector.collect_source(s, src, payload=GDELT_PAYLOAD)
        src.review_status = "approved"
        s.commit()
        with pytest.raises((ValueError, TypeError)):
            collector.collect_source(s, src, payload=b'{"error":"quota"}')
        assert s.scalar(select(CollectionRun)).status == "failed"
    with pytest.raises(ValueError):
        gdelt_url('x OR "private"')


@pytest.mark.parametrize("rules,allowed", [
    (b"User-agent: *\nDisallow: /notices", False),
    (b"User-agent: *\nDisallow: /\nAllow: /notices$", True),
    (b"User-agent: *\nDisallow: /not*\n", False),
    (b"User-agent: *\nDisallow: /\nUser-agent: GhuptaChara\nAllow: /notices", True),
    (b"User-agent: *\nDisallow: /%6eotices", False),
    (b"User-agent: *\nCrawl-delay: 999", False),
    (b"User-agent: *\nRequest-rate: 1/30", False),
    (b"<html>access denied</html>", False),
])
def test_robots_conservative_rules(rules, allowed):
    if allowed:
        assert robots_permission(rules, PAGE) == 0
    else:
        with pytest.raises(PermissionError):
            robots_permission(rules, PAGE)


def test_page_index_same_origin_hidden_and_fingerprint():
    payload = b'<nav><a href="/nav">Navigation</a></nav><main><a href="/notice/1">First</a><a href="https://elsewhere.example/a">External</a><a href="javascript:alert(1)">Bad</a></main>'
    records, skipped, digest = parse_page(payload, PAGE)
    assert len(records) == 1 and skipped == 2 and records[0]["published_at"] is None
    assert len(digest) == 64
    with pytest.raises(ValueError):
        parse_page(b"<html>No main</html>", PAGE)


def test_page_denied_never_requested_and_success_change(db, monkeypatch):
    seen = []
    deny = True
    page = NEW
    unchanged = False
    def fetch(url, **options):
        seen.append(url)
        assert not options["allow_redirects"]
        if url.endswith("/robots.txt"):
            rule = b"Disallow: /notices" if deny else b"Allow: /notices"
            return collector.FetchResult(200, b"User-agent: *\n" + rule, url)
        if unchanged:
            assert options["etag"] == '"notice-v1"'
            return collector.FetchResult(304, None, url)
        return collector.FetchResult(200, page, url, etag='"notice-v1"')
    monkeypatch.setattr(collector, "fetch_feed", fetch)
    monkeypatch.setattr(collector, "sleep", lambda _: None)
    with Session(db) as s:
        src = source(s, "page")
        with pytest.raises(PermissionError):
            collector.collect_source(s, src)
        assert seen == ["https://official.example/robots.txt"]
        deny = False
        reset_cooldown(s, src)
        run = collector.collect_source(s, src)
        assert run.page_changed is None and run.inserted_count == 1
        reset_cooldown(s, src)
        run = collector.collect_source(s, src)
        assert run.page_changed is False and run.inserted_count == 0
        page = CHANGED
        reset_cooldown(s, src)
        run = collector.collect_source(s, src)
        assert run.page_changed is True and run.inserted_count == 1
        assert s.scalar(select(func.count(DiscoveryRecord.id))) == 2
        previous_hash = run.page_fingerprint
        unchanged = True
        reset_cooldown(s, src)
        run = collector.collect_source(s, src)
        assert run.http_status == 304 and run.page_changed is False and run.page_fingerprint == previous_hash
        assert run.inserted_count == 0


def test_register_requires_review(monkeypatch, db):
    monkeypatch.setattr("app.connector_cli.validate_public_url", lambda url: url)
    with Session(db) as s:
        kwargs = {"kind": "gdelt", "name": "Discovery", "url": GDELT, "publisher": "Not verified",
                      "permission_url": "https://example.org/terms", "note": "Reviewed fixture", "seconds": 3600}
        with pytest.raises(ValueError):
            register(s, confirmed=False, **kwargs)
        sid = register(s, confirmed=True, **kwargs)
        src = s.get(Source, sid)
        assert src.publisher is None and src.connector_kind == "gdelt" and not src.schedule_enabled


def test_youtube_preview_scoped_transient(db, monkeypatch):
    payload = json.dumps({"items": [{"id": {"videoId": "a"*11},
                                      "snippet": {"title": "Official notice", "channelId": CHANNEL,
                                                  "publishedAt": "2026-12-29T12:00:00Z"}},
                                     {"id": {"videoId": "b"*11},
                                      "snippet": {"title": "Other channel", "channelId": "wrong"}}]}).encode()
    def fetch(url, **kwargs):
        assert url.startswith("https://www.googleapis.com/youtube/v3/search?")
        assert "test-key" not in url and kwargs["youtube_key"] == "test-key"
        assert kwargs["allow_redirects"] is False
        return collector.FetchResult(200, payload, url)
    monkeypatch.setattr("app.connector_cli.fetch_feed", fetch)
    with pytest.raises(ValueError):
        youtube_preview(db, channel=CHANNEL, query="", limit=10, confirmed=False, key="test-key")
    items = youtube_preview(db, channel=CHANNEL, query="", limit=10, confirmed=True, key="test-key")
    assert len(items) == 1 and items[0]["channel_id"] == CHANNEL
    with Session(db) as s:
        assert s.scalar(select(func.count(DiscoveryRecord.id))) == 0
    with pytest.raises(ValueError):
        youtube_url("not-a-channel")
    with pytest.raises(ValueError):
        collector.fetch_feed("https://example.org/a", allow_redirects=False, youtube_key="test-key")


def test_upgrade_copy_reclassifies_preserves_original_evidence(tmp_path):
    previous = tmp_path / "old.db"
    copy = tmp_path / "backup.db"
    def migrate(path, *args):
        subprocess.run([sys.executable, "-m", "alembic", *args], check=True, capture_output=True,
                       env={**os.environ, "GC_DATABASE_URL": f"sqlite:///{path}"})
    migrate(previous, "upgrade", "0007")
    with sqlite3.connect(previous) as s:
        s.execute("INSERT INTO sources(id,name,url) VALUES (1,'Legacy','https://example.org/rss')")
        s.execute("""INSERT INTO articles(id,source_id,title,canonical_url,collected_at,first_seen_at,content_sha256,
                  analysis_version,tone,positive_hits,negative_hits,matched_terms)
                  VALUES(4,1,'Ransomware hits India','https://example.org/a','2024-01-01','2024-01-01','legacyhash',
                  'keyword-v2','no_signal',0,0,'[]')""")
    shutil.copyfile(previous, copy)
    migrate(copy, "upgrade", "head")
    migrate(copy, "check")
    with sqlite3.connect(copy) as s:
        assert s.execute("SELECT id,title,content_sha256,published_at,analysis_version FROM articles").fetchone() == (
            4, "Ransomware hits India", "legacyhash", None, "keyword-v3")
        assert s.execute("SELECT value FROM article_topics ORDER BY value").fetchall() == [("security",), ("technology",)]
        assert s.execute("SELECT connector_kind FROM sources").fetchone() == ("rss",)
    with sqlite3.connect(previous) as s:
        assert s.execute("SELECT version_num FROM alembic_version").fetchone() == ("0007",)


def test_blinded_annotation_sample(db):
    from app.label_sample import sample
    with Session(db) as s:
        src = source(s, "rss")
        other = Source(name="Unreviewed", url="https://example.org/unreviewed")
        s.add(other)
        s.flush()
        s.add_all([Article(source_id=src.id, title="Trade", canonical_url=URL),
                   Article(source_id=other.id, title="Other", canonical_url="https://example.org/b")])
        s.commit()
        rows = sample(s, 100, 42)
        assert rows == sample(s, 100, 42)
        assert len(rows) == 1 and rows[0]["labels"] is None and rows[0]["annotator"] is None
        assert "topics" not in rows[0] and rows[0]["source_url"] == URL
