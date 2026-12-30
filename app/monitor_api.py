"""Read-only monitoring API; evidence is pageable, alert snapshots are immutable."""
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session, joinedload

from app.api import get_session
from app.brief import article_record
from app.models import Alert, AlertEvidence, AnalysisState, Article, Story, StoryArticle, Watchlist
from app.scheduling import aware
from app.stories import story_list
from app.watchlists import Rules, scan_matches

router = APIRouter(prefix="/api/v1", tags=["monitor"])


def stamp(value):
    return aware(value).isoformat() if value else None


def lookup(session, model, id):
    row = session.get(model, id)
    if row is None:
        raise HTTPException(404, "Record not found")
    return row


def count(session, model, *filters):
    return session.scalar(select(func.count()).select_from(model).where(*filters))


def watch_record(row):
    return {"id": row.id, "name": row.name, "enabled": row.enabled, "revision": row.revision,
            "rules": row.rules, "last_evaluated_at": stamp(row.last_evaluated_at), "assessment": row.assessment,
            "matches_url": f"/api/v1/watchlists/{row.id}/matches"}


def alert_record(row):
    return {"id": row.id, "watchlist_id": row.watchlist_id, "kind": row.kind,
            "created_at": stamp(row.created_at), "acknowledged_at": stamp(row.acknowledged_at),
            "reason": row.reason, "rule_snapshot": row.rule_snapshot, "metrics": row.metrics,
            "evidence_url": f"/api/v1/alerts/{row.id}/evidence"}


@router.get("/articles/{id}")
def stored_article(id: int, session: Session = Depends(get_session)):
    return article_record(lookup(session, Article, id))


@router.get("/monitor/status")
def monitor_status(session: Session = Depends(get_session)):
    state = session.get(AnalysisState, "phase3")
    return {"last_analysis_transaction": stamp(state.updated_at) if state else None,
            "total_articles": count(session, Article), "clustered_articles": count(session, StoryArticle),
            "stories": count(session, Story), "watchlists": count(session, Watchlist),
            "unacknowledged_alerts": count(session, Alert, Alert.acknowledged_at.is_(None)),
            "records": {"articles": "/api/v1/articles", "stories": "/api/v1/stories?min_reports=1",
                        "watchlists": "/api/v1/watchlists", "alerts": "/api/v1/alerts?unread=true"}}


@router.get("/stories")
def stories(offset: int = Query(0, ge=0), limit: int = Query(30, ge=1, le=100),
            min_reports: int = Query(2, ge=1, le=1000), q: str = Query("", max_length=200),
            session: Session = Depends(get_session)):
    return story_list(session, offset=offset, limit=limit, min_reports=min_reports, q=q)


@router.get("/stories/{id}/articles")
def story_articles(id: int, offset: int = Query(0, ge=0), limit: int = Query(30, ge=1, le=100),
                   session: Session = Depends(get_session)):
    story = lookup(session, Story, id)
    rows = session.execute(select(StoryArticle, Article).join(Article, Article.id == StoryArticle.article_id)
                           .options(joinedload(Article.source)).where(StoryArticle.story_id == id)
                           .order_by(Article.collected_at, Article.id).limit(limit).offset(offset))
    items = [{"article": article_record(article), "similarity_bp": link.similarity_bp,
              "similar_article_id": link.similar_article_id, "copy_reason": link.copy_reason,
              "candidate_limited": link.candidate_limited} for link, article in rows]
    return {"story_id": id, "title": story.anchor_title, "total": count(session, StoryArticle, StoryArticle.story_id == id),
            "offset": offset, "limit": limit, "articles": items}


@router.get("/watchlists")
def watchlists(offset: int = Query(0, ge=0), limit: int = Query(30, ge=1, le=100),
               session: Session = Depends(get_session)):
    rows = session.scalars(select(Watchlist).order_by(Watchlist.id).limit(limit).offset(offset))
    return {"total": count(session, Watchlist), "offset": offset, "limit": limit,
            "watchlists": [watch_record(w) for w in rows]}


@router.get("/watchlists/{id}/matches")
def watch_matches(id: int, period: Literal["current", "baseline"] = "current", offset: int = Query(0, ge=0),
                  limit: int = Query(30, ge=1, le=100), session: Session = Depends(get_session)):
    row = lookup(session, Watchlist, id)
    if not row.last_evaluated_at:
        return {"total": 0, "offset": offset, "limit": limit, "evidence": [], "assessment": None,
                "notice": "Not evaluated yet"}
    metrics, evidence = scan_matches(session, Rules.model_validate(row.rules), aware(row.last_evaluated_at))
    selected = [e for e in evidence if e["period"] == period]
    return {"total": len(selected), "offset": offset, "limit": limit, "assessment": metrics,
            "evidence": selected[offset:offset+limit],
            "notice": "Live replay using current records and last evaluation time; may differ from historical assessment. Alerts preserve frozen evidence."}


@router.get("/alerts")
def alerts(offset: int = Query(0, ge=0), limit: int = Query(30, ge=1, le=100), unread: bool = False,
           kind: Literal["coverage_burst", "official_notice"] | None = None, watchlist_id: int | None = None,
           session: Session = Depends(get_session)):
    filters = []
    if unread:
        filters.append(Alert.acknowledged_at.is_(None))
    if kind:
        filters.append(Alert.kind == kind)
    if watchlist_id is not None:
        filters.append(Alert.watchlist_id == watchlist_id)
    rows = session.scalars(select(Alert).where(*filters).order_by(Alert.created_at.desc(), Alert.id.desc())
                           .limit(limit).offset(offset))
    return {"total": count(session, Alert, *filters), "offset": offset, "limit": limit,
            "alerts": [alert_record(a) for a in rows]}


@router.get("/alerts/{id}/evidence")
def alert_evidence(id: int, period: Literal["current", "baseline"] = "current", offset: int = Query(0, ge=0),
                   limit: int = Query(30, ge=1, le=100), session: Session = Depends(get_session)):
    alert = lookup(session, Alert, id)
    filters = [AlertEvidence.alert_id == id, AlertEvidence.period == period]
    rows = session.scalars(select(AlertEvidence).where(*filters).order_by(AlertEvidence.bucket, AlertEvidence.article_id)
                           .limit(limit).offset(offset))
    keys = ("article_id", "period", "bucket", "included", "duplicate_of_id", "exclusion", "publisher_group", "captured_article")
    return {"alert": alert_record(alert), "total": count(session, AlertEvidence, *filters), "offset": offset,
            "limit": limit, "evidence": [{k: getattr(e, k) for k in keys} for e in rows]}
