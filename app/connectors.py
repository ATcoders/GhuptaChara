"""Explicitly reviewed public connector adapters; no linked article scraping."""
from datetime import datetime, timezone
import json
import re
from html.parser import HTMLParser
from urllib.parse import parse_qs, urlencode, urljoin, urlsplit

GDELT_ENDPOINT = "https://api.gdeltproject.org/api/v2/doc/doc"
YOUTUBE_ENDPOINT = "https://www.googleapis.com/youtube/v3/search"
GDELT_LIMIT = 50
PAGE_LIMIT = 250


def gdelt_url(query):
    query = " ".join(query.split())
    # Literal topic searches, not arbitrary GDELT query/operator injection.
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9 ,.-]{1,119}", query):
        raise ValueError("Use a 2–120 character English topic or phrase")
    return GDELT_ENDPOINT + "?" + urlencode({
        "query": f'"{query}" sourcelang:english', "mode": "ArtList", "format": "json",
        "maxrecords": GDELT_LIMIT, "timespan": "24h", "sort": "DateDesc",
    })


def validate_gdelt_url(url):
    parts = urlsplit(url)
    query = parse_qs(parts.query)
    term = query.get("query", [""])[0]
    match = re.fullmatch(r'"(.+)" sourcelang:english', term)
    if not match or gdelt_url(match[1]) != url:
        raise ValueError("GDELT source must use the reviewed fixed API endpoint")


def read_json(payload):
    from app.collector import MAX_FEED_BYTES
    if len(payload) > MAX_FEED_BYTES:
        raise ValueError("Connector response exceeds size limit")
    value = json.loads(payload)
    if not isinstance(value, dict):
        raise TypeError("Expected an object from the official API")
    return value


def parse_gdelt(payload):
    from app.collector import canonical_article_url, clean_excerpt
    body = read_json(payload)
    entries = body.get("articles")
    if not isinstance(entries, list):
        raise TypeError("GDELT article list missing")
    records = []
    for item in entries[:GDELT_LIMIT]:
        if not isinstance(item, dict) or str(item.get("language", "")).casefold() != "english":
            continue
        raw = item.get("url")
        title = item.get("title")
        if not isinstance(raw, str) or not isinstance(title, str):
            continue
        url = canonical_article_url(raw)
        title = clean_excerpt(title)[:1000]
        if not url or not title:
            continue
        discovered = None
        try:
            discovered = datetime.strptime(item.get("seendate", ""), "%Y%m%dT%H%M%SZ").replace(tzinfo=timezone.utc)
        except (ValueError, TypeError):
            pass
        records.append({"title": title, "url": url, "original_url": raw, "summary": "",
                        "published_at": None, "discovered_at": discovered})
    return records, len(entries) - len(records)


def page_origin(url):
    parts = urlsplit(url)
    # Restrict watched index URLs to unambiguous, reviewed HTTPS paths.
    if (parts.scheme != "https" or not parts.hostname or parts.username is not None or parts.password is not None
            or parts.port not in (None, 443) or parts.query or parts.fragment or "//" in parts.path
            or not re.fullmatch(r"/[A-Za-z0-9/._~-]*", parts.path or "/")
            or any(segment in {".", ".."} for segment in parts.path.split("/"))):
        raise ValueError("Use a final HTTPS official index URL with a simple path and no query")
    return f"https://{parts.netloc.lower()}"


def rule_matches(value, path):
    anchored = value.endswith("$")
    pattern = value[:-1] if anchored else value
    parts = pattern.split("*")
    if not path.startswith(parts[0]):
        return False
    if len(parts) == 1:
        return path == parts[0] if anchored else True
    position = len(parts[0])
    for part in parts[1:-1]:
        index = path.find(part, position)
        if index < 0:
            return False
        position = index + len(part)
    last = parts[-1]
    if anchored:
        return path.endswith(last) and len(path) - len(last) >= position
    return path.find(last, position) >= 0


def robots_permission(payload, url):
    """Return minimum crawl delay. Ambiguity, missing rules and unsupported directives fail closed."""
    if len(payload) > 512_000:
        raise PermissionError("robots.txt exceeds supported size")
    try:
        content = payload.decode("utf-8-sig", errors="strict")
    except UnicodeError:
        raise PermissionError("Unreadable robots.txt") from None
    groups = []
    agents, rules = [], []
    for line in content.splitlines():
        line = line.split("#", 1)[0].strip()
        if not line:
            continue
        if ":" not in line:
            raise PermissionError("Unrecognized robots.txt syntax")
        raw_key, value = line.split(":", 1)
        key, value = raw_key.strip().lower(), value.strip()
        if key == "user-agent":
            if rules:
                groups.append((agents, rules))
                agents, rules = [], []
            agents.append(value.lower())
        elif key in {"allow", "disallow", "crawl-delay", "request-rate"}:
            if not agents:
                raise PermissionError("robots.txt rule without user-agent")
            rules.append((key, value))
    if agents:
        groups.append((agents, rules))
    selected = [r for a, r in groups if "ghuptachara" in a]
    if not selected:
        selected = [r for a, r in groups if "*" in a]
    if not selected:
        raise PermissionError("No applicable robots.txt group")
    path = urlsplit(url).path or "/"
    matches = []
    delay = 0.0
    for group in selected:
        for key, value in group:
            if key == "request-rate":
                raise PermissionError("Unsupported robots request-rate; collection not attempted")
            if key == "crawl-delay":
                try:
                    d = float(value)
                except ValueError:
                    raise PermissionError("Invalid crawl-delay") from None
                if not 0 <= d <= 15:
                    raise PermissionError("Crawl-delay exceeds supported synchronous collector limit")
                delay = max(delay, d)
            elif value:
                if not value.startswith("/") or "%" in value or not value.isascii():
                    raise PermissionError("Unsupported encoded/ambiguous robots path")
                if len(value) > 500:
                    raise PermissionError("robots rule exceeds supported length")
                if rule_matches(value, path):
                    matches.append((len(value.rstrip("$").replace("*", "")), key == "allow"))
    if matches and not max(matches)[1]:
        raise PermissionError("robots.txt disallows the watched path")
    return delay


class NoticeIndex(HTMLParser):
    """Extract visible anchor titles only from a declared main landmark."""
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.main = False
        self.seen_main = False
        self.hidden = []
        self.href = None
        self.parts = []
        self.links = []
        self.total = 0

    def handle_starttag(self, tag, attrs):
        values = dict(attrs)
        if tag == "main":
            self.main = self.seen_main = True
        if tag in {"script", "style", "template", "noscript", "nav", "footer", "header", "aside"}:
            self.hidden.append(tag)
        if self.main and not self.hidden and tag == "a":
            self.href = values.get("href")
            self.parts = []

    def handle_endtag(self, tag):
        if tag in self.hidden:
            self.hidden.remove(tag)
        if tag == "a" and self.href is not None:
            self.total += 1
            if len(self.links) < PAGE_LIMIT:
                self.links.append((self.href, " ".join(" ".join(self.parts).split())))
            self.href = None
            self.parts = []
        if tag == "main":
            self.main = False
            self.href = None

    def handle_data(self, data):
        if self.main and not self.hidden and self.href is not None:
            self.parts.append(data)


def parse_page(payload, url):
    from app.collector import MAX_FEED_BYTES, canonical_article_url
    from hashlib import sha256
    if len(payload) > MAX_FEED_BYTES:
        raise ValueError("Index response exceeds size limit")
    page_origin(url)
    parser = NoticeIndex()
    parser.feed(payload.decode("utf-8", errors="strict"))
    parser.close()
    if not parser.seen_main:
        raise ValueError("Official index requires a visible main landmark")
    records = {}
    for link, title in parser.links:
        raw = urljoin(url, link)
        canonical = canonical_article_url(raw)
        if not canonical or not title or canonical == canonical_article_url(url):
            continue
        # Same-origin HTTPS links only, never request target pages.
        target = urlsplit(canonical)
        if target.scheme != "https" or target.netloc.lower() != urlsplit(url).netloc.lower():
            continue
        records.setdefault(canonical, {"title": title[:1000], "url": canonical, "original_url": raw[:2048],
                                       "summary": "", "published_at": None})
    if not records:
        raise ValueError("No valid same-origin main notice links; review index")
    fingerprint = sha256(json.dumps(sorted((u, r["title"]) for u, r in records.items()),
                                   ensure_ascii=False).encode()).hexdigest()
    return list(records.values()), parser.total - len(records), fingerprint


def youtube_url(channel, query="", limit=10):
    if not re.fullmatch(r"UC[A-Za-z0-9_-]{22}", channel):
        raise ValueError("Use a public institutional YouTube channel ID (UC...)")
    if not 1 <= limit <= 25 or len(query) > 120 or any(ord(c) < 32 for c in query):
        raise ValueError("Limit 1–25, query at most 120 printable characters")
    return YOUTUBE_ENDPOINT + "?" + urlencode({
        "part": "snippet", "channelId": channel, "type": "video", "order": "date",
        "maxResults": limit, "relevanceLanguage": "en", "q": query,
    })


def parse_youtube(payload, channel):
    from app.collector import clean_excerpt, publication_time
    items = read_json(payload).get("items")
    if not isinstance(items, list):
        raise TypeError("YouTube video list missing")
    result = []
    for item in items[:25]:
        if not isinstance(item, dict):
            continue
        snippet, identity = item.get("snippet"), item.get("id")
        if not isinstance(snippet, dict) or not isinstance(identity, dict):
            continue
        ident = identity.get("videoId")
        title = snippet.get("title")
        if (snippet.get("channelId") != channel or not isinstance(ident, str)
                or not re.fullmatch(r"[A-Za-z0-9_-]{11}", ident) or not isinstance(title, str)):
            continue
        stamp = publication_time(snippet["publishedAt"]) if isinstance(snippet.get("publishedAt"), str) else None
        result.append({"title": clean_excerpt(title)[:1000], "url": "https://www.youtube.com/watch?v=" + ident,
                       "published_at": stamp.isoformat() if stamp else None, "channel_id": channel})
    return result
