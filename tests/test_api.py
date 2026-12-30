from fastapi.testclient import TestClient
from app.main import app

def test_router_registration():
    paths = set(TestClient(app, base_url="http://localhost").get("/openapi.json").json()["paths"])
    assert "/api/v1/articles" in paths
    assert "/api/v1/overview" in paths
    assert "/api/v1/trends" in paths

def test_invalid_pagination():
    response = TestClient(app, base_url="http://localhost").get("/api/v1/articles?limit=999999")
    assert response.status_code == 422
