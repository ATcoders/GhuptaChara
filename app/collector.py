"""Manual RSS/Atom collection with provenance and duplicate prevention."""
from __future__ import annotations

import ipaddress
import socket
from datetime import datetime, timezone
from urllib.parse import urlsplit
from xml.etree import ElementTree as ET

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Article, CollectionRun, Source

MAX_FEED_BYTES = 2_000_000
MAX_ENTRIES = 250
USER_AGENT = "GhuptaChara/0.1 (public RSS reader)"

def validate_public_url(url: str) -> str:
    parts = urlsplit(url)
    if parts.scheme not in ("https", "http") or not parts.hostname or parts.username or parts.password:
        raise ValueError("A public HTTP(S) URL is required")
    if parts.port not in (None, 80, 443):
        raise ValueError("Nonstandard ports are not permitted")
    host = parts.hostname.rstrip(".").lower()
    if host in ("localhost",) or host.endswith((".localhost", ".local", ".internal")):
        raise ValueError("Private host is not permitted")
    try:
        addresses = [ipaddress.ip_address(host)]
    except ValueError:
        addresses = [ipaddress.ip_address(result[4][0]) for result in socket.getaddrinfo(host, None, type=socket.SOCK_STREAM)]
    if not addresses or any(not addr.is_global for addr in addresses):
        raise ValueError("Only public network destinations are permitted")
    return url

def fetch_feed(url: str) -> bytes:
    validate_public_url(url)
    # Redirects disabled: never follow a redirect to an internal host.
    with httpx.Client(timeout=15, follow_redirects=False, trust_env=False, headers={"User-Agent": USER_AGENT}) as client:
        with client.stream("GET", url) as response:
            response.raise_for_status()
            if 300 <= response.status_code < 400:
                raise ValueError("Feed redirects are disabled")
            data = bytearray()
            for chunk in response.iter_bytes():
                data.extend(chunk)
                if len(data) > MAX_FEED_BYTES:
                    raise ValueError("Feed exceeds maximum size")
            return bytes(data)

def _tag_name(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]

def _child_text(element: ET.Element, name: str) -> str:
    for child in element:
        if _tag_name(child.tag) == name:
            return (child.text or "").strip()
    return ""

def parse_feed(payload: bytes) -> list[dict[str, str]]:
    if len(payload) > MAX_FEED_BYTES or b"\x00" in payload or b"<!DOCTYPE" in payload.upper() or b"<!ENTITY" in payload.upper():
        raise ValueError("Unsupported or unsafe XML")
    root = ET.fromstring(payload)
    kind = _tag_name(root.tag)
    if kind == "rss":
        channel = next((e for e in root if _tag_name(e.tag) == "channel"), None)
        if channel is None:
            raise ValueError("RSS channel missing")
        entries = [e for e in channel if _tag_name(e.tag) == "item"]
    elif kind == "feed":
        entries = [e for e in root if _tag_name(e.tag) == "entry"]
    else:
        raise ValueError("Expected RSS or Atom feed")
    output = []
    for entry in entries[:MAX_ENTRIES]:
        title = _child_text(entry, "title")[:1000]
        link = _child_text(entry, "link")
        if kind == "feed":
            for child in entry:
                if _tag_name(child.tag) == "link" and child.attrib.get("rel", "alternate") == "alternate":
                    link = child.attrib.get("href", "")
                    break
        if not title or not link:
            continue
        parts = urlsplit(link)
        if parts.scheme not in ("https", "http") or not parts.hostname:
            continue
        output.append({"title": title, "url": link[:2048], "summary": _child_text(entry, "description")[:10000] or _child_text(entry, "summary")[:10000]})
    return output

def collect_source(session: Session, source: Source, *, payload: bytes | None = None) -> CollectionRun:
    run = CollectionRun(started_at=datetime.now(timezone.utc), status="running", found_count=0, inserted_count=0, error_count=0)
    session.add(run)
    session.flush()
    try:
        records = parse_feed(payload if payload is not None else fetch_feed(source.url))
        run.found_count = len(records)
        for item in records:
            existing = session.scalar(select(Article.id).where(Article.canonical_url == item["url"]))
            if existing is not None:
                continue
            session.add(Article(source_id=source.id, title=item["title"], canonical_url=item["url"], summary=item["summary"], collected_at=datetime.now(timezone.utc)))
            session.flush()
            run.inserted_count += 1
        run.status = "completed"
    except Exception:
        session.rollback()
        run = CollectionRun(started_at=datetime.now(timezone.utc), status="failed", found_count=0, inserted_count=0, error_count=1, finished_at=datetime.now(timezone.utc))
        session.add(run)
        session.commit()
        raise
    run.finished_at = datetime.now(timezone.utc)
    session.commit()
    return run
