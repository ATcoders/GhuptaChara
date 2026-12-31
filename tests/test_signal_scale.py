"""Opt-in 100,000-row signal screening and exact denominator benchmark."""
import os
from datetime import date, datetime, timedelta, timezone
from time import perf_counter

import pytest
from sqlalchemy.orm import Session

from app.db import Base, make_engine
from app.intelligence import ANALYSIS_VERSION
from app.models import Article, ArticleTopic, Source
from app.signals import build_signals, signal_evidence

@pytest.mark.skipif(os.environ.get("GC_SCALE_TEST")!="1", reason="opt-in 100k coverage screening benchmark")
def test_signal_screening_100k(tmp_path):
    engine = make_engine(f"sqlite:///{tmp_path/'scale.db'}")
    Base.metadata.create_all(engine)
    as_of = date(2024,1,15)
    with engine.begin() as db:
        db.execute(Source.__table__.insert(), [{"id":g+1,"name":f"Fixture {g}","publisher":f"Publisher {g}",
                    "url":f"https://fixture{g}.example/rss","review_status":"approved",
                    "permission_url":f"https://fixture{g}.example/terms","permission_note":"Synthetic"} for g in range(10)])
        for k in range(0,100000,5000):
            articles, labels = [], []
            for i in range(k,k+5000):
                g, period, item = i//10000, i//2000%5, i%2000
                stamp = datetime.combine(as_of-timedelta(days=4-period),datetime.min.time(),timezone.utc)
                articles.append({"id":i+1,"source_id":g+1,"title":f"Fixture news bulletin {i}",
                                 "canonical_url":f"https://fixture{g}.example/{i}","published_at":stamp,
                                 "collected_at":stamp,"analysis_version":ANALYSIS_VERSION,"tone":"no_signal"})
                if item < (1600 if period==4 else 200):
                    labels.append({"article_id":i+1,"value":"security"})
            db.execute(Article.__table__.insert(),articles)
            db.execute(ArticleTopic.__table__.insert(),labels)
    try:
        with Session(engine) as s:
            start=perf_counter()
            result=build_signals(s,as_of,1,4)
            elapsed=perf_counter()-start
        security=next(x for x in result["topics"] if x["topic"]=="security")
        assert result["dated_records"]==100000 and result["eligible_publishers"]==10
        assert security["flag"]=="increase" and security["current_units"]==16000
        assert security["baseline_median_pct"]==10 and security["current_share_pct"]==80
        with Session(engine) as s:
            start=perf_counter()
            evidence=signal_evidence(s,as_of,1,4,period=4,topic="security",offset=15999)
            evidence_elapsed=perf_counter()-start
        assert evidence["total_records"]==16000 and evidence["matching_units"]==16000
        assert len(evidence["records"])==1
        print(f"100,000 record screening: {elapsed:.3f}s; exact paginated evidence: {evidence_elapsed:.3f}s")
    finally:
        engine.dispose()
