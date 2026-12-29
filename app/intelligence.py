"""Deterministic, traceable intelligence baselines; no invented LLM facts."""
from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass
from urllib.parse import urlsplit

TOPICS = {
    "geopolitics": {"diplomacy", "diplomatic", "sanctions", "treaty", "border", "summit", "embassy"},
    "security": {"security", "conflict", "military", "missile", "defense", "defence", "attack"},
    "economy": {"inflation", "trade", "tariff", "economy", "economic", "exports", "imports"},
    "technology": {"technology", "artificial", "intelligence", "semiconductor", "cyber", "chip"},
    "climate": {"climate", "emissions", "flood", "drought", "renewable", "warming"},
}
POSITIVE = {"agreement", "peace", "growth", "improve", "recovery", "cooperation", "success"}
NEGATIVE = {"war", "attack", "crisis", "decline", "threat", "violence", "disaster"}

@dataclass(frozen=True)
class Analysis:
    title: str
    source_url: str
    source_domain: str
    topics: tuple[str, ...]
    sentiment: str
    positive_hits: int
    negative_hits: int
    evidence_terms: tuple[str, ...]

def analyze(title: str, summary: str, source_url: str) -> Analysis:
    """A transparent keyword baseline, not a trained sentiment or fact-checking model."""
    if urlsplit(source_url).scheme not in {"http", "https"} or not urlsplit(source_url).hostname:
        raise ValueError("Valid source URL required")
    words = set(re.findall(r"[a-z]+", f"{title} {summary}".lower()))
    matches = {topic: words & terms for topic, terms in TOPICS.items()}
    topics = tuple(sorted(topic for topic, found in matches.items() if found))
    pos, neg = len(words & POSITIVE), len(words & NEGATIVE)
    sentiment = "positive" if pos > neg else "negative" if neg > pos else "neutral"
    evidence = tuple(sorted(set().union(*matches.values(), words & POSITIVE, words & NEGATIVE)))
    return Analysis(title, source_url, urlsplit(source_url).hostname or "", topics, sentiment, pos, neg, evidence)

def summarize_articles(items: list[Analysis]) -> dict:
    """Summarize observed articles; never infer population-wide public sentiment."""
    topics = Counter(t for item in items for t in item.topics)
    sentiment = Counter(item.sentiment for item in items)
    domains = {item.source_domain for item in items}
    return {
        "article_count": len(items),
        "distinct_source_domains": len(domains),
        "topic_counts": dict(sorted(topics.items())),
        "article_tone_counts": dict(sorted(sentiment.items())),
        "method": "transparent keyword baseline; counts reflect collected articles, not public opinion",
        "evidence": [{"title": x.title, "url": x.source_url, "topics": list(x.topics),
                      "tone": x.sentiment, "matched_terms": list(x.evidence_terms)} for x in items],
    }
