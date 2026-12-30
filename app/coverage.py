"""Descriptive geography, intersections and publisher-balanced coverage.

Only explicit public article mentions; no location inference or personal profiling.
"""
from collections import Counter, defaultdict
from itertools import combinations
import re

# Explicit terms only. Ambiguous abbreviations and ordinary words are excluded.
ALIASES = {
    "India": ("india", "indian"), "Pakistan": ("pakistan", "pakistani"),
    "China": ("china", "chinese"), "Russia": ("russia", "russian"),
    "United States": ("united states", "u.s.", "u.s.a."),
    "United Kingdom": ("united kingdom", "britain", "british", "u.k."),
    "European Union": ("european union", "eu council", "european commission"),
    "Ukraine": ("ukraine", "ukrainian"), "Japan": ("japan", "japanese"),
    "South Korea": ("south korea", "south korean"), "North Korea": ("north korea", "north korean"),
    "Taiwan": ("taiwan", "taiwanese"), "Iran": ("iran", "iranian"),
    "Israel": ("israel", "israeli"), "Palestine": ("palestine", "palestinian"),
    "Gaza": ("gaza",), "Saudi Arabia": ("saudi arabia", "saudi arabian"),
    "Türkiye": ("turkey", "türkiye", "turkish"), "Syria": ("syria", "syrian"),
    "Iraq": ("iraq", "iraqi"), "Afghanistan": ("afghanistan", "afghan"),
    "Bangladesh": ("bangladesh", "bangladeshi"), "Sri Lanka": ("sri lanka", "sri lankan"),
    "Nepal": ("nepal", "nepali", "nepalese"), "Myanmar": ("myanmar", "burmese"),
    "Australia": ("australia", "australian"), "Canada": ("canada", "canadian"),
    "Brazil": ("brazil", "brazilian"), "Mexico": ("mexico", "mexican"),
    "France": ("france", "french"), "Germany": ("germany", "german"),
    "Italy": ("italy", "italian"), "Poland": ("poland", "polish"),
    "South Africa": ("south africa", "south african"), "Egypt": ("egypt", "egyptian"),
    "Sudan": ("sudan", "sudanese"), "Singapore": ("singapore", "singaporean"),
    "Indonesia": ("indonesia", "indonesian"), "Vietnam": ("vietnam", "vietnamese"),
    "Philippines": ("philippines", "philippine", "filipino"),
    "United Nations": ("united nations", "un security council"),
    "NATO": ("nato", "north atlantic treaty organization"),
}
# Avoid common-noun 'turkey' and adjective 'polish' false positives.
ALIASES["Türkiye"] = ("türkiye", "turkish", "republic of turkey")
ALIASES["Poland"] = ("poland",)
PATTERNS = {
    name: re.compile(r"(?<!\w)(?:" + "|".join(re.escape(alias) for alias in aliases) + r")(?!\w)", re.IGNORECASE)
    for name, aliases in ALIASES.items()
}


def mentions(title: str, excerpt: str) -> list[str]:
    # Don't create phrase matches across title/excerpt boundary.
    return sorted(name for name, pattern in PATTERNS.items() if pattern.search(title) or pattern.search(excerpt))


def evidence(item):
    return {k: item[k] for k in ("id", "title", "url", "source_name", "published_at")}


def publisher_key(item):
    name = (item.get("publisher") or "").strip()
    return ("publisher", name.casefold()) if name else ("unverified_feed", item["source_id"])


def publisher_balanced(before, after, topics):
    """Equal-weight within-group topic shares instead of pooled source volumes."""
    grouped = []
    for records in (before, after):
        groups = defaultdict(list)
        for item in records:
            groups[publisher_key(item)].append(item)
        grouped.append(groups)
    prior, current = grouped
    common = sorted(prior.keys() & current.keys(), key=str)
    # Require a minimum per group, not only a large pooled total.
    eligible = [key for key in common if min(len(prior[key]), len(current[key])) >= 3]
    before_total = sum(len(prior[key]) for key in eligible)
    after_total = sum(len(current[key]) for key in eligible)
    sufficient = len(eligible) >= 2 and min(before_total, after_total) >= 10
    for topic, entry in topics.items():
        prior_shares = [sum(topic in x["topics"] for x in prior[key]) / len(prior[key]) for key in eligible]
        current_shares = [sum(topic in x["topics"] for x in current[key]) / len(current[key]) for key in eligible]
        entry["publisher_balanced_change_pp"] = (
            round(100 * (sum(current_shares) - sum(prior_shares)) / len(eligible), 2) if sufficient else None
        )
    return {
        "status": "descriptive" if sufficient else "insufficient_data",
        "eligible_groups": len(eligible), "common_groups": len(common),
        "unverified_feed_groups": sum(key[0] == "unverified_feed" for key in eligible),
        "previous_articles": before_total, "current_articles": after_total,
        "method": "Equal-weight mean of within-group topic-share changes. Operator-assigned publishers are grouped; unknown publishers remain separate unverified feeds. At least 3 articles per group per period, 2 groups and 10 total articles per period. Not a significance test.",
    }


def coverage_explorer(before, after):
    sides = [Counter(m for x in side for m in x["mentions"]) for side in (before, after)]
    counts = []
    for name in sorted(sides[0].keys() | sides[1].keys()):
        selected = [x for x in after if name in x["mentions"]]
        counts.append({"mention": name, "previous": sides[0][name], "current": sides[1][name],
                       "feed_count": len({x["source_id"] for x in selected}),
                       "evidence": [evidence(x) for x in selected[:5]]})
    pair_counts = Counter(pair for x in after for pair in combinations(x["mentions"], 2))
    topic_counts = Counter(pair for x in after for pair in combinations(x["topics"], 2))
    def pairs(counter, field):
        return [{"pair": list(pair), "articles": count,
                 "evidence": [evidence(x) for x in after if set(pair).issubset(x[field])][:3]}
                for pair, count in sorted(counter.items(), key=lambda v: (-v[1], v[0]))[:20]]
    return {
        "mentions": sorted(counts, key=lambda x: (-x["current"], x["mention"])),
        "co_mentions": pairs(pair_counts, "mentions"),
        "topic_intersections": pairs(topic_counts, "topics"),
        "dictionary_size": len(ALIASES),
        "current_mention_articles": sum(bool(x["mentions"]) for x in after),
        "current_total": len(after),
        "method": "Explicit lexical mentions and same-article co-occurrence in a limited dictionary. Not event location, relationships, affiliation or sentiment toward an entity.",
    }


def quality_window(records, days):
    publishers = Counter(publisher_key(x) for x in records)
    labels = Counter(x["source_id"] for x in records)
    total = len(records)
    return {
        "articles": total, "active_publication_days": len({x["published_at"][:10] for x in records}),
        "window_days": days, "feeds": len(labels), "publisher_groups": len(publishers),
        "unknown_publisher_articles": sum(not x.get("publisher") for x in records),
        "largest_feed_share_pct": round(100 * max(labels.values()) / total, 2) if total else None,
        "missing_excerpt_articles": sum(not x["excerpt"].strip() for x in records),
        "unreviewed_source_articles": sum(x.get("source_review_status") != "approved" for x in records),
    }
