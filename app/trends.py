"""Explainable daily article-volume trends; not population opinion."""
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta, timezone

def daily_topic_counts(records: list[dict]) -> dict[str, dict[str, int]]:
    """Each record has timestamp and topics. Count one article per topic per day."""
    buckets: dict[str, Counter] = defaultdict(Counter)
    for record in records:
        timestamp = record["timestamp"]
        if isinstance(timestamp, str):
            timestamp = datetime.fromisoformat(timestamp.replace("Z", "+00:00"))
        if timestamp.tzinfo is None:
            raise ValueError("Timezone-aware timestamps required")
        day = timestamp.astimezone(timezone.utc).date().isoformat()
        for topic in set(record["topics"]):
            buckets[topic][day] += 1
    return {topic: dict(sorted(counts.items())) for topic, counts in sorted(buckets.items())}

def compare_windows(records: list[dict], as_of: date, window_days: int = 7) -> dict:
    """Compare consecutive nonoverlapping UTC windows with zero-safe rates."""
    if window_days < 1 or window_days > 365:
        raise ValueError("window_days must be 1..365")
    current_start = as_of - timedelta(days=window_days - 1)
    previous_start = current_start - timedelta(days=window_days)
    current, previous = Counter(), Counter()
    for record in records:
        stamp = record["timestamp"]
        if isinstance(stamp, str):
            stamp = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
        if stamp.tzinfo is None:
            raise ValueError("Timezone-aware timestamps required")
        day = stamp.astimezone(timezone.utc).date()
        bucket = current if current_start <= day <= as_of else previous if previous_start <= day < current_start else None
        if bucket is not None:
            for topic in set(record["topics"]):
                bucket[topic] += 1
    result = {}
    for topic in sorted(set(current) | set(previous)):
        before, after = previous[topic], current[topic]
        result[topic] = {
            "previous": before,
            "current": after,
            "absolute_change": after - before,
            "percent_change": round((after - before) / before * 100, 2) if before else None,
            "new_in_window": before == 0 and after > 0,
        }
    return {
        "as_of": as_of.isoformat(),
        "window_days": window_days,
        "topics": result,
        "interpretation": "Changes reflect collected article volume, not public sentiment or event probability",
    }
