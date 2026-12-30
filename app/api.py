"""Read-only analyst workspace and evidence export."""
import csv
import io
from datetime import date, datetime, timedelta, timezone
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response
from sqlalchemy import func, select
from sqlalchemy.orm import Session, joinedload

from app.brief import article_record, build_brief, search_predicate, source_health, utc_stamp
from app.db import SessionLocal
from app.intelligence import analyze, ANALYSIS_VERSION
from app.coverage import mentions, entity_kind
from collections import Counter
from app.aggregate import detail_filters, records, scope_filters
from app.models import Article, DiscoveryRecord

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


@router.get("/discoveries")
def discoveries(limit: int = Query(50, ge=1, le=200), offset: int = Query(0, ge=0),
                source_id: int | None = Query(None, ge=1), q: str = Query("", max_length=200),
                session: Session = Depends(get_session)):
    filters = []
    if source_id is not None:
        filters.append(DiscoveryRecord.source_id == source_id)
    if q:
        filters.append(DiscoveryRecord.title.icontains(q, autoescape=True))
    total = session.scalar(select(func.count(DiscoveryRecord.id)).where(*filters))
    rows = session.scalars(select(DiscoveryRecord).options(joinedload(DiscoveryRecord.source)).where(*filters)
                           .order_by(DiscoveryRecord.collected_at.desc(), DiscoveryRecord.id.desc())
                           .limit(limit).offset(offset)).all()
    result = []
    for row in rows:
        analysis = analyze(row.title, "", row.canonical_url)
        result.append({"id": row.id, "title": row.title, "url": row.canonical_url, "original_url": row.original_url,
                       "source_id": row.source_id, "source_name": row.source.name, "connector_kind": row.source.connector_kind,
                       "source_review_status": row.source.review_status, "published_at": None,
                       "discovered_at": utc_stamp(row.discovered_at).isoformat() if row.discovered_at else None,
                       "collected_at": utc_stamp(row.collected_at).isoformat(), "content_sha256": row.content_sha256,
                       "analysis_version": ANALYSIS_VERSION, "topics": list(analysis.topics), "tone": analysis.sentiment,
                       "matched_terms": list(analysis.evidence_terms),
                       "entities": [{"name": n, "kind": entity_kind(n)} for n in mentions(row.title, "")]})
    return {"total": total, "limit": limit, "offset": offset, "records": result,
            "method": "Undated discovery leads, not publication dates or corroboration; excluded from dated briefs and alerts."}


@router.get("/overview")
def overview(limit: int = Query(200, ge=1, le=1000), session: Session = Depends(get_session)):
    rows = query_articles(session, limit, 0)
    items = [article_record(x) for x in rows]
    return {"article_count": len(items), "distinct_source_domains": len({x["source_domain"] for x in items}),
            "topic_counts": dict(sorted(Counter(t for x in items for t in x["topics"]).items())),
            "article_tone_counts": dict(sorted(Counter(x["tone"] for x in items).items())),
            "method": "versioned contextual keyword analysis; tone is matched language, not public opinion or stance",
            "evidence": items, "sample_limit": limit}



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


@router.get("/brief/evidence")
def brief_evidence(as_of: date, days: int = Query(7, ge=1, le=90),
                   q: str = Query("", max_length=200),
                   side: Literal["both", "current", "previous", "undated"] = "both",
                   source_ids: list[int] | None = Query(None),
                   topic: str | None = Query(None, max_length=64), topic2: str | None = Query(None, max_length=64),
                   mention: str | None = Query(None, max_length=64), mention2: str | None = Query(None, max_length=64),
                   tone: Literal["positive", "negative", "mixed", "no_signal"] | None = None,
                   day: date | None = None, missing_excerpt: bool = False, unknown_publisher: bool = False,
                   unreviewed: bool = False, unclassified: bool = False, has_mention: bool = False,
                   limit: int = Query(50, ge=1, le=200), offset: int = Query(0, ge=0),
                   session: Session = Depends(get_session)):
    try:
        if day and not date(1970, 1, 1) <= day <= date(2100, 1, 1):
            raise ValueError("Day outside supported range")
        filters = detail_filters(scope_filters(as_of, days, q, side), source_ids=source_ids, topic=topic,
                                 topic2=topic2, mention=mention, mention2=mention2, tone=tone, day=day,
                                 missing_excerpt=missing_excerpt, unknown_publisher=unknown_publisher,
                                 unreviewed=unreviewed, unclassified=unclassified, has_mention=has_mention)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    total = session.scalar(select(func.count(Article.id)).where(*filters))
    return {"total": total, "offset": offset, "limit": limit, "articles": records(session, filters, limit, offset)}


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
            "excerpt", "topics", "tone", "matched_terms", "original_url", "analysis_version", "first_seen_at", "content_sha256"]
    writer.writerow(keys)

    def safe(value):
        if isinstance(value, list):
            value = "; ".join(value)
        if isinstance(value, str) and (value.startswith(("\t", "\r", "\n")) or value.lstrip().startswith(("=", "+", "-", "@"))):
            return "'" + value
        return value

    for row in rows:
        item = article_record(row)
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
