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


def test_https_reverse_proxy_write_and_csrf(monkeypatch, tmp_path):
    """TLS terminates at proxy: ASGI sees HTTP but browser origin is HTTPS."""
    from types import SimpleNamespace
    from sqlalchemy.orm import Session
    from sqlalchemy import select, func
    from app import main
    from app.api import get_session
    from app.db import Base, make_engine
    from app.models import ResearchCase

    token = "test-only-" + "a" * 32
    monkeypatch.setattr(main, "settings", SimpleNamespace(access_token=token,
                                                        public_origin="https://analyst.example"))
    engine = make_engine(f"sqlite:///{tmp_path / 'reverse-proxy.db'}")
    Base.metadata.create_all(engine)
    def override():
        with Session(engine) as s:
            yield s
    app.dependency_overrides[get_session] = override
    payload = {"title": "Proxy fixture", "question": "What happened?", "hypothesis": "Test",
               "query": "trade", "as_of": "2024-01-14", "days": 7}
    path = "/api/v1/research/cases"
    headers = {"Origin": "https://analyst.example", "X-GC-Write": "1"}
    try:
        with TestClient(app, base_url="http://internal-service:8000", headers={"Authorization": "Basic " + base64.b64encode(("analyst:" + token).encode()).decode()}) as client:
            result = client.post(path, json=payload, headers=headers)
            assert result.status_code == 201, result.text
            for origin in ("https://evil.example", "http://analyst.example", "https://analyst.example.evil.example",
                           "https://analyst.example:444", "http://internal-service:8000", "null"):
                result = client.post(path, json=payload, headers={**headers, "Origin": origin,
                                     "X-Forwarded-Proto": "https", "X-Forwarded-Host": origin, "Forwarded": "proto=https"})
                assert result.status_code == 403, (origin, result.text)
            assert client.post(path, json=payload, headers={"Origin": headers["Origin"]}).status_code == 403
            assert client.post(path, json=payload, headers=[("Origin", headers["Origin"]),
                ("Origin", "https://evil.example"), ("X-GC-Write", "1")]).status_code == 403
            assert client.post(path, json=payload, headers={**headers, "Sec-Fetch-Site": "cross-site"}).status_code == 403
            # Trusted non-browser clients retain the explicit write header contract.
            assert client.post(path, json=payload, headers={"X-GC-Write": "1"}).status_code == 201
        with Session(engine) as s:
            assert s.scalar(select(func.count()).select_from(ResearchCase)) == 2
    finally:
        app.dependency_overrides.pop(get_session, None)
        engine.dispose()


@pytest.mark.parametrize("value", [
    "http://analyst.example", "https://analyst.example/path", "https://user@analyst.example",
    "https://analyst.example?x=1", "https://*.example", "https://analyst.example:0",
    "https://analyst.example#fragment", "https://[::1]evil", "null", "https://analyst.example https://evil.example",
])
def test_public_origin_configuration_rejects_unsafe_values(value):
    from app.config import Settings
    with pytest.raises(ValueError):
        Settings(public_origin=value, _env_file=None)


def test_public_origin_configuration_normalizes_default_port():
    from app.config import Settings
    from app.origin import write_origin_allowed
    assert Settings(public_origin="https://ANALYST.example:443/", _env_file=None).public_origin == "https://analyst.example"
    assert write_origin_allowed(["https://analyst.example:443"], "https://analyst.example")
    assert not write_origin_allowed(["https://analyst.example/"], "https://analyst.example")
    assert not write_origin_allowed(["https://analyst.example\x00"], "https://analyst.example")

def test_unconfigured_proxy_headers_cannot_override_origin(monkeypatch):
    monkeypatch.setattr(settings, "public_origin", "")
    monkeypatch.setattr(settings, "access_token", "a" * 40)
    auth = "Basic " + base64.b64encode(("analyst:" + "a" * 40).encode()).decode()
    with TestClient(app, base_url="http://localhost", headers={"Authorization": auth}) as client:
        response = client.post("/api/v1/research/cases", json={}, headers={
            "Origin": "https://evil.example", "X-GC-Write": "1",
            "X-Forwarded-Proto": "https", "X-Forwarded-Host": "evil.example",
            "Forwarded": "proto=https;host=evil.example"})
        assert response.status_code == 403
