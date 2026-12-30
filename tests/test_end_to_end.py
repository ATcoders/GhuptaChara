"""Fixture-based collection-to-dashboard integration test."""
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session
from app.api import get_session
from app.collector import collect_source
from app.db import Base, make_engine
from app.main import app
from app.models import Source

def test_collection_to_dashboard(tmp_path):
    engine = make_engine(f"sqlite:///{tmp_path / 'integration.db'}")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        source = Source(name="Test feed", url="https://example.org/rss")
        session.add(source)
        session.commit()
        payload = b"<rss><channel><item><title>Diplomatic summit peace treaty</title><link>https://example.org/story</link></item></channel></rss>"
        assert collect_source(session, source, payload=payload).inserted_count == 1
    def override():
        with Session(engine) as session:
            yield session
    app.dependency_overrides[get_session] = override
    try:
        client = TestClient(app, base_url="http://localhost")
        assert client.get("/dashboard").status_code == 200
        assert len(client.get("/api/v1/articles").json()) == 1
        report = client.get("/api/v1/overview").json()
        assert report["topic_counts"]["geopolitics"] == 1
        assert report["evidence"][0]["url"] == "https://example.org/story"
        assert len(client.get("/api/v1/search", params={"q": "summit"}).json()) == 1
        assert "Diplomatic summit" in client.get("/api/v1/export.csv").text
    finally:
        app.dependency_overrides.pop(get_session, None)
        engine.dispose()
