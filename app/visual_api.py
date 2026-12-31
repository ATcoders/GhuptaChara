"""Read-only public evidence visuals plus authenticated analyst assessments and local image checks."""
import asyncio
from datetime import date, datetime, timezone
from pathlib import Path
from threading import BoundedSemaphore
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel, ConfigDict, Field, StringConstraints
from typing import Annotated
from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import joinedload, Session
from starlette.concurrency import run_in_threadpool

from app.api import get_session
from app.auth import require
from app.brief import utc_stamp
from app.image_clues import FORMATS, MAX_BYTES, ImageBusy, hamming, inspect_image
from app.models import Article, ImageInspection, LocationAssessment, Story, StoryArticle
from app.visual import assessment_record, brief_evidence, visual_snapshot, publisher_group
from app.visual_regions import REGION_ANCHORS, region_for
from app.workflow import store

router = APIRouter(prefix="/api/v1/visual", tags=["visual intelligence"])
AUTHORS = ("admin", "analyst")
STAFF = (*AUTHORS, "reviewer")
NEAR_LIMIT = 2000
NEAR_DISTANCE = 5
UPLOAD_SLOTS = BoundedSemaphore(4)
UPLOAD_TIMEOUT_SECONDS = 30


@router.get("/capabilities")
def capabilities(request: Request):
    user = request.state.principal
    return {"can_assess": user.id is not None and user.role in AUTHORS,
            "can_view_images": user.id is not None and user.role in STAFF,
            "role": user.role}


@router.get("/basemap")
def basemap():
    return FileResponse(Path(__file__).with_name("world_land.json"), media_type="application/json")


@router.get("/snapshot")
def snapshot(request: Request, as_of: date | None = None, days: int = Query(7, ge=1, le=90),
             limit: int = Query(20, ge=1, le=30), story_id: int | None = Query(None, gt=0),
             session: Session = Depends(get_session)):
    try:
        # Same UTC period and snapshot transaction as the evidence brief.
        if session.get_bind().dialect.name == "postgresql" and not session.in_transaction():
            session.connection(execution_options={"isolation_level": "REPEATABLE READ"})
        conn = session.connection()
        if conn.dialect.name == "sqlite" and not conn.connection.driver_connection.in_transaction:
            conn.exec_driver_sql("BEGIN")
        if story_id is not None and not session.get(Story, story_id):
            raise HTTPException(404, "Story not found")
        return visual_snapshot(session, as_of=as_of or datetime.now(timezone.utc).date(),
                               days=days, limit=limit, story_id=story_id,
                               include_assessments=(request.state.principal.id is not None and request.state.principal.role in STAFF))
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


class AssessmentInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    region: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]
    confidence: Literal["low", "medium", "high", "not_supported"]
    reason: Annotated[str, StringConstraints(strip_whitespace=True, min_length=5, max_length=1000)]
    article_ids: list[Annotated[int, Field(gt=0)]] = Field(min_length=1, max_length=20)


@router.get("/stories/{story_id}/assessments")
def assessments(story_id: int, request: Request, region: str = Query(max_length=80), offset: int = Query(0, ge=0),
                limit: int = Query(20, ge=1, le=50), session: Session = Depends(get_session)):
    require(request, *STAFF)
    if not session.get(Story, story_id) or region not in REGION_ANCHORS:
        raise HTTPException(404, "Story or region not found")
    q = select(LocationAssessment).where(LocationAssessment.story_id == story_id, LocationAssessment.region == region)
    total = session.scalar(select(func.count()).select_from(q.subquery()))
    rows = session.scalars(q.order_by(LocationAssessment.id.desc()).offset(offset).limit(limit)).all()
    return {"total": total, "offset": offset, "assessments": [assessment_record(a) for a in rows]}


@router.post("/stories/{story_id}/assessments", status_code=201)
def add_assessment(story_id: int, data: AssessmentInput, request: Request,
                   session: Session = Depends(get_session)):
    user = require(request, *AUTHORS)
    if not session.get(Story, story_id) or data.region not in REGION_ANCHORS:
        raise HTTPException(404, "Story or region not found")
    if len(set(data.article_ids)) != len(data.article_ids):
        raise HTTPException(422, "Cite distinct stored articles")
    rows = session.scalars(select(Article).join(StoryArticle, StoryArticle.article_id == Article.id)
        .options(joinedload(Article.source)).where(StoryArticle.story_id == story_id,
        Article.id.in_(data.article_ids))).all()
    if len(rows) != len(data.article_ids) or any(
            data.region not in {region_for(m.value) for m in row.mention_links} for row in rows):
        raise HTTPException(422, "Every citation must belong to this story and mention the region")
    if any(row.source.review_status != "approved" for row in rows):
        raise HTTPException(422, "Assessment citations require reviewed sources")
    if data.confidence == "high":
        from app.stories import copy_keys
        pairs = [(publisher_group(a), *copy_keys(a.title, a.summary or "")) for a in rows]
        # Require two non-copy text records with distinct reviewed publisher labels.
        corroborating = any(x[0] and y[0] and x[0] != y[0] and x[1] != y[1]
                            and (not x[2] or not y[2] or x[2] != y[2])
                            for i, x in enumerate(pairs) for y in pairs[i+1:])
        if not corroborating:
            raise HTTPException(422, "High assessment requires two non-copy reviewed publisher labels; still not proof of independence")
    row = LocationAssessment(story_id=story_id, region=data.region, confidence=data.confidence,
                             reason=data.reason, analyst_id=user.id,
                             citations=[brief_evidence(a) for a in sorted(rows, key=lambda a: a.id)])
    store(session, row)
    return assessment_record(row)


def image_record(row, full=False):
    item = {"id": row.id, "article_id": row.article_id, "analyst_id": row.analyst_id,
            "article": row.captured_article, "format": row.format, "width": row.width, "height": row.height,
            "byte_size": row.byte_size, "sha256": row.sha256, "created_at": utc_stamp(row.created_at).isoformat(),
            "method_version": row.method_version}
    if full:
        item.update(pixel_sha256=row.pixel_sha256, visual_hash=row.visual_hash, metadata_clues=row.metadata_clues)
    return item


@router.get("/images")
def images(request: Request, article_id: int | None = Query(None, gt=0), offset: int = Query(0, ge=0),
           limit: int = Query(25, ge=1, le=50), session: Session = Depends(get_session)):
    require(request, *STAFF)
    q = select(ImageInspection)
    if article_id is not None:
        q = q.where(ImageInspection.article_id == article_id)
    total = session.scalar(select(func.count()).select_from(q.subquery()))
    return {"total": total, "offset": offset, "limit": limit,
            "images": [image_record(i) for i in session.scalars(q.order_by(ImageInspection.id.desc()).offset(offset).limit(limit))]}


@router.get("/images/{inspection_id}")
def image_detail(inspection_id: int, request: Request, offset: int = Query(0, ge=0),
                 limit: int = Query(30, ge=1, le=50), session: Session = Depends(get_session)):
    require(request, *STAFF)
    row = session.get(ImageInspection, inspection_id)
    if row is None:
        raise HTTPException(404, "Inspection not found")
    base = select(ImageInspection).where(ImageInspection.id != row.id)
    exact = base.where(or_(ImageInspection.sha256 == row.sha256, ImageInspection.pixel_sha256 == row.pixel_sha256))
    exact_total = session.scalar(select(func.count()).select_from(exact.subquery()))
    exact_matches = [{"kind": "identical_file" if i.sha256 == row.sha256 else "identical_rendered_pixels",
                      "image": image_record(i)} for i in session.scalars(exact.order_by(ImageInspection.id.desc()).offset(offset).limit(limit))]
    near = []
    scanned = 0
    near_truncated = False
    if row.visual_hash is not None:
        candidates = session.scalars(base.where(ImageInspection.visual_hash.is_not(None),
            ImageInspection.sha256 != row.sha256, ImageInspection.pixel_sha256 != row.pixel_sha256)
            .order_by(ImageInspection.id.desc()).limit(NEAR_LIMIT + 1)).all()
        near_truncated = len(candidates) > NEAR_LIMIT
        scored = []
        for candidate in candidates[:NEAR_LIMIT]:
            distance = hamming(row.visual_hash, candidate.visual_hash)
            if distance <= NEAR_DISTANCE:
                scored.append((distance, candidate))
        scanned = min(NEAR_LIMIT, len(candidates))
        scored.sort(key=lambda x: (x[0], -x[1].id))
        near = [{"kind": "perceptual_similarity_candidate", "distance": d, "image": image_record(i)}
                for d, i in scored[:limit]]
        near_truncated = near_truncated or len(scored) > limit
    return {"inspection": image_record(row, full=True), "exact_matches": exact_matches, "exact_total": exact_total,
            "offset": offset, "limit": limit, "similarity_candidates": near, "similarity_scanned": scanned,
            "similarity_truncated": near_truncated, "similarity_distance_threshold": NEAR_DISTANCE,
            "notice": "Operator-supplied association is not verified. Exact bytes/pixels or similar fingerprints are reuse clues, "
                      "not proof of origin or alteration. Editing-software tags are optional and forgeable. No external reverse image search."}


def persist_image(session, article_id, analyst_id, data, media_type):
    article = session.get(Article, article_id)
    if article is None:
        raise HTTPException(404, "Article not found")
    if article.source.review_status != "approved":
        raise HTTPException(422, "Image association requires a reviewed article source")
    try:
        clues = inspect_image(data, media_type)
    except ImageBusy as exc:
        raise HTTPException(429, "Image processing busy; try again") from exc
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    existing = session.scalar(select(ImageInspection).where(ImageInspection.article_id == article_id,
                                                           ImageInspection.sha256 == clues["sha256"]))
    if existing:
        return {"image": image_record(existing, full=True), "created": False}
    row = ImageInspection(article_id=article_id, analyst_id=analyst_id,
                          captured_article=brief_evidence(article), **clues)
    session.add(row)
    try:
        session.commit()
    except IntegrityError:
        session.rollback()
        existing = session.scalar(select(ImageInspection).where(ImageInspection.article_id == article_id,
                                                               ImageInspection.sha256 == clues["sha256"]))
        if existing:
            return {"image": image_record(existing, full=True), "created": False}
        raise HTTPException(409, "Conflicting image inspection; retry") from None
    return {"image": image_record(row, full=True), "created": True}


@router.post("/images")
async def upload_image(request: Request, article_id: int = Query(gt=0), confirmed: bool = Query(False),
                       session: Session = Depends(get_session)):
    user = require(request, *AUTHORS)
    if not confirmed:
        raise HTTPException(422, "Confirm permitted association with a reviewed public article")
    media = request.headers.get("content-type", "").split(";", 1)[0].strip().lower()
    if media not in FORMATS:
        raise HTTPException(415, "JPEG, PNG or WebP required")
    declared = request.headers.get("content-length")
    if declared:
        try:
            if int(declared) < 0:
                raise HTTPException(400, "Invalid content length")
            if int(declared) > MAX_BYTES:
                raise HTTPException(413, "Image exceeds 5 MiB")
        except ValueError as exc:
            raise HTTPException(400, "Invalid content length") from exc
    if not UPLOAD_SLOTS.acquire(blocking=False):
        raise HTTPException(429, "Image upload capacity busy")
    try:
        data = bytearray()
        try:
            async with asyncio.timeout(UPLOAD_TIMEOUT_SECONDS):
                async for chunk in request.stream():
                    if len(data) + len(chunk) > MAX_BYTES:
                        raise HTTPException(413, "Image exceeds 5 MiB")
                    data.extend(chunk)
        except TimeoutError as exc:
            raise HTTPException(408, "Image upload deadline exceeded") from exc
        return await run_in_threadpool(persist_image, session, article_id, user.id, bytes(data), media)
    finally:
        UPLOAD_SLOTS.release()
