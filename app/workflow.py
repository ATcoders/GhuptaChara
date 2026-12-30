"""Named-account analyst judgments, evidence links and second-person report release."""
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.orm import Session

from app.api import get_session
from app.auth import require, principal
from app.brief import article_record, utc_stamp
from app.models import (Account, Article, AuditEvent, CaseNote, Claim, ClaimAssessment, InformationGrade,
                        ReportDecision, ReportSubmission, ResearchCase, ResearchEvidence, Source, SourceGrade)
from app.research import canonical_hash, case_record, evidence_record, lookup

router = APIRouter(prefix="/api/v1/workflow", tags=["analyst workflow"])
AUTHORS = ("admin", "analyst")
REVIEWERS = ("admin", "reviewer")
STAFF = ("admin", "analyst", "reviewer")
ALL = (*STAFF, "viewer")
Reason = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=4000)]
Positive = Annotated[int, Field(gt=0)]
Confidence = Literal["low", "medium", "high"]


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid")


class SourceInput(Input):
    grade: Literal["A", "B", "C", "D", "E", "F"]
    reason: Reason


class InformationInput(Input):
    grade: int = Field(ge=1, le=6)
    reason: Reason


class ClaimInput(Input):
    statement: Reason


class NoteInput(Input):
    note: Reason


class AssessmentInput(Input):
    status: Literal["unconfirmed", "corroborated", "disputed", "false"]
    confidence: Confidence
    reason: Reason
    supporting: list[Positive] = Field(default_factory=list, max_length=50)
    opposing: list[Positive] = Field(default_factory=list, max_length=50)

    @model_validator(mode="after")
    def validate_evidence(self):
        if len(set(self.supporting)) != len(self.supporting) or len(set(self.opposing)) != len(self.opposing):
            raise ValueError("Duplicate evidence IDs")
        if set(self.supporting) & set(self.opposing):
            raise ValueError("The same record cannot occupy both sides")
        if self.status == "corroborated" and len(self.supporting) < 2:
            raise ValueError("Corroborated requires at least two supporting records")
        if self.status == "disputed" and (not self.supporting or not self.opposing):
            raise ValueError("Disputed requires supporting and opposing evidence")
        if self.status == "false" and not self.opposing:
            raise ValueError("False requires opposing evidence and a reason")
        return self


class Section(Input):
    text: Reason
    article_ids: list[Positive] = Field(default_factory=list, max_length=100)


class SubmissionInput(Input):
    what_we_know: Section
    what_we_assess: Section
    what_is_missing: Section
    confidence: Confidence

    @model_validator(mode="after")
    def citations(self):
        for section in (self.what_we_know, self.what_we_assess, self.what_is_missing):
            if len(set(section.article_ids)) != len(section.article_ids):
                raise ValueError("Duplicate section citations")
        if not self.what_we_know.article_ids or not self.what_we_assess.article_ids:
            raise ValueError("Known and assessed sections require evidence citations")
        return self


class DecisionInput(Input):
    status: Literal["approved", "rejected"]
    reason: Reason
    sha256: Annotated[str, StringConstraints(pattern=r"^[a-f0-9]{64}$")]
    confirmed: Literal[True]


def serialize(row, fields):
    return {"id": row.id, "created_at": utc_stamp(row.created_at).isoformat(),
            **{name: getattr(row, name) for name in fields}}


def grade_record(row):
    fields = ["grade", "reason", "analyst_id"]
    if isinstance(row, SourceGrade):
        fields.extend(["source_id", "captured_source"])
    else:
        fields.extend(["article_id", "captured_article"])
    return serialize(row, fields)


def history(session, model, column, id, offset=0, limit=50):
    return session.scalars(select(model).where(column == id).order_by(model.id.desc()).offset(offset).limit(limit)).all()


def store(session, row):
    session.add(row)
    try:
        session.commit()
        session.refresh(row)
    except IntegrityError as exc:
        session.rollback()
        raise HTTPException(409, "Concurrent or conflicting operation; reload records") from exc
    except OperationalError as exc:
        session.rollback()
        if getattr(exc.orig, "sqlstate", "") in {"40001", "40P01"} or "database is locked" in str(exc.orig):
            raise HTTPException(409, "Concurrent change; retry after reloading") from exc
        raise HTTPException(503, "Database unavailable") from exc
    return row


def case_evidence(session, case_id):
    lookup(session, ResearchCase, case_id)
    return {row.article_id: evidence_record(row) for row in session.scalars(
        select(ResearchEvidence).where(ResearchEvidence.case_id == case_id).order_by(ResearchEvidence.id))}


def selected_evidence(items, ids):
    if set(ids) - items.keys():
        raise HTTPException(422, "All evidence IDs must refer to articles captured in this case")
    return [items[id] for id in ids]


@router.get("/me")
def identity(request: Request):
    user = principal(request)
    return {"id": user.id, "username": user.username, "role": user.role, "accounts_enabled": user.id is not None}


@router.get("/sources/{id}/grades")
def source_grades(id: int, request: Request, offset: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=100),
                  session: Session = Depends(get_session)):
    require(request, *STAFF)
    source = lookup(session, Source, id)
    return {"source": {"id": id, "name": source.name, "url": source.url, "publisher": source.publisher},
            "history": [grade_record(r) for r in history(session, SourceGrade, SourceGrade.source_id, id, offset, limit)]}


@router.post("/sources/{id}/grades", status_code=201)
def grade_source(id: int, data: SourceInput, request: Request, session: Session = Depends(get_session)):
    user = require(request, *AUTHORS)
    source = lookup(session, Source, id)
    captured = {k: getattr(source, k) for k in ("id", "name", "url", "publisher", "source_kind", "review_status")}
    return grade_record(store(session, SourceGrade(source_id=id, analyst_id=user.id, captured_source=captured, **data.model_dump())))


@router.get("/articles/{id}/grades")
def information_grades(id: int, request: Request, offset: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=100),
                       session: Session = Depends(get_session)):
    require(request, *STAFF)
    article = lookup(session, Article, id)
    return {"article": article_record(article),
            "history": [grade_record(r) for r in history(session, InformationGrade, InformationGrade.article_id, id, offset, limit)]}


@router.post("/articles/{id}/grades", status_code=201)
def grade_information(id: int, data: InformationInput, request: Request, session: Session = Depends(get_session)):
    user = require(request, *AUTHORS)
    article = lookup(session, Article, id)
    return grade_record(store(session, InformationGrade(article_id=id, analyst_id=user.id, captured_article=article_record(article),
                                                       **data.model_dump())))


@router.get("/cases/{id}/notes")
def notes(id: int, request: Request, offset: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=100),
          session: Session = Depends(get_session)):
    require(request, *STAFF)
    lookup(session, ResearchCase, id)
    return [serialize(n, ("case_id", "note", "analyst_id")) for n in history(session, CaseNote, CaseNote.case_id, id, offset, limit)]


@router.post("/cases/{id}/notes", status_code=201)
def create_note(id: int, data: NoteInput, request: Request, session: Session = Depends(get_session)):
    user = require(request, *AUTHORS)
    lookup(session, ResearchCase, id)
    return serialize(store(session, CaseNote(case_id=id, note=data.note, analyst_id=user.id)), ("case_id", "note", "analyst_id"))


def assessment_record(row):
    return serialize(row, ("claim_id", "status", "confidence", "reason", "evidence", "analyst_id"))


def claim_record(session, row):
    latest = history(session, ClaimAssessment, ClaimAssessment.claim_id, row.id, limit=1)
    return {**serialize(row, ("case_id", "statement", "analyst_id")),
            "latest_assessment": assessment_record(latest[0]) if latest else None}


@router.get("/cases/{id}/claims")
def claims(id: int, request: Request, offset: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=100),
           session: Session = Depends(get_session)):
    require(request, *STAFF)
    lookup(session, ResearchCase, id)
    return [claim_record(session, row) for row in history(session, Claim, Claim.case_id, id, offset, limit)]


@router.post("/cases/{id}/claims", status_code=201)
def create_claim(id: int, data: ClaimInput, request: Request, session: Session = Depends(get_session)):
    user = require(request, *AUTHORS)
    lookup(session, ResearchCase, id)
    return claim_record(session, store(session, Claim(case_id=id, statement=data.statement, analyst_id=user.id)))


@router.get("/claims/{id}/assessments")
def assessments(id: int, request: Request, offset: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=100),
                session: Session = Depends(get_session)):
    require(request, *STAFF)
    lookup(session, Claim, id)
    return [assessment_record(r) for r in history(session, ClaimAssessment, ClaimAssessment.claim_id, id, offset, limit)]


@router.post("/claims/{id}/assessments", status_code=201)
def assess_claim(id: int, data: AssessmentInput, request: Request, session: Session = Depends(get_session)):
    user = require(request, *AUTHORS)
    claim = lookup(session, Claim, id)
    items = case_evidence(session, claim.case_id)
    supports = selected_evidence(items, data.supporting)
    opposing = selected_evidence(items, data.opposing)
    if data.status == "corroborated":
        publishers = {" ".join((e["article"].get("publisher") or "").casefold().split())
                      for e in supports if e["article"].get("source_review_status") == "approved"}
        publishers.discard("")
        if len(publishers) < 2:
            raise HTTPException(422, "Corroborated requires two reviewed publisher labels; verify independence manually")
    evidence = [{"side": side, **e} for side, records in (("supporting", supports), ("opposing", opposing)) for e in records]
    row = ClaimAssessment(claim_id=id, analyst_id=user.id, status=data.status, confidence=data.confidence,
                          reason=data.reason, evidence=evidence)
    return assessment_record(store(session, row))


def decision_record(row):
    return serialize(row, ("submission_id", "reviewer_id", "status", "reason")) if row else None


def submission_record(session, row, include_payload=False):
    decision = session.scalar(select(ReportDecision).where(ReportDecision.submission_id == row.id))
    result = {**serialize(row, ("case_id", "submitted_by", "sha256")), "decision": decision_record(decision),
              "status": decision.status if decision else "submitted",
              "integrity_matches": canonical_hash(row.payload) == row.sha256}
    if include_payload:
        result["payload"] = row.payload
    return result


@router.post("/cases/{id}/submissions", status_code=201)
def submit(id: int, data: SubmissionInput, request: Request, session: Session = Depends(get_session)):
    user = require(request, *AUTHORS)
    # Consistent multi-query snapshot while collecting case, evidence, grades and claims.
    if not session.in_transaction() and session.get_bind().dialect.name == "postgresql":
        session.connection(execution_options={"isolation_level": "REPEATABLE READ"})
    connection = session.connection()
    if connection.dialect.name == "sqlite" and not connection.connection.driver_connection.in_transaction:
        connection.exec_driver_sql("BEGIN")
    case = lookup(session, ResearchCase, id)
    items = case_evidence(session, id)
    section_data = {}
    used = set()
    for key in ("what_we_know", "what_we_assess", "what_is_missing"):
        section = getattr(data, key)
        selected_evidence(items, section.article_ids)
        used.update(section.article_ids)
        section_data[key] = section.model_dump()
    # Include all attached evidence as context, each cite resolves to this snapshot.
    evidence = list(items.values())
    grades = {"sources": {}, "information": {}}
    for e in evidence:
        a = e["article"]
        for kind, model, column, key in (("sources", SourceGrade, SourceGrade.source_id, a["source_id"]),
                                        ("information", InformationGrade, InformationGrade.article_id, a["id"])):
            if str(key) not in grades[kind]:
                current = history(session, model, column, key, limit=1)
                grades[kind][str(key)] = grade_record(current[0]) if current else None
    claim_rows = history(session, Claim, Claim.case_id, id, limit=101)
    if len(claim_rows) > 100:
        raise HTTPException(422, "This report supports up to 100 case claims; use a narrower case")
    claim_snapshots = [claim_record(session, c) for c in claim_rows]
    payload = {"schema_version": 1, "claims": claim_snapshots, "case": case_record(case), "sections": section_data, "confidence": data.confidence,
               "evidence": evidence, "cited_article_ids": sorted(used), "grades": grades,
               "notice": "Analyst-authored statements and judgments; citations do not automatically establish truth or independence."}
    row = store(session, ReportSubmission(case_id=id, submitted_by=user.id, payload=payload, sha256=canonical_hash(payload)))
    return submission_record(session, row)


@router.get("/submissions")
def submissions(request: Request, case_id: int | None = None, offset: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=100),
                session: Session = Depends(get_session)):
    user = require(request, *ALL)
    query = select(ReportSubmission)
    if case_id:
        query = query.where(ReportSubmission.case_id == case_id)
    if user.role == "viewer":
        query = query.join(ReportDecision, ReportDecision.submission_id == ReportSubmission.id).where(ReportDecision.status == "approved")
    rows = session.scalars(query.order_by(ReportSubmission.id.desc()).offset(offset).limit(limit))
    return [submission_record(session, r) for r in rows]


@router.get("/submissions/{id}")
def get_submission(id: int, request: Request, session: Session = Depends(get_session)):
    user = require(request, *ALL)
    row = lookup(session, ReportSubmission, id)
    result = submission_record(session, row, include_payload=True)
    if user.role == "viewer" and result["status"] != "approved":
        raise HTTPException(404, "Released report not found")
    return result


@router.post("/submissions/{id}/decision", status_code=201)
def decide(id: int, data: DecisionInput, request: Request, session: Session = Depends(get_session)):
    user = require(request, *REVIEWERS)
    row = lookup(session, ReportSubmission, id)
    if user.id == row.submitted_by:
        raise HTTPException(403, "A different named reviewer must decide this submission")
    if data.sha256 != row.sha256 or canonical_hash(row.payload) != row.sha256:
        raise HTTPException(409, "Report version or integrity check failed")
    if session.scalar(select(ReportDecision.id).where(ReportDecision.submission_id == id)):
        raise HTTPException(409, "Submission already decided")
    return decision_record(store(session, ReportDecision(submission_id=id, reviewer_id=user.id,
                                                        status=data.status, reason=data.reason)))


@router.get("/submissions/{id}/release")
def release(id: int, request: Request, session: Session = Depends(get_session)):
    data = get_submission(id, request, session)
    if data["status"] != "approved" or not data["integrity_matches"]:
        raise HTTPException(409, "Only an approved, integrity-checked submission may be released")
    return JSONResponse(data, headers={"Content-Disposition": f'attachment; filename="approved-report-{id}.json"'})


@router.get("/audit")
def audit_log(request: Request, offset: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=100),
              entity: str = Query("", max_length=64), session: Session = Depends(get_session)):
    require(request, "admin")
    query = select(AuditEvent)
    if entity:
        query = query.where(AuditEvent.entity == entity)
    rows = session.scalars(query.order_by(AuditEvent.id.desc()).offset(offset).limit(limit))
    return [serialize(r, ("actor", "action", "entity", "entity_id", "details")) for r in rows]


@router.get("/accounts")
def accounts(request: Request, offset: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=100),
             session: Session = Depends(get_session)):
    require(request, "admin")
    return [serialize(r, ("username", "role", "enabled")) for r in session.scalars(
        select(Account).order_by(Account.id).offset(offset).limit(limit))]
