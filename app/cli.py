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
    args = parser.parse_args()
    with SessionLocal() as session:
        if args.command == "add-source":
            validate_public_url(args.url)
            session.add(Source(name=args.name, url=args.url))
            session.commit()
            print("Source added")
        elif args.command == "list-sources":
            for source in session.scalars(select(Source).order_by(Source.id)):
                print(f"{source.id}: {source.name} - {source.url}")
        else:
            query = select(Source).order_by(Source.id)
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
                    print(f"{source.name}: {run.inserted_count}/{run.found_count} new articles")
                except Exception as exc:
                    print(f"{source.name}: FAILED ({type(exc).__name__})")
                    failed = True
            return int(failed)
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
