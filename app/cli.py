"""Trusted operator CLI: public feeds only, permission review before scheduling."""
import argparse
import json

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError

from app.brief import source_health
from app.audit import record
from app.collector import collect_source, validate_public_url, canonical_article_url
from app.db import SessionLocal
from app.models import Source, CollectionRun, Article
from app.source_catalog import catalog_status, seed_catalog
from app.scheduling import CollectionUnavailable, HostDeferred, interval, now_utc, recover_stale_runs


def name_value(value):
    value = value.strip()
    if not value or len(value) > 200:
        raise ValueError("Source name must contain 1–200 characters")
    return value


def mutate(session, source_id, values):
    filters = [Source.id == source_id, Source.lease_token.is_(None)]
    if "url" in values:
        filters.extend([~select(Article.id).where(Article.source_id == source_id).exists(),
                        ~select(CollectionRun.id).where(CollectionRun.source_id == source_id).exists()])
    result = session.execute(update(Source).where(*filters).values(**values))
    if result.rowcount != 1:
        session.rollback()
        raise CollectionUnavailable("Source missing or collection running; retry after it finishes")
    record(session, "Source", source_id, "update", {key: (value.isoformat() if hasattr(value, "isoformat") else value) for key, value in values.items() if key not in {"etag", "last_modified", "validator_url"}})
    session.commit()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    add = sub.add_parser("add-source")
    add.add_argument("name")
    add.add_argument("url")
    add.add_argument("--interval", type=int, default=1800)
    sub.add_parser("list-sources")
    sub.add_parser("seed-catalog", help="Register missing built-in feeds without approving or fetching them")
    sub.add_parser("catalog", help="Show built-in feed information and registration status")
    collect = sub.add_parser("collect")
    collect.add_argument("--source-id", type=int)
    collect.add_argument("--approved-only", action="store_true", help="Compatibility option: collection always requires approval")
    edit = sub.add_parser("edit-source")
    edit.add_argument("id", type=int)
    edit.add_argument("--name")
    edit.add_argument("--url")
    edit.add_argument("--interval", type=int)
    disable = sub.add_parser("disable-source")
    disable.add_argument("id", type=int)
    enable = sub.add_parser("enable-source")
    enable.add_argument("id", type=int)
    enable.add_argument("--schedule", action="store_true", help="Opt in to automatic collection")
    test = sub.add_parser("test-source")
    test.add_argument("id", type=int)
    review = sub.add_parser("review-source")
    review.add_argument("id", type=int)
    review.add_argument("--publisher", required=True)
    review.add_argument("--permission-url", required=True)
    review.add_argument("--permission-note", required=True)
    review.add_argument("--kind", choices=["news", "official", "research", "other"], default="news")
    review.add_argument("--confirm-permission", action="store_true")
    health = sub.add_parser("health")
    health.add_argument("--recover", action="store_true", help="Mark expired running jobs as failed")
    args = parser.parse_args()
    with SessionLocal() as session:
        session.info["actor"] = "trusted-source-cli"
        try:
            if args.command == "add-source":
                validate_public_url(args.url)
                if session.scalar(select(Source.id).where(Source.url == args.url)):
                    raise ValueError("Source already registered")
                session.add(Source(name=name_value(args.name), url=args.url, interval_seconds=interval(args.interval)))
                session.commit()
                print("Source added (manual only until explicitly scheduled)")
            elif args.command == "seed-catalog":
                result = seed_catalog(session)
                print(f"Source catalog: {result['added']} added, {result['already_registered']} already registered. Review permissions before collection.")
            elif args.command == "catalog":
                print(json.dumps(catalog_status(session), ensure_ascii=True, indent=2))
            elif args.command == "list-sources":
                for source in session.scalars(select(Source).order_by(Source.id)):
                    print(f"{source.id}: {source.name} - {source.url} [{source.review_status}] "
                          f"connector={source.connector_kind} enabled={source.enabled} scheduled={source.schedule_enabled} interval={source.interval_seconds}s")
            elif args.command == "health":
                recovered = recover_stale_runs(session) if args.recover else 0
                print(json.dumps({**source_health(session), "recovered": recovered}, ensure_ascii=True, indent=2))
            elif args.command == "collect":
                query = select(Source.id).where(Source.review_status == "approved", Source.enabled.is_(True)).order_by(Source.id)
                if args.source_id is not None:
                    query = query.where(Source.id == args.source_id)
                ids = list(session.scalars(query))
                session.commit()
                if not ids:
                    raise ValueError("No matching approved, enabled sources. Review source permissions first.")
                failed = False
                for sid in ids:
                    try:
                        source = session.get(Source, sid)
                        label = source.name
                        run = collect_source(session, source, approved_only=True)
                        print(f"{label}: {run.inserted_count}/{run.found_count} new records; {run.skipped_count} skipped; HTTP {run.http_status}")
                    except (CollectionUnavailable, HostDeferred):
                        print(f"Source {sid}: deferred (lease/cooldown)")
                        failed = True
                    except Exception as exc:
                        print(f"Source {sid}: FAILED ({type(exc).__name__})")
                        failed = True
                return int(failed)
            else:
                recover_stale_runs(session)
                source = session.get(Source, args.id)
                if source is None:
                    raise ValueError("Source not registered")
                if args.command == "disable-source":
                    mutate(session, source.id, {"enabled": False, "schedule_enabled": False, "next_run_at": None})
                    print("Source disabled; existing articles retained")
                elif args.command == "enable-source":
                    if args.schedule and (source.review_status != "approved" or not source.url.startswith("https://")
                                          or not source.permission_url or not source.permission_note):
                        raise ValueError("Record permission review for an HTTPS feed before enabling scheduling")
                    mutate(session, source.id, {"enabled": True, "schedule_enabled": args.schedule,
                                                "next_run_at": now_utc() if args.schedule else None})
                    print("Source enabled; " + ("scheduled" if args.schedule else "manual only"))
                elif args.command == "edit-source":
                    values = {}
                    if args.name is not None:
                        values["name"] = name_value(args.name)
                    if args.interval is not None:
                        values["interval_seconds"] = interval(args.interval)
                    if args.url is not None and args.url != source.url:
                        if source.connector_kind != "rss":
                            raise ValueError("Register a new discovery connector rather than changing its URL")
                        if (session.scalar(select(Article.id).where(Article.source_id == source.id).limit(1))
                                or session.scalar(select(CollectionRun.id).where(CollectionRun.source_id == source.id).limit(1))):
                            raise ValueError("Register a new source for a changed URL; preserve historical provenance")
                        validate_public_url(args.url)
                        values.update(url=args.url, review_status="unreviewed", reviewed_at=None,
                                      permission_url=None, permission_note=None, schedule_enabled=False, next_run_at=None,
                                      etag=None, last_modified=None, validator_url=None, publisher=None)
                    if not values:
                        raise ValueError("No changes requested")
                    mutate(session, source.id, values)
                    print("Source updated")
                elif args.command == "review-source":
                    if not (args.confirm_permission and source.url.startswith("https://")
                            and canonical_article_url(args.permission_url) and args.permission_note.strip()
                            and len(args.permission_note) <= 4000):
                        raise ValueError("Review requires explicit confirmation, HTTPS feed, public permission URL and notes")
                    mutate(session, source.id, {"publisher": None if source.connector_kind == "gdelt" else name_value(args.publisher),
                                               "source_kind": "official" if source.connector_kind == "page" else "other" if source.connector_kind == "gdelt" else args.kind,
                                               "permission_url": args.permission_url, "permission_note": args.permission_note.strip(),
                                               "review_status": "approved", "reviewed_at": now_utc()})
                    print("Permission review recorded; scheduling remains opt-in")
                elif args.command == "test-source":
                    run = collect_source(session, source, approved_only=True, probe=True)
                    print(f"Feed test: {run.found_count} valid, {run.skipped_count} skipped; no articles stored")
        except (ValueError, CollectionUnavailable, HostDeferred, IntegrityError) as exc:
            session.rollback()
            # Do not echo SQL errors containing secrets or URLs.
            print("Operation refused: " + (str(exc) if isinstance(exc, ValueError) else type(exc).__name__))
            return 1
        except Exception as exc:
            session.rollback()
            print(f"Operation failed ({type(exc).__name__})")
            return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
