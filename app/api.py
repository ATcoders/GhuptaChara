"""Read-only dashboard endpoints with bounded pagination."""
from datetime import date
from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.orm import Session
from app.db import SessionLocal
from app.intelligence import analyze, summarize_articles
from app.models import Article
from app.trends import compare_windows

router = APIRouter(prefix="/api/v1", tags=["intelligence"])

def get_session():
    with SessionLocal() as session:
        yield session

def query_articles(session: Session, limit: int, offset: int):
    return session.scalars(select(Article).order_by(Article.collected_at.desc(), Article.id.desc()).limit(limit).offset(offset)).all()

@router.get("/articles")
def articles(limit: int = Query(50, ge=1, le=200), offset: int = Query(0, ge=0), session: Session = Depends(get_session)):
    rows = query_articles(session, limit, offset)
    return [{"id": x.id, "title": x.title, "url": x.canonical_url, "source_id": x.source_id,
             "published_at": x.published_at, "collected_at": x.collected_at} for x in rows]

@router.get("/overview")
def overview(limit: int = Query(200, ge=1, le=1000), session: Session = Depends(get_session)):
    rows = query_articles(session, limit, 0)
    items = [analyze(x.title, x.summary or "", x.canonical_url) for x in rows]
    return summarize_articles(items)

@router.get("/trends")
def trends(as_of: date, days: int = Query(7, ge=1, le=90), limit: int = Query(1000, ge=1, le=5000), session: Session = Depends(get_session)):
    rows = query_articles(session, limit, 0)
    records = [{"timestamp": x.published_at or x.collected_at,
                "topics": analyze(x.title, x.summary or "", x.canonical_url).topics} for x in rows]
    # SQLite may return naive UTC datetimes; interpret stored naive values as UTC.
    from datetime import timezone
    for record in records:
        if record["timestamp"].tzinfo is None:
            record["timestamp"] = record["timestamp"].replace(tzinfo=timezone.utc)
    result = compare_windows(records, as_of, days)
    result["sample_limit"] = limit
    result["sampled_articles"] = len(rows)
    return result
