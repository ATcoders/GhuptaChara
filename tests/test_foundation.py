from fastapi.testclient import TestClient
from sqlalchemy import inspect
from app.main import app
from app.db import Base, make_engine
from app.models import Source  # noqa: F401

def test_health():
    response = TestClient(app).get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "service": "ghuptachara"}

def test_root():
    response = TestClient(app).get("/")
    assert response.status_code == 200
    assert response.json()["docs"] == "/docs"

def test_schema_creation(tmp_path):
    engine = make_engine(f"sqlite:///{tmp_path / 'test.db'}")
    Base.metadata.create_all(engine)
    assert {"sources", "articles", "collection_runs"}.issubset(set(inspect(engine).get_table_names()))
    engine.dispose()
