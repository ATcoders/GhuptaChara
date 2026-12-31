"""Offline enrollment and permission/collection regression tests."""
import sys

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, func
from sqlalchemy.orm import sessionmaker

from app import cli, collector
from app.api import get_session
from app.config import settings
from app.db import Base, make_engine
from app.main import app
from app.models import Article, AuditEvent, Source


@pytest.fixture
def factory(tmp_path, monkeypatch):
    engine = make_engine(f"sqlite:///{tmp_path / 'catalog.db'}")
    Base.metadata.create_all(engine)
    factory = sessionmaker(engine, expire_on_commit=False)
    monkeypatch.setattr(cli, "SessionLocal", factory)
    monkeypatch.setattr(settings, "auth_mode", "legacy")
    monkeypatch.setattr(settings, "access_token", "")
    monkeypatch.setattr(settings, "public_origin", "")
    def override():
        with factory() as session:
            yield session
    app.dependency_overrides[get_session] = override
    try:
        yield factory
    finally:
        app.dependency_overrides.pop(get_session, None)
        engine.dispose()


def command(monkeypatch, *args):
    monkeypatch.setattr(sys, "argv", ["cli", *args])
    return cli.main()


def test_preload_catalog_no_network_idempotent(factory, monkeypatch):
    from app.source_catalog import CATALOG
    def forbidden(*args, **kwargs):
        pytest.fail("Catalog registration must not fetch or resolve a feed")
    monkeypatch.setattr(collector, "resolve_public_url", forbidden)
    monkeypatch.setattr(collector, "fetch_feed", forbidden)
    assert len(CATALOG) >= 25
    existing = CATALOG[0]
    with factory() as session:
        session.add(Source(name="Operator's name", url=existing.url, publisher="Operator group",
                           enabled=False, review_status="paused"))
        session.commit()
    assert command(monkeypatch, "seed-catalog") == 0
    assert command(monkeypatch, "seed-catalog") == 0
    with factory() as session:
        rows = list(session.scalars(select(Source)))
        assert len(rows) == len(CATALOG)
        old = next(row for row in rows if row.url == existing.url)
        assert old.name == "Operator's name" and old.publisher == "Operator group"
        assert not old.enabled and old.review_status == "paused"
        assert all(r.review_status == "unreviewed" and not r.schedule_enabled
                   and r.permission_note is None and r.reviewed_at is None
                   for r in rows if r.id != old.id)
        assert session.scalar(select(func.count()).select_from(Article)) == 0
        assert session.scalar(select(func.count()).select_from(AuditEvent)
                              .where(AuditEvent.entity == "Source", AuditEvent.action == "create")) == len(CATALOG)
    assert command(monkeypatch, "collect") == 1


def test_catalog_api_and_reviewed_collection(factory, monkeypatch):
    from app.source_catalog import CATALOG
    client = TestClient(app, base_url="http://localhost")
    root = "/api/v1/sources"
    headers = {"Origin": "http://localhost", "X-GC-Write": "1"}
    assert client.get(root + "/catalog").json()["total"] == len(CATALOG)
    assert client.post(root + "/catalog/install").status_code == 403
    assert client.post(root + "/catalog/install", headers=headers).json()["added"] == len(CATALOG)
    assert client.post(root + "/catalog/install", headers=headers).json()["added"] == 0
    item = client.get(root).json()["sources"][0]
    sid = item["id"]
    assert item["catalog"]["focus"]
    assert client.post(f"{root}/{sid}/collect", headers=headers).status_code == 409
    details = {"publisher": item["publisher"], "source_kind": item["source_kind"],
               "review_status": "approved", "permission_url": item["catalog"]["info_url"],
               "permission_note": "Synthetic permission review for test", "confirmed": False}
    assert client.put(f"{root}/{sid}/review", headers=headers, json=details).status_code == 422
    details["confirmed"] = True
    assert client.put(f"{root}/{sid}/review", headers=headers, json=details).status_code == 200
    payload = b'<rss><channel><item><title>Trade talks</title><link>https://example.org/story</link><pubDate>Sun, 07 Jan 2024 12:00:00 GMT</pubDate></item></channel></rss>'
    calls = []
    def mock_fetch(url, **kwargs):
        calls.append(url)
        return collector.FetchResult(200, payload, url)
    monkeypatch.setattr(collector, "fetch_feed", mock_fetch)
    assert command(monkeypatch, "collect") == 0
    assert calls == [item["url"]]
    with factory() as session:
        assert session.scalar(select(func.count()).select_from(Article)) == 1


def test_catalog_entries_unique_and_safe_static_urls():
    from app.source_catalog import CATALOG
    assert len({f.url for f in CATALOG}) == len({f.name for f in CATALOG}) == len(CATALOG)
    assert len({f.publisher for f in CATALOG}) >= 20
    assert len({f.focus for f in CATALOG}) >= 5
    for f in CATALOG:
        for url in (f.url, f.info_url):
            assert url.startswith("https://") and collector.canonical_article_url(url)
        assert f.caution and 300 <= f.interval_seconds <= 86400


def test_concurrent_sqlite_catalog_install(factory):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier
    from app.source_catalog import CATALOG, seed_catalog

    barrier = Barrier(2)
    def install():
        with factory() as session:
            barrier.wait(timeout=5)
            return seed_catalog(session)["added"]
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = [pool.submit(install) for _ in range(2)]
        assert sum(r.result(timeout=15) for r in results) == len(CATALOG)
    with factory() as session:
        assert session.scalar(select(func.count()).select_from(Source)) == len(CATALOG)
        assert session.scalar(select(func.count()).select_from(AuditEvent)) == len(CATALOG)
