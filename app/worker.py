"""Opt-in scheduled collector and health bot for approved public HTTPS feeds."""
import argparse
import json
import logging
import signal
import threading

from sqlalchemy.orm import sessionmaker

from app.collector import collect_source
from app.brief import source_health
from app.db import engine
from app.models import Source
from app.monitor import run_analysis
from app.scheduling import CollectionUnavailable, HostDeferred, LeaseLost, due_source_ids, recover_stale_runs

log = logging.getLogger("ghuptachara.worker")


def run_once(factory, *, limit=100, stop=None):
    result = {"recovered": 0, "due": 0, "completed": 0, "failed": 0, "deferred": 0, "unavailable": 0}
    with factory() as session:
        result["recovered"] = recover_stale_runs(session)
        ids = due_source_ids(session, limit=limit)
    result["due"] = len(ids)
    for sid in ids:
        if stop is not None and stop.is_set():
            break
        with factory() as session:
            try:
                run = collect_source(session, session.get(Source, sid), scheduled=True)
                result["completed"] += 1
                log.info("source=%s run=%s status=%s http=%s new=%s skipped=%s",
                         sid, run.id, run.status, run.http_status, run.inserted_count, run.skipped_count)
            except (CollectionUnavailable, LeaseLost):
                result["unavailable"] += 1
            except HostDeferred:
                result["deferred"] += 1
            except Exception as exc:
                result["failed"] += 1
                log.warning("source=%s failed (%s)", sid, type(exc).__name__)
    with factory() as session:
        flagged = [x for x in source_health(session)["sources"] if x["health_flags"] and x["enabled"]]
    result["flagged_sources"] = len(flagged)
    for source in flagged:
        log.info("health source=%s flags=%s", source["id"], ",".join(source["health_flags"]))
    if stop is None or not stop.is_set():
        with factory() as session:
            result["analysis"] = run_analysis(session)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--once", action="store_true")
    parser.add_argument("--poll-seconds", type=int, default=30)
    parser.add_argument("--max-sources", type=int, default=100)
    parser.add_argument("--local-sqlite", action="store_true", help="Explicit single-worker local test mode")
    args = parser.parse_args()
    if not 5 <= args.poll_seconds <= 3600 or not 1 <= args.max_sources <= 1000:
        parser.error("poll must be 5–3600 seconds and max sources 1–1000")
    if engine.dialect.name != "postgresql" and not (engine.dialect.name == "sqlite" and args.local_sqlite):
        parser.error("Use PostgreSQL for deployed workers; --local-sqlite is single-operator testing only")
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    stop = threading.Event()
    for signum in (signal.SIGINT, signal.SIGTERM):
        signal.signal(signum, lambda *_: stop.set())
    while not stop.is_set():
        try:
            result = run_once(factory, limit=args.max_sources, stop=stop)
            print(json.dumps(result), flush=True)
            if args.once:
                return int(result["failed"] > 0)
        except Exception as exc:
            log.error("Worker cycle failed (%s)", type(exc).__name__)
            if args.once:
                return 1
        stop.wait(args.poll_seconds)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
