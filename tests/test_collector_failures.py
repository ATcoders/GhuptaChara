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
