"""Deterministic, traceable intelligence baselines; no invented LLM facts."""
from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass
from urllib.parse import urlsplit

TOPICS = {
    "geopolitics": {"diplomacy", "diplomatic", "sanctions", "sanction", "treaty", "treaties",
                    "border", "borders", "summit", "embassy", "foreign policy", "ceasefire", "alliance"},
    "security": {"security", "conflict", "military", "missile", "missiles", "defense", "defence",
                 "attack", "attacks", "cyberattack", "cyberattacks", "ceasefire", "war", "armed forces", "peacekeeping"},
    "economy": {"inflation", "trade", "tariff", "tariffs", "economy", "economic", "export", "exports", "import", "imports",
                "supply chain", "shipping", "recession"},
    "technology": {"technology", "artificial intelligence", "semiconductor", "semiconductors",
                   "cyber", "cyberattack", "cyberattacks", "cyber attack", "cyber attacks", "computer chip", "chip shortage", "chip production", "chip exports", "cybersecurity", "data center", "data centers", "data centre", "data centres"},
    "climate": {"climate", "emissions", "flood", "floods", "flooding", "drought", "droughts", "renewable", "warming", "pollution"},
    "energy": {"oil", "natural gas", "energy", "opec", "electricity", "lng", "gas demand"},
    "humanitarian": {"humanitarian", "refugee", "refugees", "displacement", "food aid", "famine", "emergency shelter", "emergency shelters", "drought relief"},
}
ANALYSIS_VERSION = "keyword-v2"
POSITIVE = {"agreement", "peace", "growth", "improve", "recovery", "cooperation", "success"}
NEGATIVE = {"war", "attack", "attacks", "cyberattack", "cyberattacks", "crisis", "decline", "threat", "violence", "disaster"}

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
    # Match within clauses, suppress specific ambiguous phrases at their own
    # positions (not all occurrences of a term elsewhere in the article).
    matches = {topic: set() for topic in TOPICS}
    positive, negative = set(), set()
    exclusions = {"heart attack", "heart attacks", "panic attack", "panic attacks",
                  "security deposit", "security deposits", "potato chips", "potato chip"}
    negators = {"no", "not", "never", "without", "neither", "denied", "failed"}
    for text in (title, summary):
        for clause in re.split(r"[.!?;,:]|\b(?:but|however|yet)\b", text.lower()):
            tokens = re.findall(r"[a-z]+", clause)
            blocked = set()
            for i in range(len(tokens) - 1):
                if " ".join(tokens[i:i + 2]) in exclusions:
                    blocked.update((i, i + 1))
            for i, word in enumerate(tokens):
                if i in blocked:
                    continue
                for n in (1, 2, 3):
                    if i + n > len(tokens) or any(j in blocked for j in range(i, i + n)):
                        continue
                    term = " ".join(tokens[i:i + n])
                    for topic, terms in TOPICS.items():
                        if term in terms:
                            matches[topic].add(term)
                if not negators.intersection(tokens[max(0, i - 3):i]):
                    if word in POSITIVE:
                        positive.add(word)
                    if word in NEGATIVE:
                        negative.add(word)
    topics = tuple(sorted(topic for topic, found in matches.items() if found))
    pos, neg = len(positive), len(negative)
    sentiment = "mixed" if pos and neg else "positive" if pos else "negative" if neg else "no_signal"
    evidence = tuple(sorted(set().union(*matches.values(), positive, negative)))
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
        "method": "transparent keyword baseline; tone is matched language, not public opinion or stance",
        "evidence": [{"title": x.title, "url": x.source_url, "topics": list(x.topics),
                      "tone": x.sentiment, "matched_terms": list(x.evidence_terms)} for x in items],
    }
