"""Visual-intelligence acceptance and failure paths, using synthetic public news."""
from datetime import date, datetime, timedelta, timezone
from io import BytesIO
import json
import base64
import os
import shutil
import sqlite3
import subprocess
import sys

from fastapi.testclient import TestClient
from PIL import Image, ImageDraw, PngImagePlugin
import pytest
from sqlalchemy import select, func
from sqlalchemy.orm import Session, sessionmaker

from app import auth
from app.api import get_session
from app.config import settings
from app.db import Base, make_engine
from app.image_clues import inspect_image, MAX_BYTES
from app.main import app
from app.models import Account, Article, AuditEvent, ImageInspection, LocationAssessment, Source, StoryArticle
from app.stories import cluster_batch
from app.visual import visual_snapshot
from test_phase4 import PASSWORD, HEADERS

NOW = datetime(2024, 1, 15, 12, tzinfo=timezone.utc)
ASOF = NOW.date()
BASE = "/api/v1/visual"
HEADLINE = "India trade ministers meet World Bank delegation in Pune"
EXCERPT = "Public officials reported an annual development trade meeting between regional institutions and World Bank representatives."


def seed_visual(s):
    encoded = auth.password_hash(PASSWORD)
    for role in ("admin", "analyst", "reviewer", "viewer"):
        s.add(Account(username=f"{role}1", role=role, password_hash=encoded))
    articles = []
    for i, (publisher, review) in enumerate([("Alpha", "approved"), ("Beta", "approved"), ("Gamma", "approved"),
                                           (" alpha ", "approved"), ("Unknown", "unreviewed"), ("Delta", "approved"),
                                           ("Epsilon", "approved")]):
        source = Source(name=f"Public feed {i}", publisher=publisher, url=f"https://news{i}.example/rss",
                        review_status=review, permission_url=f"https://news{i}.example/terms", permission_note="Synthetic acceptance")
        s.add(source)
        s.flush()
        title = HEADLINE if i != 5 else HEADLINE + " today"
        published = None if i == 6 else NOW+timedelta(minutes=10*i) if i != 5 else NOW+timedelta(hours=4)
        a = Article(source_id=source.id, title=title, summary=EXCERPT if i != 5 else
                    "Ministers described the public development meeting and a separate World Bank programme.",
                    canonical_url=f"https://news{i}.example/report", published_at=published, collected_at=NOW+timedelta(days=1))
        s.add(a)
        s.flush()
        articles.append(a.id)
    s.commit()
    cluster_batch(s)
    s.commit()
    story_id = s.get(StoryArticle, articles[0]).story_id
    return story_id, articles


@pytest.fixture
def setup(tmp_path, monkeypatch):
    engine = make_engine(f"sqlite:///{tmp_path/'visual.db'}")
    Base.metadata.create_all(engine)
    factory = sessionmaker(engine, expire_on_commit=False)
    with factory() as s:
        story, ids = seed_visual(s)
    monkeypatch.setattr(auth, "SessionLocal", factory)
    monkeypatch.setattr(settings, "auth_mode", "accounts")
    def override():
        with factory() as s:
            yield s
    app.dependency_overrides[get_session] = override
    try:
        yield engine, story, ids
    finally:
        app.dependency_overrides.pop(get_session, None)
        engine.dispose()


def client(role):
    return TestClient(app, base_url="http://localhost", headers={"Authorization": "Basic "+base64.b64encode(f"{role}1:{PASSWORD}".encode()).decode()})


def test_visual_map_graph_and_sync_evidence(setup):
    engine, story, ids = setup
    with Session(engine) as s:
        result = visual_snapshot(s, as_of=ASOF, days=1)
    assert result["scope"]["sampled_reports"] == 6
    assert result["scope"]["sampled_stories"] == 1  # undated story excluded
    assert len(result["locations"]) == 1
    loc = result["locations"][0]
    assert loc["region"] == "India" and loc["anchor"] == (22, 79)
    assert loc["confidence"] == "low" and loc["basis"] == "unverified_mention"
    assert [n["label"] for n in result["graph"]["nodes"] if n["kind"] == "region"] == ["India"]
    evidence = {a["id"] for a in result["evidence"]}
    assert ids[6] not in evidence
    for edge in result["graph"]["edges"]:
        assert edge["report_count"] == len(edge["article_ids"])
        assert set(edge["article_ids"]) <= evidence
    flags = result["synchronized_candidates"]
    assert len(flags) == 1
    f = flags[0]
    assert f["publisher_groups"] == 3 and f["report_count"] == 4
    assert f["story_id"] == story and f["span_seconds"] == 30*60
    assert set(f["article_ids"]) == set(ids[:4])
    assert "Not proof of coordination" in result["method"]


def test_window_empty_and_bounds(setup):
    engine, _, _ = setup
    with Session(engine) as s:
        assert visual_snapshot(s, as_of=date(2024, 1, 14), days=1)["scope"]["eligible_stories"] == 0
        with pytest.raises(ValueError):
            visual_snapshot(s, as_of=ASOF, days=91)


def test_location_citations_roles_and_history(setup):
    engine, story, ids = setup
    path = f"{BASE}/stories/{story}/assessments"
    data = {"region": "India", "confidence": "high", "reason": "Reviewed public meeting records report a location.",
            "article_ids": [ids[0], ids[5]]}
    with client("viewer") as c:
        assert c.get(BASE+"/snapshot?as_of=2024-01-15&days=1").status_code == 200
        assert c.post(path, json=data, headers=HEADERS).status_code == 403
        assert c.get(BASE+"/images").status_code == 403
    with client("analyst") as c:
        assert c.post(path, json=data).status_code == 403
        assert c.post(path, json={**data, "region": "Japan"}, headers=HEADERS).status_code == 422
        assert c.post(path, json={**data, "article_ids": [ids[6]]}, headers=HEADERS).status_code == 422
        assert c.post(path, json={**data, "article_ids": [ids[0], ids[1]]}, headers=HEADERS).status_code == 422
        assert c.post(path, json={**data, "article_ids": [ids[0], ids[4]]}, headers=HEADERS).status_code == 422
        a = c.post(path, json=data, headers=HEADERS)
        assert a.status_code == 201, a.text
        assert len(a.json()["citations"]) == 2
        b = c.post(path, json={**data, "confidence": "not_supported", "reason": "Location not established by this coverage."}, headers=HEADERS)
        assert b.status_code == 201
        history = c.get(path+"?region=India").json()
        assert history["total"] == 2
        assert history["assessments"][0]["confidence"] == "not_supported"
        loc = c.get(BASE+"/snapshot?as_of=2024-01-15&days=1").json()["locations"][0]
        assert loc["confidence"] == "not_supported" and loc["basis"] == "analyst_assessment"
    with client("viewer") as c:
        loc = c.get(BASE+"/snapshot?as_of=2024-01-15&days=1").json()["locations"][0]
        assert loc["confidence"] == "low" and loc["assessment"] is None
        assert c.get(path+"?region=India").status_code == 403
    with Session(engine) as s:
        assert s.scalar(select(func.count()).select_from(LocationAssessment)) == 2
        assert s.scalar(select(func.count()).select_from(AuditEvent).where(AuditEvent.entity == "LocationAssessment")) == 2


def image_bytes(kind="PNG", *, variant=False, metadata=True):
    img = Image.new("RGB", (96, 64), "#eeeeee")
    draw = ImageDraw.Draw(img)
    draw.rectangle((4, 4, 35, 30), fill="#242424")
    draw.ellipse((40, 24, 88, 57), fill="#447799")
    if variant:
        draw.rectangle((3, 2, 5, 3), fill="#222222")
    buf = BytesIO()
    opts = {}
    if kind == "PNG" and metadata:
        info = PngImagePlugin.PngInfo()
        info.add_text("Software", "Adobe Photoshop")
        info.add_text("Author", "PRIVATE TEST NAME")
        opts["pnginfo"] = info
    img.save(buf, format=kind, **opts)
    return buf.getvalue()


def test_redacted_image_inspection_and_reuse(setup):
    engine, _, ids = setup
    raw = image_bytes()
    clues = inspect_image(raw, "image/png")
    assert clues["metadata_clues"]["recognized_editing_software"] == ["Photoshop"]
    assert "PRIVATE TEST NAME" not in json.dumps(clues)
    assert clues["visual_hash"]
    same_pixels = inspect_image(image_bytes(metadata=False), "image/png")
    assert clues["sha256"] != same_pixels["sha256"]
    assert clues["pixel_sha256"] == same_pixels["pixel_sha256"]
    with client("analyst") as c:
        def upload(article, data, media="image/png", confirmed=True):
            return c.post(BASE+f"/images?article_id={article}&confirmed={str(confirmed).lower()}",
                          content=data, headers={**HEADERS, "Content-Type": media})
        assert upload(ids[0], raw, confirmed=False).status_code == 422
        assert upload(ids[4], raw).status_code == 422
        assert upload(ids[0], b"not an image").status_code == 422
        assert upload(ids[0], raw, "image/jpeg").status_code == 422
        assert upload(ids[0], b"x", "image/svg+xml").status_code == 415
        assert upload(ids[0], b"x"*(MAX_BYTES+1)).status_code == 413
        assert c.post(BASE+f"/images?article_id={ids[0]}&confirmed=true", content=raw,
                      headers={"Content-Type": "image/png"}).status_code == 403
        a = upload(ids[0], raw).json()
        assert a["created"]
        retry = upload(ids[0], raw).json()
        assert not retry["created"] and retry["image"]["id"] == a["image"]["id"]
        b = upload(ids[1], raw).json()
        assert b["created"]
        c2 = upload(ids[2], image_bytes(metadata=False)).json()
        assert c2["created"]
        assert upload(ids[3], image_bytes(variant=True)).status_code == 200
        r = c.get(BASE+f"/images/{a['image']['id']}").json()
        assert r["exact_total"] == 2
        assert {m["kind"] for m in r["exact_matches"]} == {"identical_file", "identical_rendered_pixels"}
        assert r["similarity_candidates"][0]["kind"] == "perceptual_similarity_candidate"
        assert "not proof" in r["notice"]
    with client("reviewer") as c:
        assert c.get(BASE+"/images").json()["total"] == 4
        assert c.post(BASE+f"/images?article_id={ids[0]}&confirmed=true", content=raw,
                      headers={**HEADERS, "Content-Type": "image/png"}).status_code == 403
    with Session(engine) as s:
        rows = s.scalars(select(ImageInspection)).all()
        assert len(rows) == 4
        assert "PRIVATE TEST NAME" not in json.dumps([r.metadata_clues for r in rows])
        assert s.scalar(select(func.count()).select_from(AuditEvent).where(AuditEvent.entity == "ImageInspection")) == 4


def test_bad_and_low_detail_images(monkeypatch):
    flat = Image.new("RGB", (10, 10), "white")
    buf = BytesIO()
    flat.save(buf, format="PNG")
    assert inspect_image(buf.getvalue(), "image/png")["visual_hash"] is None
    monkeypatch.setattr("app.image_clues.MAX_PIXELS", 50)
    with pytest.raises(ValueError):
        inspect_image(buf.getvalue(), "image/png")
    animated = BytesIO()
    flat.save(animated, "WEBP", save_all=True, append_images=[Image.new("RGB", (10, 10), "black")],
              duration=100, loop=0)
    with pytest.raises(ValueError):
        inspect_image(animated.getvalue(), "image/webp")


def test_visual_page_and_basemap(setup):
    with client("analyst") as c:
        page = c.get("/visual")
        assert page.status_code == 200 and "sha256-" in page.headers["Content-Security-Policy"]
        assert "Event map" in page.text and "Image checks" in page.text
        base = c.get(BASE+"/basemap").json()
        assert len(base["rings"]) > 20 and base["source"].startswith("Natural Earth")
        assert c.get(BASE+"/capabilities").json()["can_assess"] is True


def test_upgrade_0008_backup_and_readiness(tmp_path, monkeypatch):
    original = tmp_path/"before.db"
    copy = tmp_path/"copy.db"
    env = {**os.environ, "GC_DATABASE_URL": f"sqlite:///{original}"}
    subprocess.run([sys.executable, "-m", "alembic", "upgrade", "0008"], env=env, check=True, capture_output=True)
    with sqlite3.connect(original) as c:
        c.execute("INSERT INTO sources (id,name,url) VALUES (5,'Legacy','https://example.test/rss')")
        c.execute("INSERT INTO articles (id,source_id,title,canonical_url,collected_at) VALUES (6,5,'Old report','https://example.test/a','2024-01-01')")
        c.commit()
    shutil.copy2(original, copy)
    engine = make_engine(f"sqlite:///{copy}")
    def override():
        with Session(engine) as session:
            yield session
    monkeypatch.setattr(settings, "auth_mode", "legacy")
    monkeypatch.setattr(settings, "access_token", "")
    app.dependency_overrides[get_session] = override
    try:
        with TestClient(app, base_url="http://localhost") as c:
            assert c.get("/ready").status_code == 503
            env["GC_DATABASE_URL"] = f"sqlite:///{copy}"
            subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], env=env, check=True, capture_output=True)
            subprocess.run([sys.executable, "-m", "alembic", "check"], env=env, check=True, capture_output=True)
            assert c.get("/ready").status_code == 200
        with sqlite3.connect(original) as c:
            assert c.execute("SELECT version_num FROM alembic_version").fetchone()[0] == "0008"
        with sqlite3.connect(copy) as c:
            assert c.execute("SELECT id,title FROM articles").fetchone() == (6, "Old report")
            assert c.execute("SELECT version_num FROM alembic_version").fetchone()[0] == "0009"
    finally:
        app.dependency_overrides.pop(get_session, None)
        engine.dispose()


def test_visual_sample_caps(setup, monkeypatch):
    engine, _, _ = setup
    monkeypatch.setattr("app.visual.MAX_REPORTS", 2)
    monkeypatch.setattr("app.visual.MAX_EDGES", 1)
    with Session(engine) as s:
        result = visual_snapshot(s, as_of=ASOF, days=1)
    assert result["scope"]["sampled_reports"] == 2
    assert result["scope"]["report_limited_stories"] == 1
    assert result["graph"]["truncated"] and len(result["graph"]["edges"]) == 1
    assert not result["synchronized_candidates"]
    records = {a["id"] for a in result["evidence"]}
    assert set(result["locations"][0]["article_ids"]) <= records


def test_image_upload_deadline_releases_slot(monkeypatch):
    import asyncio
    from types import SimpleNamespace
    from fastapi import HTTPException
    from app import visual_api

    class SlowRequest:
        def __init__(self):
            self.headers = {"content-type": "image/png"}
            self.state = SimpleNamespace(principal=auth.Principal(1, "analyst", "analyst"))

        async def stream(self):
            yield b"data"
            await asyncio.sleep(0.05)
            yield b"more"

    monkeypatch.setattr(visual_api, "UPLOAD_TIMEOUT_SECONDS", 0.01, raising=False)
    # A trickling body must finish/refuse before decoding or opening a write transaction.
    with pytest.raises(HTTPException) as e:
        asyncio.run(visual_api.upload_image(SlowRequest(), article_id=1, confirmed=True, session=None))
    assert e.value.status_code == 408
    slots = visual_api.UPLOAD_SLOTS
    assert all(slots.acquire(blocking=False) for _ in range(4))
    for _ in range(4):
        slots.release()
