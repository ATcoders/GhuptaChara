"""Read-only dashboard endpoints with bounded pagination."""
import csv
import io
from datetime import date, timezone
from fastapi import APIRouter, Depends, Query
from fastapi.responses import Response
from sqlalchemy import select, or_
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
    for record in records:
        if record["timestamp"].tzinfo is None:
            record["timestamp"] = record["timestamp"].replace(tzinfo=timezone.utc)
    result = compare_windows(records, as_of, days)
    result["sample_limit"] = limit
    result["sampled_articles"] = len(rows)
    return result

@router.get("/export.csv")
def export_csv(limit: int = Query(1000, ge=1, le=5000), session: Session = Depends(get_session)):
    rows = query_articles(session, limit, 0)
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(["id", "title", "url", "source_id"])
    def safe(value):
        return "'" + value if (value.startswith(("\t", "\r", "\n")) or value.lstrip().startswith(("=", "+", "-", "@"))) else value
    for row in rows:
        writer.writerow([row.id, safe(row.title), safe(row.canonical_url), row.source_id])
    return Response(buffer.getvalue(), media_type="text/csv", headers={"Content-Disposition": 'attachment; filename="articles.csv"'})

@router.get("/search")
def search(q: str = Query(min_length=1, max_length=200), limit: int = Query(50, ge=1, le=200), session: Session = Depends(get_session)):
    rows = session.scalars(select(Article).where(or_(Article.title.contains(q, autoescape=True), Article.summary.contains(q, autoescape=True))).order_by(Article.id.desc()).limit(limit)).all()
    return [{"id": x.id, "title": x.title, "url": x.canonical_url} for x in rows]
