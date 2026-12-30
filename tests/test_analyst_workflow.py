"""Independent, fictional analyst acceptance scenarios with known ground truth."""
from datetime import date, datetime, timezone
import csv
from io import StringIO

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api import get_session
from app.brief import build_brief
from app.collector import collect_source, parse_feed
from app.db import Base, make_engine
from app.intelligence import analyze
from app.main import app
from app.models import Article, CollectionRun, Source

AS_OF = date(2024, 1, 14)
RSS = b'''<rss><channel>
<item><title>Tariffs &amp; trade</title><link>https://news.example/story?utm_source=feed&amp;id=7#part</link>
<description><![CDATA[<p>Trade talks</p><script>fake</script><p>continue.</p>]]></description>
<pubDate>Sun, 07 Jan 2024 23:30:00 -0200</pubDate></item>
<item><title>Same article</title><link>https://news.example/story?id=7</link></item>
<item><title>Unknown date</title><link>https://news.example/unknown</link><pubDate>bad date</pubDate></item>
<item><title>Invalid URL</title><link>http://[broken</link></item>
<item><title>Unsafe</title><link>https://user:secret@news.example/article</link></item>
</channel></rss>'''


def test_feed_dates_text_urls_and_backfill(tmp_path):
    rows = parse_feed(RSS)
    assert len(rows) == 3
    assert rows[0]["url"] == rows[1]["url"] == "https://news.example/story?id=7"
    assert rows[0]["published_at"] == datetime(2024, 1, 8, 1, 30, tzinfo=timezone.utc)
    assert rows[0]["summary"] == "Trade talks continue."
    assert rows[2]["published_at"] is None
    engine = make_engine(f"sqlite:///{tmp_path / 'data.db'}")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        source = Source(name="Example", url="https://news.example/rss")
        session.add(source)
        session.commit()
        first = collect_source(session, source, payload=RSS)
        assert (first.found_count, first.inserted_count) == (3, 2)
        second = collect_source(session, source, payload=RSS)
        assert second.inserted_count == 0
        updated = RSS.replace(b"bad date", b"Mon, 08 Jan 2024 09:00:00 GMT")
        collect_source(session, source, payload=updated)
        assert session.scalar(select(Article).where(Article.canonical_url.endswith("/unknown"))).published_at is not None
        with pytest.raises(Exception):
            collect_source(session, source, payload=b"<malformed")
        run = session.scalar(select(CollectionRun).order_by(CollectionRun.id.desc()).limit(1))
        assert (run.source_id, run.status, run.error_kind) == (source.id, "failed", "ParseError")
    engine.dispose()


def test_atom_published_not_updated():
    payload = b'''<feed xmlns="http://www.w3.org/2005/Atom">
    <entry><title>Published</title><link href="https://example.org/p"/>
    <published>2024-01-08T08:00:00+05:30</published><updated>2024-01-09T12:00:00Z</updated></entry>
    <entry><title>Updated only</title><link href="https://example.org/u"/><updated>2024-01-10T10:00:00Z</updated></entry>
    </feed>'''
    first, second = parse_feed(payload)
    assert first["published_at"] == datetime(2024, 1, 8, 2, 30, tzinfo=timezone.utc)
    assert second["published_at"] is None


def seed(session):
    """All names and stories are fabricated. Dates/counts are intentionally controlled."""
    srcs = [Source(name=n, url=f"https://{n.lower()}.example/rss") for n in ("Alpha", "Beta", "Gamma", "Untried")]
    session.add_all(srcs)
    session.flush()

    def add(source, slug, title, published, summary=""):
        session.add(Article(source_id=source.id, title=title, canonical_url=f"https://{source.name.lower()}.example/{slug}",
                            summary=summary, published_at=published,
                            collected_at=datetime(2024, 1, 15, 12, tzinfo=timezone.utc)))

    for src in srcs[:2]:
        for i in range(5):
            add(src, f"prior-{i}", "Copper trade talks" if i < 2 else "Diplomatic summit",
                datetime(2024, 1, 7, 23, 59, tzinfo=timezone.utc))
            add(src, f"current-{i}", "Tariffs on copper trade" if i < 4 else "Daily bulletin",
                datetime(2024, 1, 8, tzinfo=timezone.utc), "Publisher excerpt")
    for i in range(8):
        add(srcs[2], f"new-{i}", "Trade tariffs", datetime(2024, 1, 14, 23, 59, tzinfo=timezone.utc))
    add(srcs[0], "old", "Trade news from December", datetime(2023, 12, 20, tzinfo=timezone.utc))
    add(srcs[0], "undated", "=Trade formula", None)
    add(srcs[0], "future", "Trade news outside window", datetime(2024, 1, 15, tzinfo=timezone.utc))
    session.add_all([
        CollectionRun(source_id=srcs[0].id, status="completed", found_count=10, inserted_count=10,
                      finished_at=datetime(2024, 1, 15, 12, tzinfo=timezone.utc)),
        CollectionRun(source_id=srcs[0].id, status="failed", error_kind="ReadTimeout", error_count=1),
        CollectionRun(status="completed"),  # legacy, unattributed
    ])
    session.commit()


@pytest.fixture
def db(tmp_path):
    engine = make_engine(f"sqlite:///{tmp_path / 'analyst.db'}")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        seed(session)
    yield engine
    engine.dispose()


def test_known_window_and_source_mix(db):
    with Session(db) as session:
        result = build_brief(session, AS_OF)
    assert result["dated_articles_in_windows"] == 28
    assert (result["previous_total"], result["current_total"]) == (10, 18)
    assert result["undated_articles_excluded"] == 1
    assert sum(x["articles"] for x in result["daily"]) == 28
    assert len(result["daily"]) == 14
    economy = result["topics"]["economy"]
    assert (economy["previous"], economy["current"], economy["percent_change"]) == (4, 16, 300)
    assert economy["matched_share_change_pp"] == 40
    assert economy["current_source_count"] == 3
    assert all(e["url"].startswith("https://") for e in economy["evidence"])
    assert result["matched_source_count"] == 2
    assert result["tone_counts"]["no_signal"] == 18
    assert result["observations"]


def test_suppression_empty_search_and_sparse(db):
    with Session(db) as session:
        limited = build_brief(session, AS_OF, limit=5)
        assert limited["truncated"] is False and limited["topics"]["economy"]["current"] == 16
        assert limited["current_total"] == 18 and len(limited["evidence"]) == 5
        empty = build_brief(session, AS_OF, q="no-such-topic")
        assert empty["status"] == "no_data" and empty["current_total"] == 0
        sparse = build_brief(session, AS_OF, q="copper")
        assert sparse["current_total"] == 8
        assert sparse["topics"]["economy"]["matched_share_change_pp"] is None
        assert sparse["matched_source_status"] == "insufficient_data"


def test_analyst_api_search_health_and_exports(db):
    def override():
        with Session(db) as session:
            yield session

    app.dependency_overrides[get_session] = override
    try:
        with TestClient(app, base_url="http://localhost") as client:
            params = {"as_of": AS_OF.isoformat(), "days": 7}
            brief = client.get("/api/v1/brief", params=params).json()
            report = client.get("/api/v1/export.json", params=params)
            assert report.json() == brief
            assert "attachment" in report.headers["content-disposition"]
            assert client.get("/api/v1/trends", params=params).json()["topics"] == brief["topics"]
            assert client.get("/api/v1/brief?as_of=0001-01-01").status_code == 422
            rows = client.get("/api/v1/articles?q=COPPER&limit=2&offset=2").json()
            assert len(rows) == 2 and all("source_name" in x and "excerpt" in x for x in rows)
            assert client.get("/api/v1/articles?q=%25").json() == []
            csv_rows = list(csv.DictReader(StringIO(client.get("/api/v1/export.csv?q=formula").text)))
            assert csv_rows[0]["title"] == "'=Trade formula"
            assert csv_rows[0]["published_at"] == ""
            health = client.get("/api/v1/sources").json()
            assert health["legacy_unattributed_runs"] == 1
            assert health["sources"][0]["status"] == "failed"
            assert health["sources"][0]["last_success"] is not None
            assert health["sources"][3]["status"] == "not_collected"
    finally:
        app.dependency_overrides.pop(get_session, None)


@pytest.mark.parametrize(("title", "expected", "excluded"), [
    ("Intelligence agency releases annual report", set(), {"technology"}),
    ("Artificial intelligence and semiconductor trade", {"technology", "economy"}, {"security"}),
    ("Tariffs on natural gas imports", {"economy", "energy"}, {"climate"}),
    ("Ceasefire treaty and humanitarian aid for refugees", {"geopolitics", "security", "humanitarian"}, {"technology"}),
    ("Renewable electricity and emissions", {"climate", "energy"}, {"security"}),
])
def test_curated_topic_edge_cases(title, expected, excluded):
    item = analyze(title, "", "https://example.org/test")
    assert expected <= set(item.topics)
    assert not excluded & set(item.topics)


def test_related_coverage_is_bounded_and_source_linked(db):
    with Session(db) as session:
        result = build_brief(session, AS_OF)
    related = result["related_coverage"]
    assert related["current_sampled"] == 18
    group = next(g for g in related["groups"] if g["anchor_title"] == "Tariffs on copper trade")
    assert group["current_article_count"] == 8
    assert group["current_source_count"] == 2
    assert group["similar_prior_count"] == 0
    assert len(group["evidence"]) == 8
    assert "Not verified" in related["method"]
