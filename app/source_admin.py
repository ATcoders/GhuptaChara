"""Manual, single-source collection from operator-registered and reviewed feeds."""
from datetime import datetime, timedelta, timezone
from threading import Lock
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, StringConstraints
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api import get_session
from app.brief import utc_stamp, source_health
from app.collector import canonical_article_url, collect_source
from app.models import CollectionRun, Source

router = APIRouter(prefix="/api/v1/sources", tags=["source management"])
collection_lock = Lock()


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
    for key, value in data.model_dump(exclude={"confirmed"}).items():
        setattr(row, key, value or None)
    row.reviewed_at = datetime.now(timezone.utc)
    session.commit()
    return next(x for x in source_health(session)["sources"] if x["id"] == source_id)


@router.post("/{source_id}/collect")
def manual_collect(source_id: int, session: Session = Depends(get_session)):
    if not collection_lock.acquire(blocking=False):
        raise HTTPException(409, "Another collection is running")
    try:
        row = source_by_id(session, source_id)
        if row.review_status != "approved" or not row.url.startswith("https://"):
            raise HTTPException(409, "Only approved HTTPS feeds can be collected through the dashboard")
        latest = session.scalar(select(CollectionRun).where(CollectionRun.source_id == source_id)
                                .order_by(CollectionRun.id.desc()).limit(1))
        if latest and utc_stamp(latest.started_at) > datetime.now(timezone.utc) - timedelta(seconds=60):
            raise HTTPException(429, "Wait at least one minute between attempts for this feed")
        try:
            run = collect_source(session, row)
        except Exception:
            latest = session.scalar(select(CollectionRun).where(CollectionRun.source_id == source_id)
                                    .order_by(CollectionRun.id.desc()).limit(1))
            return collection_error(latest)
        return {"status": run.status, "new_articles": run.inserted_count, "found_articles": run.found_count, "skipped_articles": run.skipped_count}
    finally:
        collection_lock.release()


def collection_error(latest):
    from fastapi.responses import JSONResponse
    return JSONResponse({"status": "failed", "error_kind": latest.error_kind if latest else "CollectionError"},
                        status_code=502)
