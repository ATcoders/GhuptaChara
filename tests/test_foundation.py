from fastapi.testclient import TestClient
from sqlalchemy import inspect
from app.main import app
from app.db import Base, make_engine
from app.models import Source  # noqa: F401

def test_health():
    response = TestClient(app, base_url="http://localhost").get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "service": "ghuptachara"}

def test_root():
    response = TestClient(app, base_url="http://localhost").get("/")
    assert response.status_code == 200
    assert response.json()["docs"] == "/docs"

def test_schema_creation(tmp_path):
    engine = make_engine(f"sqlite:///{tmp_path / 'test.db'}")
    Base.metadata.create_all(engine)
    assert {"sources", "articles", "collection_runs"}.issubset(set(inspect(engine).get_table_names()))
    engine.dispose()


def test_readiness_and_sqlite_constraints(tmp_path):
    from sqlalchemy.orm import Session
    from sqlalchemy.exc import IntegrityError
    import pytest
    from app.api import get_session
    from app.models import Article

    engine = make_engine(f"sqlite:///{tmp_path / 'ready.db'}")

    def override():
        with Session(engine) as session:
            yield session

    app.dependency_overrides[get_session] = override
    try:
        with TestClient(app, base_url="http://localhost") as client:
            assert client.get("/ready").status_code == 503
            Base.metadata.create_all(engine)
            assert client.get("/ready").json() == {"status": "ready"}
        with Session(engine) as session:
            session.add(Article(source_id=9999, title="orphan", canonical_url="https://example.org/orphan"))
            with pytest.raises(IntegrityError):
                session.commit()
    finally:
        app.dependency_overrides.pop(get_session, None)
        engine.dispose()
