from fastapi.testclient import TestClient
from app.main import app

def test_dashboard_served():
    response = TestClient(app, base_url="http://localhost").get("/dashboard")
    assert response.status_code == 200
    assert "GhuptaChara" in response.text
    assert "text/html" in response.headers["content-type"]
