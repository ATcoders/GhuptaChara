"""Single-operator research dossiers and frozen, evidence-linked assessments."""
from datetime import date, datetime, timezone
from hashlib import sha256
import json
from typing import Literal, Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, StringConstraints
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, joinedload, load_only

from app.api import get_session
from app.brief import article_record, build_brief, utc_stamp, window_bounds
from app.models import Article, ResearchCase, ResearchEvidence, ResearchSnapshot

router = APIRouter(prefix="/api/v1/research", tags=["research"])
TextRequired = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=4000)]
ShortRequired = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
TextOptional = Annotated[str, StringConstraints(strip_whitespace=True, max_length=4000)]


class CaseInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: ShortRequired
    question: TextRequired
    hypothesis: TextRequired
    query: Annotated[str, StringConstraints(strip_whitespace=True, max_length=200)] = ""
    as_of: date
    days: int = Field(default=7, ge=1, le=90)
    judgment: TextOptional = ""
    confidence: Literal["unassessed", "low", "moderate", "high"] = "unassessed"
    rationale: TextOptional = ""
    gaps: TextOptional = ""


class EvidenceInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    article_id: int = Field(gt=0)
    assessment: Literal["supports", "challenges", "context", "unclear"]
    note: TextRequired


def now():
    return datetime.now(timezone.utc)


def lookup(session, cls, key):
    row = session.get(cls, key)
    if row is None:
        raise HTTPException(404, "Record not found")
    return row


def locked_case(session, id):
    # Serialize dossier/evidence mutations on the case row across workers.
    result = session.execute(update(ResearchCase).where(ResearchCase.id == id)
                             .values(updated_at=ResearchCase.updated_at))
    if result.rowcount != 1:
        raise HTTPException(404, "Record not found")
    return lookup(session, ResearchCase, id)


def checked_case(data: CaseInput):
    try:
        window_bounds(data.as_of, data.days)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    return data.model_dump()


def case_record(row):
    cols = ("id", "title", "question", "hypothesis", "query", "days", "judgment",
            "confidence", "rationale", "gaps", "status")
    return {**{key: getattr(row, key) for key in cols}, "as_of": row.as_of.isoformat(),
            "created_at": utc_stamp(row.created_at).isoformat(), "updated_at": utc_stamp(row.updated_at).isoformat()}


def evidence_record(row):
    return {"id": row.id, "article_id": row.article_id, "assessment": row.assessment,
            "note": row.note, "article": row.captured_article,
            "captured_at": utc_stamp(row.captured_at).isoformat()}


def snapshot_record(row):
    return {"id": row.id, "created_at": utc_stamp(row.created_at).isoformat(), "sha256": row.sha256}


def canonical_hash(payload):
    return sha256(json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
                             allow_nan=False).encode("utf-8")).hexdigest()


def case_details(session, row):
    evidence = session.scalars(select(ResearchEvidence).where(ResearchEvidence.case_id == row.id)
                               .order_by(ResearchEvidence.id)).all()
    snapshots = session.scalars(select(ResearchSnapshot).options(load_only(ResearchSnapshot.id, ResearchSnapshot.created_at, ResearchSnapshot.sha256)).where(ResearchSnapshot.case_id == row.id)
                                .order_by(ResearchSnapshot.id.desc()).limit(100)).all()
    return {**case_record(row), "evidence": [evidence_record(e) for e in evidence],
            "snapshots": [snapshot_record(s) for s in snapshots]}


def mark_draft(row):
    row.status = "draft"
    row.updated_at = now()


@router.get("/cases")
def list_cases(limit: int = Query(50, ge=1, le=100), offset: int = Query(0, ge=0),
               session: Session = Depends(get_session)):
    rows = session.scalars(select(ResearchCase).order_by(ResearchCase.updated_at.desc(), ResearchCase.id.desc())
                           .offset(offset).limit(limit)).all()
    return [case_record(x) for x in rows]


@router.post("/cases", status_code=201)
def create_case(data: CaseInput, session: Session = Depends(get_session)):
    row = ResearchCase(**checked_case(data))
    session.add(row)
    session.commit()
    session.refresh(row)
    return case_details(session, row)


@router.get("/cases/{case_id}")
def get_case(case_id: int, session: Session = Depends(get_session)):
    return case_details(session, lookup(session, ResearchCase, case_id))


@router.put("/cases/{case_id}")
def update_case(case_id: int, data: CaseInput, session: Session = Depends(get_session)):
    row = locked_case(session, case_id)
    for key, value in checked_case(data).items():
        setattr(row, key, value)
    mark_draft(row)
    session.commit()
    return case_details(session, row)


@router.post("/cases/{case_id}/evidence", status_code=201)
def attach_evidence(case_id: int, data: EvidenceInput, session: Session = Depends(get_session)):
    row = locked_case(session, case_id)
    article = session.scalar(select(Article).options(joinedload(Article.source)).where(Article.id == data.article_id))
    if article is None:
        raise HTTPException(404, "Article not found")
    existing = session.scalar(select(ResearchEvidence).where(
        ResearchEvidence.case_id == case_id, ResearchEvidence.article_id == data.article_id))
    if existing:
        # Change analyst assessment only. Keep the first captured evidence unchanged.
        existing.assessment, existing.note = data.assessment, data.note
    else:
        if (session.scalar(select(func.count(ResearchEvidence.id)).where(ResearchEvidence.case_id == case_id)) or 0) >= 200:
            raise HTTPException(409, "A case supports up to 200 captured articles")
        existing = ResearchEvidence(case_id=case_id, article_id=article.id, assessment=data.assessment,
                                    note=data.note, captured_article=article_record(article))
        session.add(existing)
    mark_draft(row)
    try:
        session.commit()
    except IntegrityError as exc:
        session.rollback()
        raise HTTPException(409, "Concurrent change; reload the case") from exc
    return evidence_record(existing)


@router.delete("/cases/{case_id}/evidence/{evidence_id}")
def remove_evidence(case_id: int, evidence_id: int, session: Session = Depends(get_session)):
    row = locked_case(session, case_id)
    item = lookup(session, ResearchEvidence, evidence_id)
    if item.case_id != case_id:
        raise HTTPException(404, "Evidence not found in this case")
    session.delete(item)
    mark_draft(row)
    session.commit()
    return {"removed": evidence_id}


@router.post("/cases/{case_id}/review", status_code=201)
def freeze_review(case_id: int, request: Request, session: Session = Depends(get_session)):
    if request.state.principal.id is not None:
        raise HTTPException(409, "Use the workflow desk to submit a report for approval by a second named account")
    row = locked_case(session, case_id)
    detail = case_details(session, row)
    if not all((row.judgment.strip(), row.rationale.strip(), row.gaps.strip())) or row.confidence == "unassessed":
        raise HTTPException(422, "Enter a judgment, analyst confidence, rationale and remaining gaps before review")
    if not detail["evidence"]:
        raise HTTPException(422, "Capture at least one article before review")
    brief = build_brief(session, row.as_of, row.days, row.query)
    notes = ["Confidence and evidence classification are analyst judgments, not computed probabilities or verified facts.",
             "Publisher excerpts may omit context. Verify original reports and their independence before relying on findings."]
    assessments = {e["assessment"] for e in detail["evidence"]}
    if "challenges" not in assessments:
        notes.append("No captured evidence was marked as challenging the working hypothesis. Actively seek alternatives.")
    if brief["status"] == "no_data":
        notes.append("No dated articles matched the analytical scope. The attached evidence is not a complete time-window sample.")
    row.status = "reviewed"
    row.updated_at = now()
    payload = {"schema_version": 1, "reviewed_at": row.updated_at.isoformat(),
               "case": case_record(row), "evidence": detail["evidence"], "coverage_brief": brief,
               "review_warnings": notes}
    snapshot = ResearchSnapshot(case_id=case_id, payload=payload, sha256=canonical_hash(payload))
    session.add(snapshot)
    session.commit()
    session.refresh(snapshot)
    return snapshot_record(snapshot)


@router.get("/cases/{case_id}/snapshots/{snapshot_id}")
def get_snapshot(case_id: int, snapshot_id: int, session: Session = Depends(get_session)):
    row = lookup(session, ResearchSnapshot, snapshot_id)
    if row.case_id != case_id:
        raise HTTPException(404, "Snapshot not found in this case")
    return {**snapshot_record(row), "integrity_matches": canonical_hash(row.payload) == row.sha256, "payload": row.payload}


@router.get("/cases/{case_id}/snapshots/{snapshot_id}/export")
def export_snapshot(case_id: int, snapshot_id: int, session: Session = Depends(get_session)):
    return JSONResponse(get_snapshot(case_id, snapshot_id, session),
                        headers={"Content-Disposition": f'attachment; filename="research-{case_id}-review-{snapshot_id}.json"'})
