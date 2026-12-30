import base64
import pytest
from fastapi.testclient import TestClient
from app.config import settings
from app.main import app
from app.collector import parse_feed

def test_access_control(monkeypatch):
    monkeypatch.setattr(settings, "access_token", "a" * 40)
    client = TestClient(app, base_url="http://localhost")
    assert client.get("/health").status_code == 200
    assert client.get("/dashboard").status_code == 401
    assert client.get("/api/v1/articles").status_code == 401
    auth = base64.b64encode(("analyst:" + "a" * 40).encode()).decode()
    response = client.get("/dashboard", headers={"Authorization": "Basic " + auth})
    assert response.status_code == 200
    assert response.headers["X-Frame-Options"] == "DENY"

def test_utf16_xml_rejected():
    with pytest.raises(ValueError):
        parse_feed("<rss/>".encode("utf-16"))
