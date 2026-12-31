"""Manual, single-source collection from operator-registered and reviewed feeds."""
from datetime import datetime, timedelta, timezone
from threading import Lock
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, StringConstraints
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.api import get_session
from app.audit import record
from app.brief import utc_stamp, source_health
from app.collector import canonical_article_url, collect_source
from app.models import CollectionRun, Source
from app.source_catalog import catalog_status, seed_catalog
from app.scheduling import CollectionUnavailable, HostDeferred, LeaseLost

router = APIRouter(prefix="/api/v1/sources", tags=["source management"])
collection_lock = Lock()


@router.get("/catalog")
def get_catalog(session: Session = Depends(get_session)):
    return catalog_status(session)


@router.post("/catalog/install")
def install_catalog(session: Session = Depends(get_session)):
    return seed_catalog(session)


class SourceReview(BaseModel):
    model_config = ConfigDict(extra="forbid")
    publisher: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
    source_kind: Literal["news", "official", "research", "other"]
    permission_url: Annotated[str, StringConstraints(strip_whitespace=True, max_length=2048)] = ""
    permission_note: Annotated[str, StringConstraints(strip_whitespace=True, max_length=4000)] = ""
    review_status: Literal["approved", "unreviewed", "paused"]
    confirmed: bool = False


def source_by_id(session, source_id):
    row = session.get(Source, source_id)
    if row is None:
        raise HTTPException(404, "Source not registered")
    return row


@router.put("/{source_id}/review")
def review_source(source_id: int, data: SourceReview, session: Session = Depends(get_session)):
    row = source_by_id(session, source_id)
    if data.permission_url and not canonical_article_url(data.permission_url):
        raise HTTPException(422, "Use a public publisher permission-page URL")
    if data.review_status == "approved":
        if not (data.confirmed and data.permission_url and data.permission_note):
            raise HTTPException(422, "Approval requires a permission page, review notes and explicit confirmation")
        if not row.url.startswith("https://"):
            raise HTTPException(422, "Register a final HTTPS feed URL before approving web collection")
    values = {key: value or None for key, value in data.model_dump(exclude={"confirmed"}).items()}
    if row.connector_kind == "gdelt":
        values.update(publisher=None, source_kind="other")
    elif row.connector_kind == "page":
        values["source_kind"] = "official"
    values["reviewed_at"] = datetime.now(timezone.utc)
    if data.review_status != "approved":
        values.update(schedule_enabled=False, next_run_at=None)
    result = session.execute(update(Source).where(Source.id == source_id, Source.lease_token.is_(None)).values(**values))
    if result.rowcount != 1:
        session.rollback()
        raise HTTPException(409, "Collection running; retry review when finished")
    record(session, "Source", source_id, "update", {"review_status": data.review_status, "publisher": values["publisher"],
           "source_kind": values["source_kind"], "permission_url": data.permission_url, "permission_note": data.permission_note})
    session.commit()
    return next(x for x in source_health(session)["sources"] if x["id"] == source_id)


@router.post("/{source_id}/collect")
def manual_collect(source_id: int, session: Session = Depends(get_session)):
    if not collection_lock.acquire(blocking=False):
        raise HTTPException(409, "Another collection is running")
    try:
        row = source_by_id(session, source_id)
        if not row.enabled or row.review_status != "approved" or not row.url.startswith("https://"):
            raise HTTPException(409, "Only approved HTTPS feeds can be collected through the dashboard")
        latest = session.scalar(select(CollectionRun).where(CollectionRun.source_id == source_id)
                                .order_by(CollectionRun.id.desc()).limit(1))
        if latest and utc_stamp(latest.started_at) > datetime.now(timezone.utc) - timedelta(seconds=60):
            raise HTTPException(429, "Wait at least one minute between attempts for this feed")
        try:
            run = collect_source(session, row, approved_only=True, cooldown=60)
        except (CollectionUnavailable, HostDeferred):
            raise HTTPException(429, "Source or host cooling down, not due or leased") from None
        except LeaseLost:
            raise HTTPException(409, "Collection lease expired; stale result discarded") from None
        except Exception:
            latest = session.scalar(select(CollectionRun).where(CollectionRun.source_id == source_id)
                                    .order_by(CollectionRun.id.desc()).limit(1))
            return collection_error(latest)
        return {"status": run.status, "new_articles": run.inserted_count if row.connector_kind == "rss" else 0,
                "new_records": run.inserted_count, "found_articles": run.found_count, "skipped_articles": run.skipped_count,
                "found_records": run.found_count, "skipped_records": run.skipped_count, "http_status": run.http_status}
    finally:
        collection_lock.release()


def collection_error(latest):
    from fastapi.responses import JSONResponse
    return JSONResponse({"status": "failed", "error_kind": latest.error_kind if latest else "CollectionError"},
                        status_code=502)
