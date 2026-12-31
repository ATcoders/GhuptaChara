"""Command preview: existing API security and geographic display contracts."""
import base64
import hashlib
import json
from pathlib import Path

from fastapi.testclient import TestClient

from app.config import settings
from app.main import app
from app.visual_regions import REGION_ALIASES, REGION_ANCHORS
from test_phase4 import setup, client  # noqa: F401


def test_command_page_assets_and_existing_desks(monkeypatch):
    monkeypatch.setattr(settings, "auth_mode", "legacy")
    monkeypatch.setattr(settings, "access_token", "")
    with TestClient(app, base_url="http://localhost") as c:
        page = c.get("/command")
        assert page.status_code == 200
        script = page.text.split("<script>", 1)[1].split("</script>", 1)[0]
        digest = base64.b64encode(hashlib.sha256(script.encode()).digest()).decode()
        policy = page.headers["content-security-policy"]
        assert f"script-src 'sha256-{digest}';" in policy
        assert "frame-ancestors 'none'" in policy
        assert page.headers["referrer-policy"] == "no-referrer"
        regions = json.loads(script.split("/* geography */")[1].split("/* end geography */")[0])
        assert regions["anchors"] == {k: list(v) for k, v in REGION_ANCHORS.items()}
        assert regions["aliases"] == REGION_ALIASES
        assert "Threat level: Not assessed" in page.text
        assert "Client sites not available" in page.text
        assert "No marker does not mean an area is safe" in page.text
        for font in ("Rajdhani-Regular.ttf", "Rajdhani-SemiBold.ttf", "ShareTechMono-Regular.ttf"):
            asset = c.get("/command-assets/" + font)
            assert asset.status_code == 200 and asset.headers["content-type"] == "font/ttf"
            assert asset.content[:4] == b"\x00\x01\x00\x00"
            assert asset.content == (Path("app/fonts") / font).read_bytes()
        assert c.get("/command-assets/anything.ttf").status_code == 404
        assert c.get("/command-assets/%2e%2e%2fmain.py").status_code == 404
        for desk in ("dashboard", "research", "monitor", "workflow", "visual", "signals"):
            old_page = c.get("/" + desk)
            assert old_page.status_code == 200
            assert 'href="/command"' in old_page.text
        assert c.get("/api/v1/visual/basemap").json()["rings"]


def test_command_assets_require_authentication(monkeypatch):
    monkeypatch.setattr(settings, "auth_mode", "legacy")
    monkeypatch.setattr(settings, "access_token", "only-for-command-test")
    with TestClient(app, base_url="http://localhost") as c:
        assert c.get("/command").status_code == 401
        assert c.get("/command-assets/Rajdhani-Regular.ttf").status_code == 401
        assert c.get("/command", auth=("analyst", settings.access_token)).status_code == 200


def test_command_does_not_expand_viewer_permissions(setup):  # noqa: F811
    with client("viewer1") as c:
        assert c.get("/command").status_code == 200
        assert c.get("/api/v1/workflow/me").json()["role"] == "viewer"
        assert c.get("/research").status_code == 403
        assert c.get("/api/v1/workflow/audit").status_code == 403
        assert c.get("/api/v1/visual/capabilities").json()["can_assess"] is False
        assert c.get("/workflow?view=audit").status_code == 200
