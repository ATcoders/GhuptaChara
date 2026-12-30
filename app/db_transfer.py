"""Offline copy from a migrated SQLite backup to an empty PostgreSQL database."""
import argparse
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import func, select, text
from sqlalchemy.engine import URL

from app.config import settings
from app.db import Base, make_engine
from app import models

VERSION = "0008"


def copy_database(source, target):
    if source.dialect.name != "sqlite" or target.dialect.name != "postgresql":
        raise ValueError("Transfer requires SQLite source and PostgreSQL target")
    totals = {}
    with source.connect() as old, target.begin() as new:
        for conn in (old, new):
            if conn.scalar(text("SELECT version_num FROM alembic_version")) != VERSION:
                raise ValueError("Migrate both the SQLite backup and PostgreSQL target to 0008 first")
        if old.scalar(select(func.count()).select_from(models.CollectionRun).where(models.CollectionRun.status == "running")):
            raise ValueError("Resolve running collection jobs before offline transfer")
        if old.scalar(select(func.count()).select_from(models.Source).where(models.Source.lease_token.is_not(None))):
            raise ValueError("Resolve outstanding source leases before transfer")
        for table in Base.metadata.sorted_tables:
            if new.scalar(select(func.count()).select_from(table)):
                raise ValueError("PostgreSQL target must be completely empty")
        # Caller must stop application and workers; the source is never modified.
        for table in Base.metadata.sorted_tables:
            n = 0
            rows = old.execute(select(table)).mappings()
            for batch in rows.partitions(1000):
                values = [{k: v.replace(tzinfo=timezone.utc) if isinstance(v, datetime) and v.tzinfo is None else v
                           for k, v in row.items()} for row in batch]
                new.execute(table.insert(), values)
                n += len(values)
            if new.scalar(select(func.count()).select_from(table)) != n:
                raise RuntimeError("Row-count verification failed")
            totals[table.name] = n
            if "id" in table.c and n:
                # PostgreSQL serial sequences must follow preserved explicit IDs.
                max_id = new.scalar(select(func.max(table.c.id)))
                new.execute(text("SELECT setval(pg_get_serial_sequence(:table, 'id'), :maximum, true)"),
                            {"table": table.name, "maximum": max_id})
    return totals


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("sqlite_backup")
    args = parser.parse_args()
    path = Path(args.sqlite_backup).resolve()
    if not path.is_file():
        parser.error("SQLite backup not found")
    source = make_engine(URL.create("sqlite", database=str(path)).render_as_string(hide_password=False))
    target = make_engine(settings.database_url)
    try:
        counts = copy_database(source, target)
        for table, count in counts.items():
            print(f"{table}: {count} copied")
    except Exception as exc:
        print(f"Transfer refused or rolled back ({type(exc).__name__})")
        if isinstance(exc, ValueError):
            print(str(exc))
        return 1
    finally:
        source.dispose()
        target.dispose()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
