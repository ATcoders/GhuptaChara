"""Durable source leases, backoff, host reservations and crash recovery."""
from datetime import datetime, timedelta, timezone
from uuid import uuid4

from sqlalchemy import or_, select, update
from sqlalchemy.orm import Session
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert

from app.models import CollectionRun, HostThrottle, Source

LEASE_SECONDS = 300
HOST_GAP_SECONDS = 5
MIN_INTERVAL = 300
MAX_INTERVAL = 86400


def now_utc():
    return datetime.now(timezone.utc)


def aware(value):
    return value.replace(tzinfo=timezone.utc) if value and value.tzinfo is None else value


def interval(value):
    if not MIN_INTERVAL <= value <= MAX_INTERVAL:
        raise ValueError("Interval must be 300–86400 seconds")
    return value


def backoff(seconds, failures):
    return min(MAX_INTERVAL, interval(seconds) * (2 ** min(max(failures - 1, 0), 16)))


class CollectionUnavailable(RuntimeError):
    """No network work was started: disabled, leased, not due or cooldown."""


class LeaseLost(RuntimeError):
    """Fencing token no longer owned; never commit stale results."""


class HostDeferred(RuntimeError):
    def __init__(self, until):
        self.until = aware(until)
        super().__init__("Host request cooldown")


def host_key(host):
    return host.rstrip(".").lower().removeprefix("www.")


def reserve_host(bind, host, *, now=None):
    """Atomic reservation, using its own short transaction, for every HTTP hop."""
    current = now or now_utc()
    key = host_key(host)
    with Session(bind) as session:
        insert = pg_insert if session.get_bind().dialect.name == "postgresql" else sqlite_insert
        session.execute(insert(HostThrottle).values(host=key, next_request_at=current).on_conflict_do_nothing())
        result = session.execute(update(HostThrottle).where(HostThrottle.host == key,
                       HostThrottle.next_request_at <= current).values(next_request_at=current + timedelta(seconds=HOST_GAP_SECONDS)))
        if result.rowcount != 1:
            until = session.scalar(select(HostThrottle.next_request_at).where(HostThrottle.host == key))
            session.commit()
            raise HostDeferred(until)
        session.commit()


def defer_host(bind, host, until):
    if not host or not until:
        return
    key = host_key(host)
    with Session(bind) as session:
        insert = pg_insert if session.get_bind().dialect.name == "postgresql" else sqlite_insert
        session.execute(insert(HostThrottle).values(host=key, next_request_at=until).on_conflict_do_nothing())
        session.execute(update(HostThrottle).where(HostThrottle.host == key,
                        HostThrottle.next_request_at < until).values(next_request_at=until))
        session.commit()


def claim_source(session, source_id, *, scheduled=False, approved_only=False, cooldown=0,
                 now=None, fixture=False, probe=False):
    current = now or now_utc()
    token = str(uuid4())
    filters = [Source.id == source_id, Source.enabled.is_(True), Source.review_status != "paused",
               Source.lease_token.is_(None)]
    if not fixture:
        filters.append(or_(Source.retry_not_before.is_(None), Source.retry_not_before <= current))
    if approved_only or scheduled:
        filters.extend([Source.review_status == "approved", Source.url.startswith("https://"),
                        Source.permission_url.is_not(None), Source.permission_note.is_not(None)])
    if scheduled:
        filters.extend([Source.schedule_enabled.is_(True), Source.next_run_at <= current])
    if cooldown:
        filters.append(or_(Source.last_attempt_at.is_(None),
                           Source.last_attempt_at <= current - timedelta(seconds=cooldown)))
    result = session.execute(update(Source).where(*filters).execution_options(synchronize_session=False).values(
        lease_token=token, lease_until=current + timedelta(seconds=LEASE_SECONDS), last_attempt_at=current))
    if result.rowcount != 1:
        session.rollback()
        raise CollectionUnavailable("Source disabled, leased, not due, unapproved or cooling down")
    # Claim AND running row commit together, before any network call.
    run = CollectionRun(source_id=source_id, lease_token=token, trigger="test" if probe else "scheduled" if scheduled else "manual",
                        started_at=current, status="running", found_count=0, inserted_count=0, error_count=0)
    session.add(run)
    session.flush()
    run_id = run.id
    session.commit()
    return run_id, token, current


def lock_owned_source(session, source_id, token):
    """First write fences recovery/other collectors across the final transaction."""
    result = session.execute(update(Source).where(Source.id == source_id, Source.lease_token == token)
                             .execution_options(synchronize_session=False).values(lease_token=token))
    if result.rowcount != 1:
        session.rollback()
        raise LeaseLost("Collection lease lost; stale results discarded")
    return session.get(Source, source_id, populate_existing=True)


def finish_source(source, *, status, finished, retry_at=None):
    if status == "completed":
        source.failure_count = 0
        source.retry_not_before = None
        due = finished + timedelta(seconds=interval(source.interval_seconds))
    elif status == "failed":
        source.failure_count += 1
        due = finished + timedelta(seconds=backoff(source.interval_seconds, source.failure_count))
        if retry_at:
            due = max(due, aware(retry_at))
        source.retry_not_before = due
    else:
        due = max(finished + timedelta(seconds=HOST_GAP_SECONDS), aware(retry_at) or finished)
        source.retry_not_before = due
    source.next_run_at = due if source.schedule_enabled else None
    source.lease_token = None
    source.lease_until = None


def recover_stale_runs(session, *, now=None):
    """An expired claim is failed once; late workers cannot publish results."""
    current = now or now_utc()
    expired = session.execute(select(Source.id, Source.lease_token).where(
        Source.lease_token.is_not(None), Source.lease_until <= current)).all()
    session.commit()
    recovered = 0
    for sid, token in expired:
        result = session.execute(update(Source).where(Source.id == sid, Source.lease_token == token,
                       Source.lease_until <= current).execution_options(synchronize_session=False).values(lease_token=token))
        if result.rowcount != 1:
            session.rollback()
            continue
        source = session.get(Source, sid, populate_existing=True)
        result = session.execute(update(CollectionRun).where(CollectionRun.source_id == sid,
            CollectionRun.lease_token == token, CollectionRun.status == "running").values(
            status="failed", error_kind="WorkerCrash", error_count=1, finished_at=current))
        recovered += result.rowcount
        finish_source(source, status="failed", finished=current)
        session.commit()
        session.expire_all()
    # Old pre-lease runs left running have no active owner to fence.
    result = session.execute(update(CollectionRun).where(CollectionRun.status == "running",
        CollectionRun.lease_token.is_(None), CollectionRun.started_at <= current - timedelta(seconds=LEASE_SECONDS))
        .execution_options(synchronize_session=False).values(status="failed", error_kind="WorkerCrash", error_count=1, finished_at=current))
    recovered += result.rowcount
    session.commit()
    return recovered


def due_source_ids(session, *, now=None, limit=100):
    current = now or now_utc()
    return list(session.scalars(select(Source.id).where(Source.enabled.is_(True), Source.schedule_enabled.is_(True),
        Source.review_status == "approved", Source.url.startswith("https://"), Source.permission_url.is_not(None),
        Source.permission_note.is_not(None), Source.next_run_at <= current, Source.lease_token.is_(None),
        or_(Source.retry_not_before.is_(None), Source.retry_not_before <= current))
        .order_by(Source.next_run_at, Source.id).limit(limit)))
