"""Audit regressions: controlled synthetic data and HTTP responses."""
from datetime import date, datetime, timezone
import ipaddress
import time
from urllib.parse import urlsplit

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import collector
from app.brief import build_brief, source_health
from app.db import Base, make_engine
from app.intelligence import analyze
from app.models import Article, CollectionRun, Source


@pytest.mark.parametrize("title,topic", [
    ("Floods kill dozens in Assam", "climate"),
    ("Massive cyberattack hits banks", "technology"),
    ("New data centre opens in Pune", "technology"),
    ("New import and export rules", "economy"),
])
def test_common_terms(title, topic):
    assert topic in analyze(title, "", "https://example.org/a").topics


def test_context_and_no_signal():
    def score(title):
        return analyze(title, "", "https://example.org/a")
    assert score("No agreement reached").sentiment != "positive"
    assert "security" not in score("Heart attack treatment").topics
    assert "technology" not in score("Potato chips production rises").topics
    assert score("Daily bulletin").sentiment == "no_signal"
    assert score("No agreement reached; growth continues").sentiment == "positive"


@pytest.fixture
def db(tmp_path):
    engine = make_engine(f"sqlite:///{tmp_path / 'phase1.db'}")
    Base.metadata.create_all(engine)
    with Session(engine) as s:
        s.add(Source(name="Fixture", url="https://example.org/rss"))
        s.commit()
    yield engine
    engine.dispose()


def item(url, title="News headline"):
    return f"<item><title>{title}</title><link>{url}</link></item>"


def feed(*items):
    return ("<rss><channel>" + "".join(items) + "</channel></rss>").encode()


def test_run_visible_during_download_and_same_failed_id(db, monkeypatch):
    ids = []
    def fail(url, **kwargs):
        with Session(db) as other:
            run = other.scalar(select(CollectionRun))
            assert run and run.status == "running"
            ids.append(run.id)
            other.add(Source(name="Other", url="https://other.example/rss"))
            other.commit()
        raise TimeoutError("fixture")
    monkeypatch.setattr(collector, "fetch_feed", fail)
    with Session(db) as s:
        with pytest.raises(TimeoutError):
            collector.collect_source(s, s.get(Source, 1))
        runs = s.scalars(select(CollectionRun)).all()
        assert len(runs) == 1 and runs[0].id == ids[0] and runs[0].status == "failed"
        assert s.scalar(select(Source).where(Source.name == "Other"))


def test_total_deadline(monkeypatch):
    def slow(url):
        time.sleep(0.5)
        return urlsplit(url), "example.org", 443, [ipaddress.ip_address("93.184.216.34")]
    monkeypatch.setattr(collector, "resolve_public_url", slow)
    monkeypatch.setattr(collector, "TOTAL_TIMEOUT", 0.05, raising=False)
    def forbidden(*args):
        raise AssertionError("expired resolution must not connect")
    monkeypatch.setattr(collector, "pinned_connection", forbidden)
    start = time.monotonic()
    with pytest.raises(TimeoutError):
        collector.fetch_feed("https://example.org/rss")
    assert time.monotonic() - start < 0.3


def test_redirects_revalidate(monkeypatch):
    visited = []
    locations = iter(["/new", None])
    def resolve(url):
        visited.append(url)
        if "127.0.0.1" in url:
            raise ValueError("private")
        return urlsplit(url), "example.org", 443, [ipaddress.ip_address("93.184.216.34")]
    class Response:
        def __init__(self):
            self.location = next(locations)
            self.status = 302 if self.location else 200
        def getheader(self, key, default=None):
            return self.location if key == "Location" else default
        def read1(self, n):
            return b""
    class Conn:
        def connect(self): pass
        def request(self, *a, **kw): pass
        def getresponse(self): return Response()
        def close(self): pass
    monkeypatch.setattr(collector, "resolve_public_url", resolve)
    monkeypatch.setattr(collector, "pinned_connection", lambda *a: Conn())
    assert collector.fetch_feed("https://example.org/rss") == b""
    assert visited == ["https://example.org/rss", "https://example.org/new"]
    locations = iter(["https://127.0.0.1/feed"])
    with pytest.raises(ValueError, match="private"):
        collector.fetch_feed("https://example.org/rss")
    locations = iter(["/rss"])
    with pytest.raises(ValueError, match="loop"):
        collector.fetch_feed("https://example.org/rss")
    locations = iter(["/one", "/two", "/three", None])
    assert collector.fetch_feed("https://example.org/rss") == b""
    locations = iter(["/one", "/two", "/three", "/four"])
    with pytest.raises(ValueError, match="limit"):
        collector.fetch_feed("https://example.org/rss")
    locations = iter(["http://example.org/unsafe"])
    with pytest.raises(ValueError, match="downgrade"):
        collector.fetch_feed("https://example.org/rss")


def test_rdf_date():
    payload = b"""<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#" xmlns="http://purl.org/rss/1.0/" xmlns:dc="http://purl.org/dc/elements/1.1/"><item><title>RDF</title><link>https://example.org/rdf</link><dc:date>2024-01-02T03:04:05Z</dc:date></item></rdf:RDF>"""
    assert collector.parse_feed(payload)[0]["published_at"] == datetime(2024, 1, 2, 3, 4, 5, tzinfo=timezone.utc)


def test_variants_and_distinct_pages(db):
    with Session(db) as s:
        src = s.get(Source, 1)
        run = collector.collect_source(s, src, payload=feed(
            item("http://www.example.org/a/"), item("https://example.org/a"),
            item("https://example.org/a?edition=2"), item("https://example.org/A"),
            item("https://example.org/a/", "Different headline")))
        assert run.inserted_count == 4
        assert s.scalars(select(Article).order_by(Article.id)).first().original_url == "http://www.example.org/a/"


def test_skipped_entries_visible(db, monkeypatch):
    monkeypatch.setattr(collector, "MAX_ENTRIES", 2)
    with Session(db) as s:
        run = collector.collect_source(s, s.get(Source, 1), payload=feed(
            item("https://example.org/a"), item("bad"), item("https://example.org/b")))
        assert run.skipped_count == 2
        assert source_health(s)["sources"][0]["last_skipped_articles"] == 2


def test_complete_aggregate_and_stored_analysis(db):
    with Session(db) as s:
        for i in range(12):
            s.add(Article(source_id=1, title="India trade", canonical_url=f"https://example.org/{i}",
                          published_at=datetime(2024, 1, 2, tzinfo=timezone.utc)))
        s.commit()
        result = build_brief(s, date(2024, 1, 2), days=1, limit=2)
        assert result["current_total"] == 12 and not result["truncated"]
        assert result["topics"]["economy"]["current"] == 12
        assert result["coverage_explorer"]["mentions"][0]["current"] == 12
        assert result["tone_counts"] == {"no_signal": 12}
        assert s.scalar(select(Article)).analysis_version
        assert len(result["evidence"]) <= 2


def test_slow_trickling_local_fixture(monkeypatch):
    """Actual HTTP socket; the local destination is injected only in this test."""
    import http.client
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    import threading

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.send_header("Content-Length", "100")
            self.end_headers()
            try:
                for _ in range(100):
                    self.wfile.write(b"x")
                    self.wfile.flush()
                    time.sleep(0.02)
            except OSError:
                pass
        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    monkeypatch.setattr(collector, "TOTAL_TIMEOUT", 0.15)
    monkeypatch.setattr(collector, "resolve_public_url", lambda url: (
        urlsplit(url), "example.org", 80, [ipaddress.ip_address("93.184.216.34")]))
    monkeypatch.setattr(collector, "pinned_connection", lambda *args: http.client.HTTPConnection(
        "127.0.0.1", server.server_port, timeout=1))
    try:
        start = time.monotonic()
        with pytest.raises(TimeoutError):
            collector.fetch_feed("http://example.org/feed")
        assert time.monotonic() - start < 0.8
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_api_metric_drilldown_and_tone_consistency(db):
    from fastapi.testclient import TestClient
    from app.api import get_session
    from app.main import app
    import csv
    from io import StringIO

    with Session(db) as s:
        for i, title in enumerate(["India China trade", "Daily bulletin", "No agreement reached", "Peace agreement"]):
            s.add(Article(source_id=1, title=title, canonical_url=f"https://example.org/{i}",
                          published_at=datetime(2024, 1, 2, tzinfo=timezone.utc)))
        s.commit()

    def override():
        with Session(db) as s:
            yield s
    app.dependency_overrides[get_session] = override
    try:
        with TestClient(app, base_url="http://localhost") as client:
            report = client.get("/api/v1/brief?as_of=2024-01-02&days=1").json()
            overview = client.get("/api/v1/overview").json()
            assert report["tone_counts"] == overview["article_tone_counts"] == {"no_signal": 3, "positive": 1}
            csv_rows = list(csv.DictReader(StringIO(client.get("/api/v1/export.csv").text)))
            assert sum(x["tone"] == "no_signal" for x in csv_rows) == 3
            for url, count in [(report["drilldown"]["current"], 4),
                               (report["topics"]["economy"]["drilldown"]["current"], 1),
                               (report["tone_drilldown"]["no_signal"], 3),
                               (report["coverage_explorer"]["co_mentions"][0]["drilldown"], 1),
                               (report["daily"][-1]["drilldown"], 4),
                               (report["unclassified_drilldown"], 3)]:
                response = client.get(url + "&limit=1")
                assert response.status_code == 200, response.text
                result = response.json()
                assert result["total"] == count and len(result["articles"]) == 1
                if count > 1:
                    next_page = client.get(url + "&limit=1&offset=1").json()
                    assert result["articles"][0]["id"] != next_page["articles"][0]["id"]
    finally:
        app.dependency_overrides.pop(get_session, None)


def test_partial_insert_failure_rolls_back(db):
    from sqlalchemy import event
    with Session(db) as s:
        @event.listens_for(s, "before_flush")
        def fail_on_second(session, context, instances):
            if any(isinstance(x, Article) and x.title == "Force failure" for x in session.new):
                raise RuntimeError("forced second article failure")
        with pytest.raises(RuntimeError, match="forced second"):
            collector.collect_source(s, s.get(Source, 1), payload=feed(
                item("https://example.org/first"), item("https://example.org/second", "Force failure")))
        assert s.scalars(select(Article)).all() == []
        runs = s.scalars(select(CollectionRun)).all()
        assert len(runs) == 1 and runs[0].status == "failed" and runs[0].inserted_count == 0


def test_matching_requires_same_publisher(db):
    with Session(db) as s:
        first = s.get(Source, 1)
        s.add_all([Source(name="Other", url="https://other.example/rss"),
                   Source(name="Same publisher", url="https://mirror.example/rss", publisher="Publisher A")])
        first.publisher = "publisher a"
        s.commit()
        assert collector.collect_source(s, first, payload=feed(item("http://www.example.org/story/"))).inserted_count == 1
        assert collector.collect_source(s, s.get(Source, 2), payload=feed(item("https://example.org/story/"))).inserted_count == 1
        assert collector.collect_source(s, s.get(Source, 3), payload=feed(item("https://example.org/story"))).inserted_count == 0
        assert len(s.scalars(select(Article)).all()) == 2
