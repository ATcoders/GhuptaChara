"""Authenticated, read-only signal screening with bounded concurrent computation."""
from datetime import date, datetime, timedelta, timezone
from threading import BoundedSemaphore
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.api import get_session
from app.signals import build_signals, signal_evidence

router = APIRouter(prefix="/api/v1/signals", tags=["coverage signals"])
SLOTS = BoundedSemaphore(2)


def bounded(fn, *args, **kwargs):
    if not SLOTS.acquire(blocking=False):
        raise HTTPException(429, "Coverage screening busy; retry later", headers={"Retry-After": "5"})
    try:
        return fn(*args, **kwargs)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    finally:
        SLOTS.release()


@router.get("")
def signals(as_of: date | None = None, days: int = Query(7, ge=1, le=14),
            history: int = Query(6, ge=4, le=8), session: Session = Depends(get_session)):
    return bounded(build_signals, session, as_of or datetime.now(timezone.utc).date()-timedelta(days=1), days, history)


@router.get("/evidence")
def evidence(as_of: date, days: int = Query(7, ge=1, le=14), history: int = Query(6, ge=4, le=8),
             period: int | None = Query(None, ge=0, le=8), topic: str | None = Query(None, max_length=64),
             publisher: str | None = Query(None, max_length=600), population: Literal["cohort", "all"] = "cohort",
             offset: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=200),
             session: Session = Depends(get_session)):
    return bounded(signal_evidence, session, as_of, days, history, period=period, topic=topic,
                   publisher=publisher, population=population, offset=offset, limit=limit)
