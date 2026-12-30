"""Opt-in public discovery connectors; YouTube is transient and never archived."""
import argparse
import json
import os

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.audit import record
from app.cli import name_value
from app.collector import canonical_article_url, fetch_feed, validate_public_url
from app.connectors import gdelt_url, page_origin, parse_youtube, youtube_url
from app.db import SessionLocal
from app.models import Source
from app.scheduling import defer_host, interval, now_utc, reserve_host


def register(session: Session, *, kind, name, url, publisher, permission_url, note, confirmed, seconds):
    if kind not in {"page", "gdelt"}:
        raise ValueError("Unknown discovery connector")
    if not (confirmed and canonical_article_url(permission_url) and note.strip() and len(note) <= 4000):
        raise ValueError("Review permitted use, publisher/API terms and attribution; confirm explicitly")
    if kind == "page":
        page_origin(url)
        publisher = name_value(publisher)
    else:
        from app.connectors import validate_gdelt_url
        validate_gdelt_url(url)
        publisher = None
    validate_public_url(url)
    if session.scalar(select(Source.id).where(Source.url == url)):
        raise ValueError("Source already registered")
    row = Source(name=name_value(name), url=url, connector_kind=kind, publisher=publisher,
                 source_kind="official" if kind == "page" else "other",
                 review_status="approved", permission_url=permission_url, permission_note=note.strip(),
                 reviewed_at=now_utc(), interval_seconds=interval(seconds), schedule_enabled=False)
    session.add(row)
    session.flush()
    record(session, "Source", row.id, "update", {"connector_kind": kind, "review_status": "approved",
            "permission_url": permission_url, "permission_note": note.strip(), "publisher": publisher})
    session.commit()
    return row.id


def youtube_preview(bind, *, channel, query, limit, confirmed, key):
    if not confirmed:
        raise ValueError("Confirm that this is a reviewed public institutional channel")
    if not key:
        raise ValueError("Set GC_YOUTUBE_API_KEY to an official YouTube Data API v3 key")
    url = youtube_url(channel, query, limit)
    response = fetch_feed(url, metadata=True, allow_redirects=False, youtube_key=key,
                          reserve=lambda host: reserve_host(bind, host),
                          on_retry=lambda host, until: defer_host(bind, host, until))
    return parse_youtube(response.payload, channel)[:limit]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    for kind in ("gdelt", "page"):
        p = sub.add_parser("add-" + kind)
        p.add_argument("name")
        p.add_argument("query" if kind == "gdelt" else "url")
        if kind == "page":
            p.add_argument("--publisher", required=True)
        p.add_argument("--permission-url", required=True)
        p.add_argument("--permission-note", required=True)
        p.add_argument("--confirm-permission", action="store_true")
        p.add_argument("--interval", type=int, default=3600)
    yt = sub.add_parser("youtube-preview")
    yt.add_argument("channel")
    yt.add_argument("--query", default="")
    yt.add_argument("--limit", type=int, default=10)
    yt.add_argument("--confirm-institutional-channel", action="store_true")
    args = parser.parse_args()
    with SessionLocal() as session:
        session.info["actor"] = "trusted-source-cli"
        try:
            if args.command == "youtube-preview":
                result = youtube_preview(session.get_bind(), channel=args.channel, query=args.query,
                                         limit=args.limit, confirmed=args.confirm_institutional_channel,
                                         key=os.environ.get("GC_YOUTUBE_API_KEY"))
                print(json.dumps({"purpose": "Transient preview only; do not archive, aggregate or infer sentiment.",
                                  "language": "English requested; language not verified", "videos": result},
                                 ensure_ascii=True, indent=2))
            else:
                kind = args.command.removeprefix("add-")
                sid = register(session, kind=kind, name=args.name,
                               url=gdelt_url(args.query) if kind == "gdelt" else args.url,
                               publisher=getattr(args, "publisher", None), permission_url=args.permission_url,
                               note=args.permission_note, confirmed=args.confirm_permission, seconds=args.interval)
                print(f"Discovery source {sid} registered; manual collection only until separately scheduled")
        except ValueError as exc:
            session.rollback()
            # Never print API payloads or credentials; URL errors are generic.
            if args.command == "youtube-preview":
                print("YouTube preview refused; check channel, API key, quota and permitted use")
            else:
                print(f"Operation refused: {exc}")
            return 1
        except Exception as exc:
            session.rollback()
            print(f"Operation failed ({type(exc).__name__})")
            return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
