"""Long-baseline evidence and duplicate/coverage regression fixtures (synthetic)."""
from datetime import date, datetime, timedelta, timezone

from fastapi.testclient import TestClient
import pytest
from sqlalchemy.orm import Session, sessionmaker

from app.api import get_session
from app.config import settings
from app.coverage import publisher_key
from app.db import Base, make_engine
from app.main import app
from app.models import Article, Source

AS_OF = date(2024, 1, 15)


def seed_signals(s, *, current=8, baseline=(1, 1, 1, 8), groups=3,
                 namespace="p", label_prefix="Publisher", as_of=AS_OF):
    """Ten unique items per complete publisher/day. One historical outlier."""
    for group in range(groups):
        host = f"{namespace}{group}.example"
        src = Source(name=f"Fixture {namespace} {group}", publisher=f"{label_prefix} {group}",
                     url=f"https://{host}/rss", review_status="approved",
                     permission_url=f"https://{host}/terms", permission_note="Synthetic fixture")
        s.add(src)
        s.flush()
        for offset, positives in enumerate((*baseline, current)):
            stamp = datetime.combine(as_of-timedelta(days=4-offset), datetime.min.time(), timezone.utc)
            for i in range(10):
                subject = "Ransomware alert" if i < positives else "Library reading programme"
                s.add(Article(source_id=src.id, title=f"{subject} bulletin {group} {offset} {i}",
                              canonical_url=f"https://{host}/{offset}/{i}",
                              published_at=stamp+timedelta(hours=i), collected_at=stamp+timedelta(days=1)))
        s.flush()
    s.commit()


@pytest.fixture
def signal_db(tmp_path, monkeypatch):
    engine = make_engine(f"sqlite:///{tmp_path/'signals.db'}")
    Base.metadata.create_all(engine)
    factory = sessionmaker(engine)
    monkeypatch.setattr(settings, "auth_mode", "legacy")
    monkeypatch.setattr(settings, "access_token", "")
    def override():
        with factory() as s:
            yield s
    app.dependency_overrides[get_session] = override
    try:
        yield engine
    finally:
        app.dependency_overrides.pop(get_session, None)
        engine.dispose()


def test_publisher_label_canonicalisation():
    assert publisher_key({"publisher": " Alpha  News ", "source_id": 1}) == publisher_key(
        {"publisher": "alpha news", "source_id": 2})


def test_robust_baseline_and_evidence(signal_db):
    from app.signals import build_signals
    with Session(signal_db) as s:
        seed_signals(s)
        result = build_signals(s, AS_OF, 1, 4)
    assert result["status"] == "descriptive"
    assert result["eligible_publishers"] == 3
    security = next(t for t in result["topics"] if t["topic"] == "security")
    assert security["flag"] == "increase"
    assert security["baseline_median_pct"] == 10
    assert security["current_share_pct"] == 80
    assert security["change_pp"] == 70
    assert security["agreeing_publishers"] == 3
    assert security["current_units"] == 24
    with TestClient(app, base_url="http://localhost") as c:
        assert c.get("/signals").status_code == 200
        response = c.get(security["periods"][-1]["evidence_url"])
        assert response.status_code == 200, response.text
        evidence = response.json()
        assert evidence["matching_units"] == 24
        assert evidence["total_records"] == 24
        assert len({x["representative_id"] for x in evidence["records"]}) == 24
        assert all("security" in x["unit_topics"] for x in evidence["records"])


def test_duplicate_and_unreviewed_records_cannot_amplify(signal_db):
    from app.signals import build_signals
    from sqlalchemy import select
    with Session(signal_db) as s:
        seed_signals(s)
        src = s.scalar(select(Source).where(Source.publisher == "Publisher 0"))
        copy_feed = Source(name="Other feed of same publisher", publisher=" publisher  0 ",
                           url="https://mirror.example/rss", review_status="approved",
                           permission_url="https://mirror.example/terms", permission_note="Fixture")
        unreviewed = Source(name="Unreviewed", publisher="Unreviewed", url="https://unknown.example/rss")
        s.add_all([copy_feed, unreviewed])
        s.flush()
        original = s.scalar(select(Article).where(Article.source_id==src.id,
                         Article.canonical_url=="https://p0.example/4/0"))
        for i in range(30):
            s.add(Article(source_id=copy_feed.id, title=original.title, canonical_url=f"https://mirror.example/{i}",
                          published_at=original.published_at))
            s.add(Article(source_id=unreviewed.id, title=f"Ransomware report {i}", canonical_url=f"https://unknown.example/{i}",
                          published_at=original.published_at))
        s.commit()
        result = build_signals(s, AS_OF, 1, 4)
    assert result["eligible_publishers"] == 3
    assert result["excluded_unreviewed_records"] == 30
    assert result["duplicate_records"] == 30
    security = next(t for t in result["topics"] if t["topic"]=="security")
    assert security["current_share_pct"] == 80
    with TestClient(app, base_url="http://localhost") as c:
        evidence = c.get(security["periods"][-1]["evidence_url"]+"&limit=100").json()
        assert evidence["matching_units"] == 24 and evidence["total_records"] == 54
        assert sum(x["duplicate"] for x in evidence["records"]) == 30


def test_data_gaps_and_decrease(signal_db):
    from app.signals import build_signals
    with Session(signal_db) as s:
        seed_signals(s, groups=2)
        assert build_signals(s, AS_OF, 1, 4)["status"] == "insufficient_data"
        assert build_signals(s, AS_OF, 1, 4)["topics"] == []


def test_decrease_and_no_shift(signal_db):
    from app.signals import build_signals
    with Session(signal_db) as s:
        seed_signals(s, current=1, baseline=(8, 8, 8, 8))
        topics = {t["topic"]: t for t in build_signals(s, AS_OF, 1, 4)["topics"]}
        assert topics["security"]["flag"] == "decrease"
        assert topics["climate"]["flag"] == "none"


def test_inputs_and_scope_cap(signal_db, monkeypatch):
    from app import signals
    with Session(signal_db) as s:
        seed_signals(s)
        monkeypatch.setattr(signals, "MAX_RECORDS", 20)
        assert signals.build_signals(s, AS_OF, 1, 4)["status"] == "scope_too_large"
        with pytest.raises(ValueError):
            signals.build_signals(s, datetime.now(timezone.utc).date(), 1, 4)
    with TestClient(app, base_url="http://localhost") as c:
        assert c.get("/api/v1/signals?as_of=2024-01-15&days=0").status_code == 422
        assert c.get("/api/v1/signals/evidence?as_of=2024-01-15&days=1&topic=invalid").status_code == 422


def test_single_publisher_change_is_not_cross_publisher_signal(signal_db):
    from sqlalchemy import select
    from app.signals import build_signals
    with Session(signal_db) as s:
        seed_signals(s, current=1, baseline=(1, 1, 1, 1))
        for article in s.scalars(select(Article).where(Article.canonical_url.like("https://p0.example/4/%"))):
            article.title = "Ransomware news " + article.canonical_url.rsplit("/",1)[-1]
        s.commit()
        security = next(t for t in build_signals(s, AS_OF, 1, 4)["topics"] if t["topic"]=="security")
        assert security["change_pp"] == 30
        assert security["agreeing_publishers"] == 1
        assert security["flag"] == "none"


def test_duplicate_bridge_union_and_stale_analysis(signal_db):
    from app.signals import Bucket, Item, build_signals
    from sqlalchemy import update
    excerpt_a = "This is a synthetic paragraph with enough distinct words to form an excerpt key."
    excerpt_b = "The second unrelated synthetic paragraph also has enough words to form a key for testing."
    items = {i: Item("publisher",0,{t},AS_OF) for i,t in enumerate(("security","economy","technology"),1)}
    bucket = Bucket()
    bucket.add(1,items[1],"First headline",excerpt_a)
    bucket.add(2,items[2],"Second headline",excerpt_b)
    bucket.add(3,items[3],"First headline",excerpt_b)  # bridges both groups
    bucket.finish(items)
    assert bucket.units == {1: {"security","economy","technology"}}
    assert all(x.representative==1 for x in items.values())
    with Session(signal_db) as s:
        seed_signals(s)
        s.execute(update(Article).where(Article.id==1).values(analysis_version="old"))
        s.commit()
        with pytest.raises(ValueError, match="stale"):
            build_signals(s, AS_OF, 1, 4)


def test_missing_days_and_unreviewed_approved_label(signal_db):
    from app.signals import build_signals
    from sqlalchemy import select
    with Session(signal_db) as s:
        seed_signals(s)
        src = s.scalar(select(Source).where(Source.publisher=="Publisher 0"))
        src.permission_note = None  # status alone is not a permission review
        s.commit()
        result = build_signals(s, AS_OF, 1, 4)
        assert result["eligible_publishers"]==2 and result["excluded_unreviewed_records"]==50
        assert result["status"]=="insufficient_data"
        result = build_signals(s, AS_OF, 7, 4)
        assert result["status"]=="insufficient_data"
        assert all(not g["eligible"] for g in result["publisher_diagnostics"])


def test_separate_scenario_in_shared_database(signal_db):
    from app.signals import build_signals
    second = date(2024, 6, 15)
    with Session(signal_db) as s:
        seed_signals(s)
        seed_signals(s, namespace="signal-pg-", label_prefix="Signal PG Publisher", as_of=second)
        r = build_signals(s, second, 1, 4)
        assert r["eligible_publishers"] == 3 and r["dated_records"] == 150
        assert next(t for t in r["topics"] if t["topic"] == "security")["current_units"] == 24
