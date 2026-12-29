import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.collector import collect_source, parse_feed, validate_public_url
from app.db import Base, make_engine
from app.models import Article, CollectionRun, Source

RSS = b"""<?xml version="1.0"?><rss version="2.0"><channel><title>Example</title>
<item><title>First headline</title><link>https://example.org/a</link><description>Summary</description></item>
<item><title>Second headline</title><link>https://example.org/b</link></item>
</channel></rss>"""
ATOM = b"""<feed xmlns="http://www.w3.org/2005/Atom"><entry><title>Atom title</title><link href="https://example.org/c"/></entry></feed>"""

def test_rss_and_atom():
    assert len(parse_feed(RSS)) == 2
    assert parse_feed(ATOM)[0]["url"] == "https://example.org/c"

def test_unsafe_xml():
    with pytest.raises(ValueError):
        parse_feed(b'<!DOCTYPE x [<!ENTITY x SYSTEM "file:///etc/passwd">]><rss/>')

@pytest.mark.parametrize("url", ["http://127.0.0.1/feed", "http://localhost/rss", "file:///etc/passwd", "http://10.0.0.1/rss"])
def test_private_destinations_rejected(url):
    with pytest.raises(ValueError):
        validate_public_url(url)

def test_ingest_and_deduplicate(tmp_path):
    engine = make_engine(f"sqlite:///{tmp_path / 'feed.db'}")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        source = Source(name="Fixture", url="https://example.org/rss")
        session.add(source)
        session.commit()
        first = collect_source(session, source, payload=RSS)
        second = collect_source(session, source, payload=RSS)
        assert (first.found_count, first.inserted_count, second.inserted_count) == (2, 2, 0)
        assert session.scalar(select(func.count(Article.id))) == 2
        assert session.scalar(select(func.count(CollectionRun.id))) == 2
    engine.dispose()
