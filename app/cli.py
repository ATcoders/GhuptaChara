"""Manual ingestion CLI. Only explicitly configured sources are fetched."""
import argparse

from sqlalchemy import select

from app.collector import collect_source, validate_public_url
from app.db import SessionLocal
from app.models import Source

def main():
    parser = argparse.ArgumentParser(description="GhuptaChara manual RSS collection")
    sub = parser.add_subparsers(dest="command", required=True)
    add = sub.add_parser("add-source")
    add.add_argument("name")
    add.add_argument("url")
    sub.add_parser("list-sources")
    collect = sub.add_parser("collect")
    collect.add_argument("--source-id", type=int)
    collect.add_argument("--approved-only", action="store_true")
    args = parser.parse_args()
    with SessionLocal() as session:
        if args.command == "add-source":
            validate_public_url(args.url)
            if session.scalar(select(Source).where(Source.url == args.url)):
                print("Source already registered")
                return 1
            if not args.name.strip() or len(args.name) > 200:
                print("Source name must contain 1–200 characters")
                return 1
            session.add(Source(name=args.name.strip(), url=args.url))
            session.commit()
            print("Source added")
        elif args.command == "list-sources":
            for source in session.scalars(select(Source).order_by(Source.id)):
                print(f"{source.id}: {source.name} - {source.url} [{source.review_status}]")
        else:
            query = select(Source).where(Source.review_status != "paused").order_by(Source.id)
            if args.approved_only:
                query = query.where(Source.review_status == "approved")
            if args.source_id is not None:
                query = query.where(Source.id == args.source_id)
            sources = session.scalars(query).all()
            if not sources:
                print("No matching sources configured")
                return 1
            failed = False
            for source in sources:
                try:
                    run = collect_source(session, source)
                    print(f"{source.name}: {run.inserted_count}/{run.found_count} new articles; {run.skipped_count} skipped")
                except Exception as exc:
                    print(f"{source.name}: FAILED ({type(exc).__name__})")
                    failed = True
            return int(failed)
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
