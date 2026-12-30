"""Scheduled collection acceptance tests, no external network required."""
from datetime import datetime, timedelta, timezone
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier, Event
from urllib.parse import urlsplit
from io import BytesIO
import ipaddress
import json
import sys

import pytest
from sqlalchemy import select, func
from sqlalchemy.orm import Session, sessionmaker

from app import collector, scheduling
from app.brief import source_health
from app.db import Base, make_engine
from app.models import Article, CollectionRun, Source
from app.worker import run_once

UTC = timezone.utc
PAYLOAD = b'<rss><channel><item><title>Trade and tariffs</title><link>https://example.org/a</link><pubDate>Mon, 01 Jan 2024 00:00:00 GMT</pubDate></item></channel></rss>'


def approved(name, host, **kwargs):
    return Source(name=name, url=f"https://{host}/rss", publisher=name, review_status="approved",
                  permission_url=f"https://{host}/terms", permission_note="Synthetic fixture only",
                  **kwargs)


@pytest.fixture
def db(tmp_path):
    engine = make_engine(f"sqlite:///{tmp_path / 'worker.db'}")
    Base.metadata.create_all(engine)
    yield engine
    engine.dispose()


def test_due_worker_only_opted_in_approved_sources(db, monkeypatch):
    now = datetime.now(UTC)
    with Session(db) as s:
        s.add_all([approved("Due", "one.example", schedule_enabled=True, next_run_at=now),
                   approved("Future", "two.example", schedule_enabled=True, next_run_at=now+timedelta(hours=1)),
                   approved("Disabled", "three.example", enabled=False, schedule_enabled=True, next_run_at=now),
                   approved("Manual", "four.example"),
                   Source(name="Unreviewed", url="https://five.example/rss", schedule_enabled=True, next_run_at=now)])
        s.commit()
    calls = []
    def fetch(url, **kwargs):
        calls.append(url)
        return collector.FetchResult(200, PAYLOAD, url, '"one"', "Mon, 01 Jan 2024 00:00:00 GMT")
    monkeypatch.setattr(collector, "fetch_feed", fetch)
    factory = sessionmaker(bind=db, expire_on_commit=False)
    result = run_once(factory)
    assert result["due"] == result["completed"] == 1
    assert calls == ["https://one.example/rss"]
    assert run_once(factory)["due"] == 0
    with Session(db) as s:
        src = s.get(Source, 1)
        assert src.etag == '"one"' and src.last_modified
        assert scheduling.aware(src.next_run_at) > now + timedelta(minutes=29)
        assert src.failure_count == 0 and src.lease_token is None
        run = s.scalar(select(CollectionRun))
        assert (run.trigger, run.http_status, run.inserted_count) == ("scheduled", 200, 1)


def test_two_workers_and_manual_share_lease(db, monkeypatch):
    with Session(db) as s:
        s.add(approved("Due", "one.example", schedule_enabled=True, next_run_at=datetime.now(UTC)))
        s.commit()
    entered, release = Event(), Event()
    def fetch(url, **kwargs):
        entered.set()
        assert release.wait(5)
        return collector.FetchResult(200, PAYLOAD, url)
    monkeypatch.setattr(collector, "fetch_feed", fetch)
    factory = sessionmaker(bind=db)
    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(run_once, factory)
        try:
            assert entered.wait(5)
            with Session(db) as s:
                run = s.scalar(select(CollectionRun))
                assert run.status == "running"
                with pytest.raises(scheduling.CollectionUnavailable):
                    collector.collect_source(s, s.get(Source, 1))
            second = pool.submit(run_once, factory).result(timeout=5)
            assert second["due"] == 0
        finally:
            release.set()
        assert first.result(timeout=5)["completed"] == 1
    with Session(db) as s:
        assert s.scalar(select(func.count()).select_from(CollectionRun)) == 1
        assert s.scalar(select(func.count()).select_from(Article)) == 1


def test_atomic_simultaneous_claim(db):
    with Session(db) as s:
        s.add(approved("Source", "one.example"))
        s.commit()
    barrier = Barrier(2)
    def claim():
        with Session(db) as s:
            barrier.wait(timeout=5)
            try:
                return scheduling.claim_source(s, 1)[0]
            except scheduling.CollectionUnavailable:
                return None
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = [x.result(timeout=10) for x in [pool.submit(claim), pool.submit(claim)]]
    assert sum(x is not None for x in results) == 1


def test_recover_crash_once_fence_late_result_and_health(db):
    now = datetime.now(UTC)
    with Session(db) as s:
        s.add(approved("Due", "one.example", schedule_enabled=True, next_run_at=now,
                       failure_count=2, interval_seconds=300))
        s.commit()
        run_id, token, _ = scheduling.claim_source(s, 1, now=now-timedelta(minutes=10))
        health = source_health(s)["sources"][0]
        assert "stale_run" in health["health_flags"]
        assert scheduling.recover_stale_runs(s, now=now) == 1
        assert scheduling.recover_stale_runs(s, now=now) == 0
        run = s.get(CollectionRun, run_id)
        assert (run.status, run.error_kind, run.error_count) == ("failed", "WorkerCrash", 1)
        src = s.get(Source, 1)
        assert src.failure_count == 3 and src.lease_token is None
        assert scheduling.aware(src.next_run_at) == now+timedelta(seconds=1200)
        with pytest.raises(scheduling.LeaseLost):
            scheduling.lock_owned_source(s, 1, token)
        flags = source_health(s)["sources"][0]["health_flags"]
        assert "repeated_failures" in flags and "crash_recovered" in flags


def test_shared_host_limit_and_retry_after(db):
    now = datetime.now(UTC)
    scheduling.reserve_host(db, "www.example.org", now=now)
    with pytest.raises(scheduling.HostDeferred) as exc:
        scheduling.reserve_host(db, "example.org", now=now)
    assert exc.value.until == now + timedelta(seconds=scheduling.HOST_GAP_SECONDS)
    until = now + timedelta(days=2)
    scheduling.defer_host(db, "example.org", until)
    scheduling.defer_host(db, "example.org", now+timedelta(seconds=1))
    with pytest.raises(scheduling.HostDeferred) as exc:
        scheduling.reserve_host(db, "www.example.org", now=now+timedelta(days=1))
    assert exc.value.until == until
    scheduling.reserve_host(db, "example.org", now=until)
    assert collector.retry_after("172800", now) == until
    assert collector.retry_after("invalid", now) is None
    assert collector.retry_after("Mon, 01 Jan 2024 00:00:00 GMT", now) == now
    assert scheduling.backoff(3600, 100) == 86400


def test_429_honored_and_host_deferral_not_failure(db, monkeypatch):
    now = datetime.now(UTC)
    until = now + timedelta(days=2)
    with Session(db) as s:
        s.add_all([approved("One", "example.org", schedule_enabled=True, next_run_at=now),
                   approved("Two", "www.example.org", schedule_enabled=True, next_run_at=now)])
        s.commit()
        def fail(url, **kwargs):
            raise collector.FeedHTTPError(429, retry_at=until, host="example.org")
        monkeypatch.setattr(collector, "fetch_feed", fail)
        with pytest.raises(collector.FeedHTTPError):
            collector.collect_source(s, s.get(Source, 1))
        src = s.get(Source, 1)
        assert scheduling.aware(src.retry_not_before) == until and src.failure_count == 1
        def deferred(url, **kwargs):
            kwargs["reserve"]("www.example.org")
            pytest.fail("request should have been deferred")
        monkeypatch.setattr(collector, "fetch_feed", deferred)
        with pytest.raises(scheduling.HostDeferred):
            collector.collect_source(s, s.get(Source, 2))
        assert s.get(Source, 2).failure_count == 0
        run = s.scalar(select(CollectionRun).where(CollectionRun.source_id == 2))
        assert run.status == "deferred" and run.error_count == 0
        with pytest.raises(scheduling.CollectionUnavailable):
            collector.collect_source(s, src)


def test_real_fetch_contract_etag_304_and_redirect_scope(db, monkeypatch):
    responses = [
        (200, {"ETag": '"v1"', "Last-Modified": "Mon, 01 Jan 2024 00:00:00 GMT"}, PAYLOAD),
        (304, {}, b""),
        (302, {"Location": "https://other.example/feed"}, b""),
        (200, {}, PAYLOAD),
        (429, {"Retry-After": "120"}, b""),
    ]
    seen = []
    class Response:
        def __init__(self, status, headers, body):
            self.status, self.headers, self.stream = status, headers, BytesIO(body)
        def getheader(self, key, default=None):
            return self.headers.get(key, default)
        def read1(self, n):
            return self.stream.read(n)
        def close(self):
            self.stream.close()
    class Conn:
        def __init__(self, host):
            self.host = host
        def connect(self): pass
        def request(self, method, path, headers):
            seen.append((self.host, headers))
        def getresponse(self):
            return Response(*responses.pop(0))
        def close(self): pass
    def resolve(url):
        p = urlsplit(url)
        return p, p.hostname, 443, [ipaddress.ip_address("93.184.216.34")]
    monkeypatch.setattr(collector, "resolve_public_url", resolve)
    monkeypatch.setattr(collector, "pinned_connection", lambda host, *args: Conn(host))
    monkeypatch.setattr(scheduling, "HOST_GAP_SECONDS", 0)
    with Session(db) as s:
        s.add(approved("One", "example.org"))
        s.commit()
        first = collector.collect_source(s, s.get(Source, 1))
        assert first.http_status == 200 and first.inserted_count == 1
        second = collector.collect_source(s, s.get(Source, 1))
        assert second.http_status == 304 and second.status == "completed" and second.inserted_count == 0
        assert s.get(Source, 1).etag == '"v1"'
        collector.collect_source(s, s.get(Source, 1))
        assert seen[1][1]["If-None-Match"] == '"v1"'
        assert seen[1][1]["If-Modified-Since"] == "Mon, 01 Jan 2024 00:00:00 GMT"
        assert seen[2][1]["If-None-Match"] == '"v1"'
        assert seen[3][0] == "other.example" and "If-None-Match" not in seen[3][1]
        assert s.get(Source, 1).etag is None
        with pytest.raises(collector.FeedHTTPError) as exc:
            collector.collect_source(s, s.get(Source, 1))
        assert exc.value.status == 429 and exc.value.retry_at > datetime.now(UTC)
        assert s.scalar(select(func.count()).select_from(Article)) == 1


def test_cli_source_lifecycle_probe_and_health(db, monkeypatch, capsys):
    from app import cli
    factory = sessionmaker(bind=db, expire_on_commit=False)
    monkeypatch.setattr(cli, "SessionLocal", factory)
    monkeypatch.setattr(cli, "validate_public_url", lambda url: url)
    monkeypatch.setattr(collector, "fetch_feed", lambda url, **kw: collector.FetchResult(200, PAYLOAD, url))
    def command(*args):
        monkeypatch.setattr(sys, "argv", ["cli", *args])
        return cli.main()
    assert command("add-source", "Fixture", "https://example.org/rss") == 0
    assert command("enable-source", "1", "--schedule") == 1
    assert command("review-source", "1", "--publisher", "Fixture", "--permission-url", "https://example.org/terms",
                   "--permission-note", "Fixture only", "--confirm-permission") == 0
    assert command("edit-source", "1", "--interval", "60") == 1
    assert command("edit-source", "1", "--name", "Renamed", "--interval", "300") == 0
    assert command("test-source", "1") == 0
    assert command("enable-source", "1", "--schedule") == 0
    with Session(db) as s:
        src = s.get(Source, 1)
        assert src.name == "Renamed" and src.interval_seconds == 300 and src.schedule_enabled
        assert s.scalar(select(func.count()).select_from(Article)) == 0
        assert s.scalar(select(CollectionRun)).status == "tested"
    assert command("edit-source", "1", "--url", "https://other.example/rss") == 1
    assert command("disable-source", "1") == 0
    assert command("collect", "--source-id", "1") == 1
    capsys.readouterr()
    assert command("health") == 0
    data = json.loads(capsys.readouterr().out)
    assert not data["sources"][0]["enabled"]


def test_no_new_health_flag(db):
    with Session(db) as s:
        s.add(approved("Old", "example.org"))
        s.commit()
        s.add(Article(source_id=1, title="Fixture", canonical_url="https://example.org/old",
                      collected_at=datetime.now(UTC)-timedelta(days=7)))
        s.commit()
        assert "no_new_articles" in source_health(s)["sources"][0]["health_flags"]
