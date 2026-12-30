"""Manual RSS/Atom collection with provenance and duplicate prevention."""
from __future__ import annotations

import ipaddress
import socket
import ssl
import http.client
import threading
from queue import Queue, Empty
from time import monotonic
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser
from urllib.parse import parse_qsl, urlencode, urlunsplit
from urllib.parse import urlsplit, urljoin
from xml.etree import ElementTree as ET

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.matching import matching_key
from app.models import Article, CollectionRun, Source

MAX_FEED_BYTES = 2_000_000
MAX_ENTRIES = 250
TOTAL_TIMEOUT = 30
OPERATION_TIMEOUT = 10
MAX_REDIRECTS = 3
_FETCH_SLOTS = threading.BoundedSemaphore(8)
USER_AGENT = "GhuptaChara/0.3 (public RSS reader)"

def resolve_public_url(url: str):
    """Resolve once; all answers must be globally routable."""
    if len(url) > 2048 or any(ord(c) <= 32 for c in url):
        raise ValueError("Invalid feed URL")
    parts = urlsplit(url)
    if parts.scheme not in ("https", "http") or not parts.hostname or parts.username or parts.password:
        raise ValueError("A public HTTP(S) URL is required")
    port = parts.port or (443 if parts.scheme == "https" else 80)
    if port != (443 if parts.scheme == "https" else 80):
        raise ValueError("Nonstandard port is not permitted")
    host = parts.hostname.rstrip(".").lower()
    if host == "localhost" or host.endswith((".localhost", ".local", ".internal")):
        raise ValueError("Private host is not permitted")
    try:
        addresses = [ipaddress.ip_address(host)]
    except ValueError:
        addresses = [ipaddress.ip_address(result[4][0]) for result in socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)]
    if not addresses or any(not addr.is_global or addr.is_multicast for addr in addresses):
        raise ValueError("Only public network destinations are permitted")
    return parts, host.encode("idna").decode("ascii"), port, sorted(set(addresses), key=lambda a: a.version)


def validate_public_url(url: str, *, resolved=False):
    result = resolve_public_url(url)
    return result if resolved else url


class FeedHTTPError(RuntimeError):
    def __init__(self, status):
        self.status = status
        super().__init__(f"Feed returned HTTP {status}")


def pinned_connection(host, port, address, secure, timeout):
    """Use the validated numeric address, not a second hostname resolution.

    For TLS, certificate verification and SNI still use the original hostname.
    """
    # http.client uses the hostname for Host and TLS. Its socket factory is
    # replaced for this instance only with a numeric-address socket factory.
    cls = http.client.HTTPSConnection if secure else http.client.HTTPConnection
    kwargs = {"context": ssl.create_default_context()} if secure else {}
    conn = cls(host, port=port, timeout=timeout, **kwargs)
    def connect_numeric(_target, timeout=None, source_address=None):
        family = socket.AF_INET6 if address.version == 6 else socket.AF_INET
        sock = socket.socket(family, socket.SOCK_STREAM)
        try:
            sock.settimeout(timeout)
            if source_address:
                raise ValueError("Unexpected source address")
            sock.connect((str(address), port))
            return sock
        except BaseException:
            sock.close()
            raise
    conn._create_connection = connect_numeric
    return conn


def fetch_feed(url: str) -> bytes:
    """A wall-clock deadline covering DNS, TLS, headers, redirects and body.

    Bound outstanding workers even when the OS resolver cannot be cancelled.
    A timed-out worker never writes to the database or starts another request.
    """
    deadline = monotonic() + TOTAL_TIMEOUT
    if not _FETCH_SLOTS.acquire(blocking=False):
        raise RuntimeError("Feed download capacity exceeded")
    cancelled = threading.Event()
    results = Queue(maxsize=1)
    active = []
    lock = threading.Lock()

    def check():
        remaining = deadline - monotonic()
        if cancelled.is_set() or remaining <= 0:
            raise TimeoutError("Feed response deadline exceeded")
        return min(OPERATION_TIMEOUT, remaining)

    def download():
        visited = set()
        current = url
        for hop in range(MAX_REDIRECTS + 1):
            check()
            if len(current) > 2048 or any(ord(c) <= 32 for c in current):
                raise ValueError("Invalid feed URL")
            current = urlsplit(current)._replace(fragment="").geturl()
            if current in visited:
                raise ValueError("Feed redirect loop")
            visited.add(current)
            parts, host, port, addresses = validate_public_url(current, resolved=True)
            check()
            path = (parts.path or "/") + ("?" + parts.query if parts.query else "")
            redirect = None
            for index, address in enumerate(addresses[:3]):
                conn = pinned_connection(host, port, address, parts.scheme == "https", check())
                sock = None
                response = None
                try:
                    try:
                        conn.connect()
                    except OSError:
                        if index == min(3, len(addresses)) - 1:
                            raise
                        continue
                    sock = getattr(conn, "sock", None)
                    with lock:
                        if sock is not None:
                            active.append(sock)
                        check()
                    conn.request("GET", path, headers={"User-Agent": USER_AGENT,
                                 "Accept": "application/rss+xml, application/atom+xml, text/xml, */*",
                                 "Accept-Encoding": "identity", "Connection": "close"})
                    response = conn.getresponse()
                    check()
                    if response.status in {301, 302, 303, 307, 308}:
                        location = response.getheader("Location")
                        if not location:
                            raise FeedHTTPError(response.status)
                        if hop == MAX_REDIRECTS:
                            raise ValueError("Feed redirect limit exceeded")
                        if len(location) > 2048 or any(ord(c) <= 32 for c in location):
                            raise ValueError("Invalid feed redirect URL")
                        redirect = urljoin(current, location)
                        if parts.scheme == "https" and urlsplit(redirect).scheme != "https":
                            raise ValueError("HTTPS downgrade not permitted")
                        break
                    if not 200 <= response.status < 300:
                        raise FeedHTTPError(response.status)
                    if response.getheader("Content-Encoding", "identity").lower() != "identity":
                        raise ValueError("Compressed response not accepted; use a publisher feed supporting identity encoding")
                    length = response.getheader("Content-Length")
                    if length and int(length) > MAX_FEED_BYTES:
                        raise ValueError("Feed exceeds maximum size")
                    data = bytearray()
                    while True:
                        check()
                        chunk = response.read1(32768)
                        if not chunk:
                            check()
                            return bytes(data)
                        data.extend(chunk)
                        if len(data) > MAX_FEED_BYTES:
                            raise ValueError("Feed exceeds maximum size")
                finally:
                    if response is not None and hasattr(response, "close"):
                        response.close()
                    conn.close()
                    with lock:
                        if sock in active:
                            active.remove(sock)
            if redirect is None:
                raise RuntimeError("No reachable validated feed address")
            current = redirect
        raise ValueError("Feed redirect limit exceeded")

    def worker():
        try:
            results.put((True, download()))
        except BaseException as exc:
            results.put((False, exc))
        finally:
            _FETCH_SLOTS.release()

    threading.Thread(target=worker, daemon=True, name="feed-download").start()
    try:
        ok, result = results.get(timeout=max(0, deadline - monotonic()))
    except Empty:
        cancelled.set()
        with lock:
            for sock in active:
                try:
                    sock.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass
        raise TimeoutError("Feed response deadline exceeded") from None
    if not ok:
        raise result
    return result


def _tag_name(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]

def _child_text(element: ET.Element, name: str) -> str:
    for child in element:
        if _tag_name(child.tag) == name:
            return (child.text or "").strip()
    return ""

class _ExcerptParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.hidden = 0

    def handle_starttag(self, tag, attrs):
        if tag in {"script", "style"}:
            self.hidden += 1
        elif not self.hidden and tag in {"p", "br", "div", "li"}:
            self.parts.append(" ")

    def handle_endtag(self, tag):
        if tag in {"script", "style"}:
            self.hidden = max(0, self.hidden - 1)
        elif not self.hidden and tag in {"p", "div", "li"}:
            self.parts.append(" ")

    def handle_data(self, data):
        if not self.hidden:
            self.parts.append(data)


def clean_excerpt(value: str) -> str:
    parser = _ExcerptParser()
    parser.feed(value)
    parser.close()
    return " ".join("".join(parser.parts).split())


def publication_time(value: str) -> datetime | None:
    if not value:
        return None
    for parse in (datetime.fromisoformat, parsedate_to_datetime):
        try:
            timestamp = parse(value)
            if timestamp.tzinfo is not None and timestamp.utcoffset() is not None:
                return timestamp.astimezone(timezone.utc)
        except (ValueError, TypeError, OverflowError):
            continue
    return None  # Do not fabricate publication time or assume an unknown zone.


def canonical_article_url(value: str) -> str | None:
    if len(value) > 2048 or any(ord(c) < 32 for c in value):
        return None
    try:
        parts = urlsplit(value)
        if (parts.scheme not in {"http", "https"} or not parts.hostname
                or parts.username or parts.password or parts.port not in {None, 80, 443}):
            return None
        host = parts.hostname.rstrip(".").lower()
        if host == "localhost" or host.endswith((".local", ".localhost", ".internal")):
            return None
        try:
            if not ipaddress.ip_address(host).is_global:
                return None
        except ValueError:
            pass
        # Preserve order and duplicates; remove only clearly identified tracking keys.
        pairs = parse_qsl(parts.query, keep_blank_values=True)
        kept = [(key, val) for key, val in pairs
                if not key.lower().startswith("utm_") and key.lower() not in {"fbclid", "gclid"}]
        query = parts.query if len(kept) == len(pairs) else urlencode(kept)
        return urlunsplit((parts.scheme, parts.netloc.lower(), parts.path or "/", query, ""))
    except ValueError:
        return None


def parse_feed_with_stats(payload: bytes) -> tuple[list[dict], int]:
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
    elif root.tag == "{http://www.w3.org/1999/02/22-rdf-syntax-ns#}RDF":
        entries = [e for e in root if e.tag == "{http://purl.org/rss/1.0/}item"]
    else:
        raise ValueError("Expected RSS, RDF or Atom feed")
    output = []
    for entry in entries[:MAX_ENTRIES]:
        title = clean_excerpt(_child_text(entry, "title"))[:1000]
        link = _child_text(entry, "link")
        if kind == "feed":
            for child in entry:
                if _tag_name(child.tag) == "link" and child.attrib.get("rel", "alternate") == "alternate":
                    link = child.attrib.get("href", "")
                    break
        if not title or not link:
            continue
        url = canonical_article_url(link)
        if not url:
            continue
        date_text = _child_text(entry, "published") if kind == "feed" else (
            _child_text(entry, "pubDate") or _child_text(entry, "date"))
        # Atom updated is not the publication timestamp.
        summary = clean_excerpt(_child_text(entry, "description") or _child_text(entry, "summary"))[:10000]
        output.append({"title": title, "url": url, "original_url": link, "summary": summary,
                       "published_at": publication_time(date_text)})
    return output, len(entries) - len(output)

def parse_feed(payload: bytes) -> list[dict]:
    return parse_feed_with_stats(payload)[0]

def collect_source(session: Session, source: Source, *, payload: bytes | None = None) -> CollectionRun:
    source_id, source_url = source.id, source.url
    publisher = (source.publisher or "").strip().casefold()
    started = datetime.now(timezone.utc)
    run = CollectionRun(source_id=source_id, started_at=started, status="running",
                        found_count=0, inserted_count=0, error_count=0)
    session.add(run)
    session.flush()
    run_id = run.id
    session.commit()
    try:
        records, skipped = parse_feed_with_stats(payload if payload is not None else fetch_feed(source_url))
        run = session.get(CollectionRun, run_id)
        run.found_count, run.skipped_count = len(records), skipped
        # Force a real write transaction before SQLite SAVEPOINTs.
        session.flush()
        for item in records:
            existing = session.scalar(select(Article).where(Article.canonical_url == item["url"]))
            if existing is None:
                candidates = session.scalars(select(Article).where(
                    Article.matching_key == matching_key(item["url"], item["title"]))).all()
                existing = next((row for row in candidates if row.source_id == source_id
                                 or (publisher and (row.source.publisher or "").strip().casefold() == publisher)), None)
            if existing is not None:
                if existing.published_at is None and item["published_at"] and existing.source_id == source_id:
                    existing.published_at = item["published_at"]
                if existing.original_url is None and existing.canonical_url == item["url"] and existing.source_id == source_id:
                    existing.original_url = item["original_url"]
                continue
            try:
                with session.begin_nested():
                    session.add(Article(source_id=source_id, title=item["title"],
                                        canonical_url=item["url"], original_url=item["original_url"], summary=item["summary"],
                                        published_at=item["published_at"], collected_at=started))
                    session.flush()
            except IntegrityError:
                if session.scalar(select(Article.id).where(Article.canonical_url == item["url"])) is None:
                    raise
            else:
                run.inserted_count += 1
        run.status = "completed"
        run.finished_at = datetime.now(timezone.utc)
        session.commit()
        return run
    except Exception as exc:
        session.rollback()
        run = session.get(CollectionRun, run_id)
        run.status = "failed"
        run.error_count = 1
        run.error_kind = f"HTTP_{exc.status}" if isinstance(exc, FeedHTTPError) else type(exc).__name__[:64]
        run.finished_at = datetime.now(timezone.utc)
        session.commit()
        raise
