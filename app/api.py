"""Read-only analyst workspace and evidence export."""
import csv
import io
from datetime import date, datetime, timedelta, timezone
from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response
from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from app.brief import article_record, build_brief, search_predicate, source_health
from app.db import SessionLocal
from app.intelligence import analyze, summarize_articles
from app.models import Article

router = APIRouter(prefix="/api/v1", tags=["intelligence"])


def get_session():
    with SessionLocal() as session:
        yield session


def query_articles(session: Session, limit: int, offset: int, q: str = ""):
    query = select(Article).options(joinedload(Article.source))
    if q:
        query = query.where(search_predicate(q))
    return session.scalars(query.order_by(Article.collected_at.desc(), Article.id.desc())
                           .limit(limit).offset(offset)).all()


@router.get("/articles")
def articles(limit: int = Query(50, ge=1, le=200), offset: int = Query(0, ge=0),
             q: str = Query("", max_length=200), session: Session = Depends(get_session)):
    return [article_record(x) for x in query_articles(session, limit, offset, q)]


@router.get("/overview")
def overview(limit: int = Query(200, ge=1, le=1000), session: Session = Depends(get_session)):
    rows = query_articles(session, limit, 0)
    items = [analyze(x.title, x.summary or "", x.canonical_url) for x in rows]
    result = summarize_articles(items)
    result["sample_limit"] = limit
    return result


def report(session, as_of, days, q, limit):
    try:
        return build_brief(session, as_of or datetime.now(timezone.utc).date() - timedelta(days=1), days, q, limit)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.get("/brief")
def brief(as_of: date | None = None, days: int = Query(7, ge=1, le=90),
          q: str = Query("", max_length=200), limit: int = Query(5000, ge=1, le=5000),
          session: Session = Depends(get_session)):
    return report(session, as_of, days, q, limit)


@router.get("/trends")
def trends(as_of: date, days: int = Query(7, ge=1, le=90), limit: int = Query(5000, ge=1, le=5000),
           session: Session = Depends(get_session)):
    result = report(session, as_of, days, "", limit)
    result["sampled_articles"] = 0 if result["truncated"] else result["dated_articles_in_windows"]
    result["interpretation"] = result["method"]
    return result


@router.get("/sources")
def sources(session: Session = Depends(get_session)):
    return source_health(session)


@router.get("/export.csv")
def export_csv(limit: int = Query(1000, ge=1, le=5000), q: str = Query("", max_length=200),
               session: Session = Depends(get_session)):
    rows = query_articles(session, limit, 0, q)
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    keys = ["id", "title", "url", "source_id", "source_name", "published_at", "collected_at",
            "excerpt", "topics", "tone", "matched_terms"]
    writer.writerow(keys)

    def safe(value):
        if isinstance(value, list):
            value = "; ".join(value)
        if isinstance(value, str) and (value.startswith(("\t", "\r", "\n")) or value.lstrip().startswith(("=", "+", "-", "@"))):
            return "'" + value
        return value

    for row in rows:
        item = article_record(row)
        if not any(item["tone_hits"].values()):
            item["tone"] = "no_signal"
        writer.writerow([safe(item[key]) for key in keys])
    return Response(buffer.getvalue(), media_type="text/csv",
                    headers={"Content-Disposition": 'attachment; filename="articles.csv"'})


@router.get("/export.json")
def export_json(as_of: date | None = None, days: int = Query(7, ge=1, le=90),
                q: str = Query("", max_length=200), limit: int = Query(5000, ge=1, le=5000),
                session: Session = Depends(get_session)):
    from fastapi.responses import JSONResponse
    return JSONResponse(report(session, as_of, days, q, limit),
                        headers={"Content-Disposition": 'attachment; filename="intelligence-brief.json"'})


@router.get("/search")
def search(q: str = Query(min_length=1, max_length=200), limit: int = Query(50, ge=1, le=200),
           session: Session = Depends(get_session)):
    return [article_record(x) for x in query_articles(session, limit, 0, q)]
