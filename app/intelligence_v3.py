"""Versioned English contextual rules. Match observable text, never infer facts or stance."""
import re
from collections import defaultdict
from urllib.parse import urlsplit

from app.intelligence_v2 import Analysis, TOPICS as V2_TOPICS, POSITIVE, NEGATIVE

ANALYSIS_VERSION = "keyword-v3"
ADDITIONS = {
    "geopolitics": {"bilateral talks", "bilateral relations", "peace talks", "peace agreement",
                    "arms embargo", "international trade negotiations", "free trade agreement",
                    "diplomatic relations", "cross border", "maritime boundaries"},
    "security": {"ransomware", "data breach", "cyber security", "cybersecurity", "malware",
                 "phishing", "air defence", "air defense", "military exercises", "clashes",
                 "arms embargo", "peacekeepers", "armed conflict", "cyber attacks", "cyber attack"},
    "economy": {"central bank", "central banks", "interest rates", "currency reserves", "price war",
                "unemployment", "consumer spending", "investment", "export controls", "gdp"},
    "technology": {"ransomware", "data breach", "cyber security", "malware", "phishing",
                   "microchip", "microchips", "machine learning", "computer networks", "chipmaking"},
    "climate": {"cyclone", "cyclones", "solar power", "offshore wind", "wildfire", "wildfires",
                "heatwave", "heatwaves", "heat wave", "storm surge", "sea level rise"},
    "energy": {"solar power", "offshore wind", "wind power", "power rationing", "power grid"},
    "humanitarian": {"evacuation", "forced migration", "disaster relief", "emergency supplies",
                     "displaced families", "displaced people", "food insecure", "food insecurity",
                     "internally displaced", "emergency accommodation"},
}
TOPICS = {name: terms | ADDITIONS[name] for name, terms in V2_TOPICS.items()}
# Preserve multi-word topic expressions, but block misleading local occurrences.
EXCLUSIONS = {
    "heart attack", "heart attacks", "panic attack", "panic attacks", "security deposit",
    "security deposits", "potato chips", "potato chip", "border collie", "border collies",
    "oil painting", "oil paintings", "energy drink", "energy drinks", "shipping label",
    "shipping labels", "leadership summit", "student summit", "trade school", "trade schools",
    "conflict of interest", "conflicts of interest", "war of words", "growth of bacteria",
}
# Phrase overrides are local; price war is an economic term, not an armed conflict.
OVERRIDES = {"price war": ("economy",), "price wars": ("economy",)}
TONE_POSITIVE = POSITIVE | {"agreements", "improved", "improvement", "progress", "recovered", "cooperate"}
TONE_NEGATIVE = NEGATIVE | {"threats", "crises", "declines", "disasters", "clashes", "ransomware", "breach", "malware"}
NEGATORS = {"no", "not", "never", "without", "neither", "denied", "denies", "failed"}
TOKEN = re.compile(r"[a-z]+")
CLAUSES = re.compile(r"[.!?;,:]|\b(?:but|however)\b|(?<!not )\byet\b")
INDEX = defaultdict(set)
for topic, terms in TOPICS.items():
    for term in terms:
        INDEX[tuple(term.split())].add(topic)
MAX_N = max(map(len, INDEX))
BLOCKS = {tuple(term.split()) for term in EXCLUSIONS}
OVERRIDE_INDEX = {tuple(term.split()): topics for term, topics in OVERRIDES.items()}


def analyze(title: str, summary: str, source_url: str) -> Analysis:
    parts = urlsplit(source_url)
    if parts.scheme not in {"http", "https"} or not parts.hostname:
        raise ValueError("Valid source URL required")
    matched = defaultdict(set)
    positive, negative = set(), set()
    for text in (title, summary):
        for clause in CLAUSES.split(text.lower()):
            tokens = TOKEN.findall(clause)
            blocked = set()
            for i in range(len(tokens)):
                for n in range(2, min(7, len(tokens) - i) + 1):
                    key = tuple(tokens[i:i+n])
                    if key in BLOCKS or key in OVERRIDE_INDEX:
                        blocked.update(range(i, i+n))
                        for topic in OVERRIDE_INDEX.get(key, ()):
                            matched[topic].add(" ".join(key))
            sports = bool({"football", "soccer", "cricket", "basketball", "hockey"} & set(tokens))
            if sports and not ({"military", "cyberattack", "missile", "armed"} & set(tokens)):
                blocked.update(i for i, w in enumerate(tokens) if w in {"defence", "defense", "attack", "attacks"})
            for i, word in enumerate(tokens):
                if i in blocked:
                    continue
                for n in range(1, min(MAX_N, len(tokens)-i)+1):
                    key = tuple(tokens[i:i+n])
                    if not blocked.intersection(range(i,i+n)):
                        for topic in INDEX.get(key, ()):
                            matched[topic].add(" ".join(key))
                # "not only" is an intensifier, not negation. Check local
                # negation before and after a tone cue; no reversal/inferred tone.
                prior = tokens[max(0, i-4):i]
                negated = any(w in NEGATORS and prior[j:j+2] != ["not", "only"]
                              for j, w in enumerate(prior))
                after = tokens[i+1:i+6]
                if after and after[0] in {"is", "was", "are", "were", "has", "have", "agreement", "agreements"}:
                    negated |= any(w in NEGATORS for w in after[:4])
                if not negated:
                    if word in TONE_POSITIVE:
                        positive.add(word)
                    if word in TONE_NEGATIVE:
                        negative.add(word)
    # Context-dependent diplomatic cooperation: do not classify generic domestic agreements.
    for text in (title, summary):
        lower = text.lower()
        if re.search(r"\b(?:governments|countries|states|nations)\b", lower) and re.search(
                r"\b(?:cooperation|sign agreement|sign an agreement|negotiate|negotiations)\b", lower):
            matched["geopolitics"].update(re.findall(r"\b(?:governments|countries|states|nations|cooperation|sign agreement|sign an agreement|negotiate|negotiations)\b", lower))
    pos, neg = len(positive), len(negative)
    tone = "mixed" if pos and neg else "positive" if pos else "negative" if neg else "no_signal"
    evidence = tuple(sorted(set().union(*matched.values(), positive, negative)))
    return Analysis(title, source_url, parts.hostname, tuple(sorted(matched)), tone, pos, neg, evidence)
