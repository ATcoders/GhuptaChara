"""Phase 3 analysis cycle and trusted operator CLI. No new browser writes."""
import argparse
import json
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from app.db import SessionLocal
from app.models import Alert, AnalysisState, Watchlist
from app.stories import cluster_batch
from app.watchlists import Rules, evaluate_watchlist, validate_selected_sources


def lock_analysis(session, now):
    """Serialize analysis and operator mutations, releasing on commit/rollback."""
    dialect = session.get_bind().dialect.name
    if dialect == "postgresql":
        from sqlalchemy.dialects.postgresql import insert
    elif dialect == "sqlite":
        from sqlalchemy.dialects.sqlite import insert
    else:
        raise ValueError("Unsupported analysis database")
    session.execute(insert(AnalysisState).values(key="phase3", revision=0, updated_at=now)
                    .on_conflict_do_nothing(index_elements=["key"]))
    session.execute(update(AnalysisState).where(AnalysisState.key == "phase3")
                    .values(revision=AnalysisState.revision + 1, updated_at=now))


def run_analysis(session, *, batch_size=500, max_watchlists=20, now=None):
    if not 1 <= batch_size <= 1000 or not 1 <= max_watchlists <= 100:
        raise ValueError("Invalid analysis batch size")
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None:
        raise ValueError("Analysis time must be timezone-aware")
    now = now.astimezone(timezone.utc)
    try:
        lock_analysis(session, now)
        result = cluster_batch(session, batch_size)
        watches = session.scalars(select(Watchlist).where(Watchlist.enabled.is_(True))
                .order_by(Watchlist.last_evaluated_at.asc().nulls_first(), Watchlist.id)
                .limit(max_watchlists)).all()
        result["watchlists_evaluated"] = len(watches)
        result["alerts_created"] = sum(evaluate_watchlist(session, watch, now) for watch in watches)
        session.commit()
        return result
    except Exception:
        session.rollback()
        raise


def clean_name(name):
    name = name.strip()
    if not 1 <= len(name) <= 200 or any(ord(c) < 32 for c in name):
        raise ValueError("Name must have 1–200 printable characters")
    return name


def add_rule_args(parser):
    for flag in ("topic", "place", "organization", "phrase", "official-source", "official-phrase"):
        parser.add_argument("--" + flag, action="append", type=int if flag == "official-source" else str)
    parser.add_argument("--mode", choices=["any", "all"])
    for flag in ("min-reports", "min-publishers", "window-hours", "baseline-windows", "min-baseline-active", "cooldown-hours"):
        parser.add_argument("--" + flag, type=int)
    parser.add_argument("--multiplier", type=float)
    parser.add_argument("--rules-file", type=Path, help="JSON rule object; replaces all rules")


def rules_from_args(args, existing=None):
    plural = {"topic": "topics", "place": "places", "organization": "organizations", "phrase": "phrases",
              "official_source": "official_sources", "official_phrase": "official_phrases"}
    changes = {plural.get(k, k): v for k, v in vars(args).items()
               if v is not None and (k in plural or k in Rules.model_fields)}
    if args.rules_file:
        if changes:
            raise ValueError("Use either --rules-file or rule flags, not both")
        if args.rules_file.stat().st_size > 65536:
            raise ValueError("Rule file is too large")
        return Rules.model_validate_json(args.rules_file.read_text(encoding="utf-8"))
    return Rules.model_validate({**(existing or {}), **changes})


def get_row(session, model, id):
    row = session.get(model, id)
    if row is None:
        raise ValueError("Record does not exist")
    return row


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    run = commands.add_parser("run")
    run.add_argument("--batch-size", type=int, default=500)
    run.add_argument("--drain", action="store_true", help="Continue until article backlog is empty")
    run.add_argument("--max-watchlists", type=int, default=20)
    commands.add_parser("list")
    add = commands.add_parser("add")
    add.add_argument("name")
    add_rule_args(add)
    edit = commands.add_parser("edit")
    edit.add_argument("id", type=int)
    edit.add_argument("--name")
    add_rule_args(edit)
    for cmd in ("enable", "disable", "ack"):
        commands.add_parser(cmd).add_argument("id", type=int)
    args = parser.parse_args(argv)
    try:
        with SessionLocal() as session:
            session.info["actor"] = "trusted-monitor-cli"
            if args.command == "run":
                while True:
                    result = run_analysis(session, batch_size=args.batch_size, max_watchlists=args.max_watchlists)
                    print(json.dumps(result))
                    if not args.drain or result["remaining"] == 0:
                        break
                return 0
            if args.command == "list":
                print(json.dumps([{"id": w.id, "name": w.name, "enabled": w.enabled, "rules": w.rules,
                                   "revision": w.revision, "assessment": w.assessment}
                                  for w in session.scalars(select(Watchlist).order_by(Watchlist.id))]))
                return 0
            now = datetime.now(timezone.utc)
            lock_analysis(session, now)
            if args.command == "add":
                rule = rules_from_args(args)
                validate_selected_sources(session, rule)
                row = Watchlist(name=clean_name(args.name), rules=rule.model_dump())
                session.add(row)
            elif args.command == "ack":
                row = get_row(session, Alert, args.id)
                row.acknowledged_at = row.acknowledged_at or now
            else:
                row = get_row(session, Watchlist, args.id)
                if args.command == "edit":
                    rule = rules_from_args(args, row.rules)
                    validate_selected_sources(session, rule)
                    name = clean_name(args.name) if args.name is not None else row.name
                    if name != row.name or rule.model_dump() != row.rules:
                        row.name, row.rules = name, rule.model_dump()
                        row.revision += 1
                        row.assessment, row.last_evaluated_at = None, None
                        row.burst_active = False
                        row.updated_at = now
                else:
                    enabled = args.command == "enable"
                    if row.enabled != enabled:
                        row.enabled = enabled
                        row.updated_at = now
                        row.assessment, row.last_evaluated_at = None, None
            session.flush()
            result = {"id": row.id, "command": args.command}
            session.commit()
            print(json.dumps(result))
        return 0
    except (ValueError, OSError, IntegrityError) as exc:
        parser.error("Duplicate record or invalid data" if isinstance(exc, IntegrityError) else str(exc))


if __name__ == "__main__":
    raise SystemExit(main())
