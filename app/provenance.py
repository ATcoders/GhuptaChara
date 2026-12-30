"""Stable stored-record content fingerprint, independent of analyst annotations."""
import json
from datetime import timezone
from hashlib import sha256


def content_hash(title, summary, canonical_url, original_url, published_at):
    date = None
    if published_at is not None:
        date = (published_at.replace(tzinfo=timezone.utc) if published_at.tzinfo is None
                else published_at.astimezone(timezone.utc)).isoformat()
    data = [title, summary, canonical_url, original_url, date]
    return sha256(json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()
