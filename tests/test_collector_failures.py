"""Failure-path and malformed-feed regression tests."""
import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.collector import collect_source, parse_feed
from app.db import Base, make_engine
from app.models import Article, CollectionRun, Source


def test_malformed_feed_is_rejected():
    with pytest.raises(Exception):
        parse_feed(b"<rss><channel><item></rss>")


def test_failed_run_is_recorded(tmp_path):
    engine = make_engine(f"sqlite:///{tmp_path / 'failed.db'}")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        source = Source(name="Fixture", url="https://example.org/rss")
        session.add(source)
        session.commit()
        with pytest.raises(Exception):
            collect_source(session, source, payload=b"<invalid")
        assert session.scalar(select(func.count(Article.id))) == 0
        run = session.scalar(select(CollectionRun))
        assert run is not None
        assert run.status == "failed"
        assert run.error_count == 1
    engine.dispose()


def test_fetch_feed_http_contract(monkeypatch):
    """Use controlled HTTP responses (not a claim of live publisher access)."""
    import httpx
    from app import collector

    original = httpx.Client
    requests = []
    response = httpx.Response(200, content=b"<rss><channel/></rss>")

    def serve(request):
        requests.append(str(request.url))
        assert "GhuptaChara" in request.headers["User-Agent"]
        return response

    monkeypatch.setattr(collector, "validate_public_url", lambda url: url)
    monkeypatch.setattr(collector.httpx, "Client",
                        lambda **kw: original(transport=httpx.MockTransport(serve), **kw))
    assert collector.fetch_feed("https://example.org/rss") == b"<rss><channel/></rss>"
    response = httpx.Response(302, headers={"Location": "http://127.0.0.1/private"})
    with pytest.raises(httpx.HTTPStatusError):
        collector.fetch_feed("https://example.org/rss")
    assert requests == ["https://example.org/rss"] * 2
    response = httpx.Response(429)
    with pytest.raises(httpx.HTTPStatusError):
        collector.fetch_feed("https://example.org/rss")
    response = httpx.Response(200, content=b"x" * (collector.MAX_FEED_BYTES + 1))
    with pytest.raises(ValueError, match="maximum size"):
        collector.fetch_feed("https://example.org/rss")
