"""Regression/acceptance fixtures for research, provenance, security and fair comparison."""
from datetime import datetime, timezone
from sqlalchemy import select
from sqlalchemy.orm import Session
from fastapi.testclient import TestClient
import pytest

from app.api import get_session
from app.coverage import mentions, publisher_balanced, coverage_explorer
from app.main import app
from app.models import Article, Source, ResearchSnapshot
from app.db import Base, make_engine
from test_analyst_workflow import seed

HEADERS = {"X-GC-Write": "1", "Origin": "http://localhost"}
CASE = {"title": "Copper coverage", "question": "How has reported coverage changed?",
        "hypothesis": "Coverage share is increasing.", "query": "copper", "as_of": "2024-01-14", "days": 7,
        "judgment": "Fixture evidence suggests a change in coverage.", "confidence": "low",
        "rationale": "Controlled sample; independent confirmation not established.",
        "gaps": "Check competing evidence and source completeness."}


@pytest.fixture
def db(tmp_path):
    engine = make_engine(f"sqlite:///{tmp_path / 'research.db'}")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        seed(session)
    yield engine
    engine.dispose()


@pytest.fixture
def client(db):
    def override():
        with Session(db) as s:
            yield s
    app.dependency_overrides[get_session] = override
    try:
        with TestClient(app, base_url="http://localhost") as c:
            yield c
    finally:
        app.dependency_overrides.pop(get_session, None)


def test_research_lifecycle_and_snapshot_immutability(client, db):
    r = client.post("/api/v1/research/cases", json=CASE, headers=HEADERS)
    assert r.status_code == 201, r.text
    case_id = r.json()["id"]
    path = f"/api/v1/research/cases/{case_id}"
    assert client.post(path + "/review", headers=HEADERS).status_code == 422
    articles = client.get("/api/v1/articles?q=copper").json()
    a, b = articles[:2]
    assert client.post(path + "/evidence", headers=HEADERS, json={
        "article_id": a["id"], "assessment": "supports", "note": "Fixture evidence supports."}).status_code == 201
    assert client.post(path + "/evidence", headers=HEADERS, json={
        "article_id": b["id"], "assessment": "challenges", "note": "Examine contrary coverage."}).status_code == 201
    captured = client.get(path).json()["evidence"][0]
    assert captured["article"]["title"] == a["title"]
    with Session(db) as s:
        article = s.get(Article, a["id"])
        article.title = "Changed after first capture"
        s.commit()
    assert client.post(path + "/evidence", headers=HEADERS, json={
        "article_id": a["id"], "assessment": "context", "note": "Updated assessment only."}).status_code == 201
    assert client.get(path).json()["evidence"][0]["article"]["title"] == a["title"]
    review = client.post(path + "/review", headers=HEADERS)
    assert review.status_code == 201, review.text
    snap_path = path + "/snapshots/" + str(review.json()["id"])
    original = client.get(snap_path).json()
    assert original["integrity_matches"]
    assert original["payload"]["case"]["status"] == "reviewed"
    assert original["payload"]["evidence"][0]["article"]["title"] == a["title"]
    assert client.put(path, headers=HEADERS, json={**CASE, "title": "Updated draft"}).json()["status"] == "draft"
    assert client.delete(path + "/evidence/" + str(captured["id"]), headers=HEADERS).status_code == 200
    assert client.get(snap_path + "/export").json() == original
    assert client.get("/api/v1/research/cases/999/snapshots/" + str(review.json()["id"])).status_code == 404
    with Session(db) as s:
        row = s.get(ResearchSnapshot, review.json()["id"])
        row.payload = {**row.payload, "unexpected": True}
        s.commit()
    assert not client.get(snap_path).json()["integrity_matches"]


def test_security_and_validation(client):
    path = "/api/v1/research/cases"
    assert client.post(path, json=CASE).status_code == 403
    assert client.post(path, json=CASE, headers={**HEADERS, "Origin": "https://unrelated.example"}).status_code == 403
    assert client.get("http://unrelated.example/health").status_code == 403
    assert client.post(path, json={**CASE, "as_of": "0001-01-01"}, headers=HEADERS).status_code == 422
    assert client.post(path, json={**CASE, "title": "   "}, headers=HEADERS).status_code == 422


def test_source_review_collect_retry_and_failure(client, monkeypatch):
    from app import collector
    path = "/api/v1/sources/2"
    assert client.post(path + "/collect", headers=HEADERS).status_code == 409
    data = {"publisher": "Synthetic publisher", "source_kind": "news", "review_status": "approved",
            "permission_url": "https://beta.example/terms", "permission_note": "Fixture only.", "confirmed": False}
    assert client.put(path + "/review", headers=HEADERS, json=data).status_code == 422
    r = client.put(path + "/review", headers=HEADERS, json={**data, "confirmed": True})
    assert r.status_code == 200 and r.json()["publisher"] == data["publisher"]
    feed = b'<rss><channel><item><title>New fixture</title><link>https://beta.example/new-fixture</link></item></channel></rss>'
    monkeypatch.setattr(collector, "fetch_feed", lambda url, **kwargs: feed)
    result = client.post(path + "/collect", headers=HEADERS)
    assert result.status_code == 200 and result.json()["new_articles"] == 1
    assert client.post(path + "/collect", headers=HEADERS).status_code == 429
    path = "/api/v1/sources/4"
    assert client.put(path + "/review", headers=HEADERS, json={**data, "confirmed": True}).status_code == 200

    def fail(url, **kwargs):
        raise collector.FeedHTTPError(429)

    monkeypatch.setattr(collector, "fetch_feed", fail)
    result = client.post(path + "/collect", headers=HEADERS)
    assert result.status_code == 502 and result.json()["error_kind"] == "HTTP_429"
    assert client.put(path + "/review", headers=HEADERS, json={**data, "review_status": "paused"}).status_code == 200
    assert client.post(path + "/collect", headers=HEADERS).status_code == 409
    assert client.get("/api/v1/sources").json()["sources"][3]["status"] == "failed"


def test_publisher_balance_removes_volume_mix_artifact():
    # Opposite topic shares, unchanged within each source but volumes swap.
    def rows(source, publisher, n, topic):
        return [{"source_id": source, "publisher": publisher, "topics": ["economy"] if topic else []}
                for _ in range(n)]
    before = rows(1, "Alpha", 90, True) + rows(2, "Beta", 10, False)
    after = rows(1, "Alpha", 10, True) + rows(2, "Beta", 90, False)
    topics = {"economy": {}}
    result = publisher_balanced(before, after, topics)
    assert result["eligible_groups"] == 2
    assert topics["economy"]["publisher_balanced_change_pp"] == 0
    # Two feed names but one publisher: comparison is withheld.
    same = rows(1, "Alpha", 10, True) + rows(3, "ALPHA", 10, False)
    result = publisher_balanced(same, same, topics)
    assert result["eligible_groups"] == 1
    assert topics["economy"]["publisher_balanced_change_pp"] is None


def test_geography_mentions_and_cross_topic_links():
    assert mentions("Indian trade and China", "The United States and NATO") == ["China", "India", "NATO", "United States"]
    assert mentions("Turkey dinner, polish the table", "South American exports") == []
    assert mentions("United", "States") == []
    item = {"id": 1, "title": "Trade talks", "url": "https://example.org/a", "source_name": "Fixture",
            "published_at": "2024-01-14T00:00:00Z", "source_id": 1, "mentions": ["China", "India"], "topics": ["economy", "geopolitics"]}
    explored = coverage_explorer([], [item])
    assert explored["co_mentions"][0]["pair"] == ["China", "India"]
    assert explored["topic_intersections"][0]["evidence"][0]["url"] == item["url"]


def test_quality_and_coverage_from_database(client, db):
    with Session(db) as s:
        a = s.scalar(select(Article).where(Article.canonical_url.endswith("/current-0")))
        a.title = "India and China trade talks"
        a.published_at = datetime(2024, 1, 9, tzinfo=timezone.utc)
        s.get(Source, a.source_id).publisher = "Fixture publisher"
        s.commit()
    report = client.get("/api/v1/brief?as_of=2024-01-14").json()
    assert report["quality"]["current"]["unknown_publisher_articles"] < 18
    assert report["quality"]["current"]["active_publication_days"] == 3
    assert report["coverage_explorer"]["mentions"][0]["current"] == 1
    assert report["coverage_explorer"]["co_mentions"][0]["pair"] == ["China", "India"]
    assert report["publisher_balance"]["eligible_groups"] == 2


def test_evaluation_metrics_and_mixed_language():
    from app.evaluate import evaluate
    from app.intelligence import analyze

    report = evaluate([
        {"id": "a", "title": "Trade agreement", "labels": ["economy"]},
        {"id": "b", "title": "Trade", "labels": []},
        {"id": "c", "title": "Investment", "labels": ["economy"]},
    ], version="keyword-v2")
    assert report["per_label"]["economy"]["f1"] == 0.5
    assert report["exact_match_accuracy"] == 0.3333
    assert len(report["errors"]) == 2
    mixed = analyze("Peace agreement amid crisis", "", "https://example.org/a")
    assert mixed.sentiment == "mixed"
    assert "technology" not in analyze("Artificial", "Intelligence", "https://example.org/a").topics


def test_curated_development_regression():
    import json
    from pathlib import Path
    from app.evaluate import evaluate

    path = Path(__file__).parents[1] / "evaluation" / "curated_topics.jsonl"
    result = evaluate([json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()])
    assert result["records"] == 30
    assert result["exact_match_accuracy"] >= 0.9  # development set, never field-accuracy claim
    assert result["micro"]["f1"] >= 0.95
