"""Phase 4 security and evidence-gated workflow acceptance tests."""
from datetime import date, datetime, timezone
import json
import base64
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from app import auth, accounts
from app.api import get_session
from app.config import settings
from app.db import Base, make_engine
from app.main import app
from app.models import Account, Article, AuditEvent, AuthThrottle, ClaimAssessment, ReportDecision, ResearchCase, ResearchEvidence, Source
from app.brief import article_record
from app.provenance import content_hash

PASSWORD = "synthetic-test-secret-123!"
HEADERS = {"X-GC-Write": "1", "Origin": "http://localhost"}
API = "/api/v1/workflow"


def seed(s):
    # Shared hash only for synthetic acceptance accounts; production CLI uses per-account salts.
    encoded = auth.password_hash(PASSWORD)
    for user, role in (("admin1", "admin"), ("analyst1", "analyst"), ("reviewer1", "reviewer"), ("viewer1", "viewer")):
        s.add(Account(username=user, role=role, password_hash=encoded))
    sources = [Source(name=f"Pub {i}", publisher=f"Publisher {i}", url=f"https://p{i}.example/rss",
                      review_status="approved", permission_url=f"https://p{i}.example/terms", permission_note="Synthetic")
               for i in range(2)]
    s.add_all(sources)
    s.flush()
    articles = [Article(source_id=src.id, title=f"Trade report {i}", canonical_url=f"https://p{i}.example/report",
                        summary=f"Public report {i}", published_at=datetime(2024, 1, 14, tzinfo=timezone.utc))
                for i, src in enumerate(sources)]
    s.add_all(articles)
    case = ResearchCase(title="Trade dossier", question="What happened?", hypothesis="Trade shift", query="trade",
                        as_of=date(2024, 1, 14), days=7)
    s.add(case)
    s.flush()
    for article in articles:
        s.add(ResearchEvidence(case_id=case.id, article_id=article.id, assessment="context",
                               note="Captured context", captured_article=article_record(article)))
    s.commit()
    return case.id, [a.id for a in articles], [x.id for x in sources]


@pytest.fixture
def setup(tmp_path, monkeypatch):
    eng = make_engine(f"sqlite:///{tmp_path/'phase4.db'}")
    Base.metadata.create_all(eng)
    factory = sessionmaker(eng, expire_on_commit=False)
    with factory() as s:
        ids = seed(s)
    monkeypatch.setattr(auth, "SessionLocal", factory)
    monkeypatch.setattr(settings, "auth_mode", "accounts")
    monkeypatch.setattr(settings, "access_token", "legacy-token-that-must-not-work")
    def override():
        with factory() as s:
            yield s
    app.dependency_overrides[get_session] = override
    try:
        yield eng, ids
    finally:
        app.dependency_overrides.pop(get_session, None)
        eng.dispose()


def client(username, password=PASSWORD):
    encoded = base64.b64encode(f"{username}:{password}".encode()).decode()
    return TestClient(app, base_url="http://localhost", headers={**HEADERS, "Authorization": "Basic "+encoded})


def post(c, path, json_data, expected=201):
    r = c.post(API+path, json=json_data)
    assert r.status_code == expected, r.text
    return r.json()


def submission(ids):
    return {"what_we_know": {"text":"Report says trade changed", "article_ids":[ids[0]]},
            "what_we_assess": {"text":"Change is plausible", "article_ids":ids},
            "what_is_missing": {"text":"Independent confirmation is missing", "article_ids":[]},
            "confidence":"medium"}


def test_named_access_rate_limits_and_csrf(setup, monkeypatch):
    eng, _ = setup
    assert TestClient(app, base_url="http://localhost").get(API+"/me").status_code == 401
    with client("analyst1") as c:
        assert c.get(API+"/me").json()["role"] == "analyst"
        assert c.post(API+"/sources/1/grades", json={"grade":"A","reason":"test"}, headers={"Origin":"https://evil.example"}).status_code == 403
        assert c.post(API+"/sources/1/grades", json={"grade":"A","reason":"test"}, headers={"X-GC-Write":"0"}).status_code == 403
    monkeypatch.setattr(auth, "ATTEMPTS", 2)
    with client("analyst1","wrong-password") as c:
        assert c.get(API+"/me").status_code == 401
        assert c.get(API+"/me").status_code == 401
        assert c.get(API+"/me").status_code == 429
    with client("analyst1") as c:
        assert c.get(API+"/me").status_code == 429
    with Session(eng) as s:
        for row in s.scalars(select(AuthThrottle)):
            row.window -= 1
        s.commit()
    with client("analyst1") as c:
        assert c.get(API+"/me").status_code == 200
    with client("analyst","legacy-token-that-must-not-work") as c:
        assert c.get(API+"/me").status_code == 401


def test_grades_claims_and_case_notes_history(setup):
    eng, (cid, articles, sources) = setup
    with client("analyst1") as c:
        post(c, f"/sources/{sources[0]}/grades", {"grade":"B","reason":"History of reporting"})
        post(c, f"/sources/{sources[0]}/grades", {"grade":"C","reason":"New limitation"})
        g = c.get(API+f"/sources/{sources[0]}/grades").json()["history"]
        assert [x["grade"] for x in g] == ["C","B"] and g[0]["captured_source"]["id"] == sources[0]
        post(c, f"/articles/{articles[0]}/grades", {"grade":3,"reason":"Possibly true"})
        assert c.get(API+f"/articles/{articles[0]}/grades").json()["history"][0]["grade"] == 3
        claim = post(c, f"/cases/{cid}/claims", {"statement":"Trade changed"})["id"]
        post(c, f"/claims/{claim}/assessments", {"status":"unconfirmed","confidence":"low","reason":"Insufficient records"})
        data = {"status":"corroborated","confidence":"medium","reason":"Two reports; independence still requires review","supporting":articles}
        post(c, f"/claims/{claim}/assessments", {**data,"supporting":[articles[0],999]}, 422)
        post(c, f"/claims/{claim}/assessments", data)
        post(c, f"/claims/{claim}/assessments", {"status":"disputed","confidence":"medium","reason":"Contradictory reports",
             "supporting":[articles[0]],"opposing":[articles[1]]})
        hist = c.get(API+f"/claims/{claim}/assessments").json()
        assert [r["status"] for r in hist] == ["disputed","corroborated","unconfirmed"]
        assert {e["side"] for e in hist[0]["evidence"]} == {"supporting","opposing"}
        post(c, f"/cases/{cid}/notes", {"note":"Check original documents"})
        assert len(c.get(API+f"/cases/{cid}/notes").json()) == 1
        assert c.get(API+"/audit").status_code == 403
    with client("reviewer1") as c:
        post(c, f"/cases/{cid}/notes", {"note":"Forbidden"},403)
        assert c.get(API+f"/cases/{cid}/claims").status_code == 200
    with client("admin1") as c:
        events = c.get(API+"/audit?entity=ClaimAssessment").json()
        assert len(events) == 3 and all("analyst1" in r["actor"] for r in events)
        assert "scrypt-v1" not in json.dumps(c.get(API+"/accounts").json())
    with Session(eng) as s:
        assert s.scalar(select(func.count()).select_from(ClaimAssessment)) == 3


def test_release_requires_other_person_and_frozen_evidence(setup):
    eng, (cid, articles, _) = setup
    with client("admin1") as c:
        post(c,f"/cases/{cid}/submissions",submission([999,articles[1]]),422)
        report = post(c,f"/cases/{cid}/submissions",submission(articles))
        rid = report["id"]
        decision = {"status":"approved","sha256":report["sha256"],"reason":"Verified cited records","confirmed":True}
        assert c.get(API+f"/submissions/{rid}/release").status_code == 409
        post(c,f"/submissions/{rid}/decision",decision,403)
        assert c.post(f"/api/v1/research/cases/{cid}/review").status_code == 409
        snapshot = c.get(API+f"/submissions/{rid}").json()
        assert snapshot["integrity_matches"]
    with client("viewer1") as c:
        assert c.get("/api/v1/research/cases").status_code == 403
        assert c.get(API+f"/submissions/{rid}").status_code == 404
        assert c.get(API+"/submissions").json() == []
    with Session(eng) as s:
        row = s.get(Article,articles[0])
        old_hash = row.content_sha256
        row.title = "Edited after capture"
        s.commit()
        assert row.content_sha256 != old_hash and row.first_seen_at
    with client("reviewer1") as c:
        post(c,f"/submissions/{rid}/decision",{**decision,"sha256":"a"*64},409)
        post(c,f"/submissions/{rid}/decision",decision)
        post(c,f"/submissions/{rid}/decision",decision,409)
    with client("viewer1") as c:
        r=c.get(API+f"/submissions/{rid}/release")
        assert r.status_code==200 and r.json()["payload"]==snapshot["payload"]
        assert "attachment" in r.headers["content-disposition"]
        assert c.get(API+"/submissions").json()[0]["status"]=="approved"
    with Session(eng) as s:
        assert s.scalar(select(func.count()).select_from(ReportDecision))==1
        assert s.scalar(select(func.count()).select_from(AuditEvent).where(AuditEvent.entity=="Article"))==1


def test_provenance_and_cli(tmp_path, monkeypatch):
    eng=make_engine(f"sqlite:///{tmp_path/'cli.db'}")
    Base.metadata.create_all(eng)
    factory=sessionmaker(eng)
    monkeypatch.setattr(accounts,"SessionLocal",factory)
    monkeypatch.setattr(accounts,"getpass",lambda _:PASSWORD)
    assert accounts.main(["add","localadmin","--role","admin"])==0
    with factory() as s:
        user=s.scalar(select(Account))
        assert user.password_hash!=PASSWORD and auth.check_password(PASSWORD,user.password_hash)
        assert PASSWORD not in json.dumps([a.details for a in s.scalars(select(AuditEvent))])
    assert accounts.main(["role","localadmin","reviewer"])==0
    assert accounts.main(["disable","localadmin"])==0
    assert accounts.main(["enable","localadmin"])==0
    with factory() as s:
        _cid, ids, _=seed(s)
        a=s.get(Article,ids[0])
        assert a.content_sha256==content_hash(a.title,a.summary,a.canonical_url,a.original_url,a.published_at)
        before=a.first_seen_at
        a.title="Updated"
        s.commit()
        assert a.first_seen_at==before
        a.first_seen_at=datetime(2020,1,1,tzinfo=timezone.utc)
        with pytest.raises(ValueError):
            s.commit()
        s.rollback()
    eng.dispose()


def test_atomic_throttle_reservations(setup,monkeypatch):
    eng,_=setup
    monkeypatch.setattr(auth,"ATTEMPTS",3)
    def run():
        with Session(eng) as s:
            return auth.reserve(s,["test-peer","test-account"],1)
    with ThreadPoolExecutor(max_workers=6) as pool:
        assert sum(pool.map(lambda _:run(),range(8)))==3


def test_named_reverse_proxy_disabled_user_and_rejected_and_corrupted_report(setup, monkeypatch):
    from app.models import ReportSubmission
    eng, (cid, article_ids, _) = setup
    monkeypatch.setattr(settings, "public_origin", "https://intelligence.example")
    good = {"Origin":"https://intelligence.example","X-GC-Write":"1"}
    with client("analyst1") as c:
        assert c.post(API+f"/cases/{cid}/notes",json={"note":"Bad origin"}).status_code==403
        assert c.post(API+f"/cases/{cid}/notes",json={"note":"Trusted proxy"},
                      headers=good).status_code==201
        c.headers.update(good)
        r=post(c,f"/cases/{cid}/submissions",submission(article_ids))
        r2=post(c,f"/cases/{cid}/submissions",submission(article_ids))
        assert c.put("/api/v1/sources/1/review",json={}).status_code==403
    with client("reviewer1") as c:
        c.headers.update(good)
        data={"status":"rejected","sha256":r["sha256"],"reason":"Missing independent validation","confirmed":True}
        post(c,f"/submissions/{r['id']}/decision",data)
        assert c.get(API+f"/submissions/{r['id']}/release").status_code==409
    with Session(eng) as s:
        pending=s.get(ReportSubmission,r2["id"])
        pending.payload={**pending.payload,"confidence":"high"}
        s.commit()
    with client("reviewer1") as c:
        c.headers.update(good)
        post(c,f"/submissions/{r2['id']}/decision",{**data,"sha256":r2["sha256"],"status":"approved"},409)
    with Session(eng) as s:
        account=s.scalar(select(Account).where(Account.username=="reviewer1"))
        account.enabled=False
        s.commit()
    with client("reviewer1") as c:
        assert c.get(API+"/me").status_code==401


def test_catalog_install_requires_admin_and_same_origin(setup):
    path = "/api/v1/sources/catalog/install"
    with client("viewer1") as c:
        assert c.get("/api/v1/sources/catalog").status_code == 200
        assert c.post(path).status_code == 403
    with client("analyst1") as c:
        assert c.post(path).status_code == 403
    with client("admin1") as c:
        assert c.post(path, headers={"Origin": "https://evil.example"}).status_code == 403
        result = c.post(path)
        assert result.status_code == 200
        assert result.json()["added"] >= 25
    eng, _ = setup
    with Session(eng) as session:
        event = session.scalar(select(AuditEvent).where(AuditEvent.entity == "Source", AuditEvent.action == "create",
                                                       AuditEvent.actor.like("%:admin1")))
        assert event is not None
