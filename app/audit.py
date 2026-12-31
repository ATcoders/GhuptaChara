"""Transactional audit for supported application writes; not a tamper-proof ledger."""
from contextvars import ContextVar
from datetime import date, datetime, timezone
from sqlalchemy import event, inspect, insert
from sqlalchemy.orm import Session

actor_context = ContextVar("gc_actor", default="system")
TRACKED = {"Account", "Source", "ResearchCase", "ResearchEvidence", "ResearchSnapshot", "Watchlist",
           "Alert", "SourceGrade", "InformationGrade", "Claim", "ClaimAssessment", "CaseNote",
           "ReportSubmission", "ReportDecision", "Article", "LocationAssessment", "ImageInspection"}
# Avoid duplicating lengthy captured evidence/payloads. Audit fields changed plus record IDs and hash.
OMIT = {"password_hash", "lease_token", "etag", "last_modified", "validator_url", "captured_article",
        "payload", "evidence", "citations", "metadata_clues", "rule_snapshot", "metrics", "assessment", "summary", "anchor_tokens"}


def scalar(value):
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, (str, int, bool, float)) or value is None:
        return value[:4000] if isinstance(value, str) else value
    return None


def record(session, entity, entity_id, action, details):
    from app.models import AuditEvent
    session.execute(insert(AuditEvent).values(actor=session.info.get("actor", actor_context.get()),
                   entity=entity, entity_id=str(entity_id), action=action, details=details,
                   created_at=datetime.now(timezone.utc)))


@event.listens_for(Session, "before_flush")
def track(session, _context, _instances):
    pending = []
    for action, rows in (("create", session.new), ("update", session.dirty), ("delete", session.deleted)):
        for row in rows:
            name = type(row).__name__
            # Article ingestion has provenance + collection run; log later modifications only.
            if name not in TRACKED or (name == "Article" and action == "create"):
                continue
            state = inspect(row)
            fields = {}
            for col in state.mapper.column_attrs:
                key = col.key
                history = state.attrs[key].history
                if action == "update" and not history.has_changes():
                    continue
                if key in OMIT:
                    fields[key] = {"changed": True}
                elif action == "update":
                    fields[key] = {"before": scalar(history.deleted[0]) if history.deleted else None,
                                   "after": scalar(history.added[0]) if history.added else None}
                else:
                    fields[key] = scalar(getattr(row, key))
            if fields:
                pending.append((row, name, action, fields))
    session.info["_audit_pending"] = pending


@event.listens_for(Session, "after_flush_postexec")
def persist(session, _context):
    for row, name, action, details in session.info.pop("_audit_pending", []):
        if name == "Article":
            details["content_sha256"] = getattr(row, "content_sha256", None)
        record(session, name, row.id, action, details)
