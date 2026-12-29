"""Simple transparent narrative grouping by shared topic and matched terms."""

def group_narratives(analyses: list, min_shared_terms: int = 2) -> list[dict]:
    """Group only articles sharing a topic and at least N evidence terms.

    This is heuristic grouping, not proof of coordinated activity.
    """
    if min_shared_terms < 1:
        raise ValueError("min_shared_terms must be positive")
    groups = []
    for item in analyses:
        item_topics = set(item.topics)
        item_terms = set(item.evidence_terms)
        placed = False
        for group in groups:
            if item_topics & group["_topics"] and len(item_terms & group["_terms"]) >= min_shared_terms:
                group["articles"].append({"title": item.title, "url": item.source_url})
                group["_topics"].update(item_topics)
                group["_terms"].update(item_terms)
                placed = True
                break
        if not placed:
            groups.append({"_topics": set(item_topics), "_terms": set(item_terms),
                           "articles": [{"title": item.title, "url": item.source_url}]})
    return [
        {"topics": sorted(g["_topics"]), "matched_terms": sorted(g["_terms"]),
         "article_count": len(g["articles"]), "articles": g["articles"],
         "method": "heuristic overlap; not evidence of coordination"}
        for g in groups
    ]


def headline_coverage_groups(current: list[dict], previous: list[dict], limit: int = 250) -> dict:
    """Near-matching headlines for review; not event identity or organized activity.

    Compare each item against a fixed anchor (no transitive union). This bounded
    view uses the most recent articles in each window, not an exhaustive census.
    """
    import re

    stop = {"a", "an", "the", "in", "on", "of", "and", "to", "for", "as", "at",
            "by", "with", "from", "after", "over", "says", "said", "is"}

    def tokens(item):
        return set(re.findall(r"[a-z0-9]+", item["title"].lower())) - stop

    def similar(a, b):
        shared = a & b
        return len(shared) >= 3 and len(shared) / len(a | b) >= 0.7

    groups = []
    for item in current[:limit]:
        words = tokens(item)
        if len(words) < 3 or not item["topics"]:
            continue
        for group in groups:
            if set(item["topics"]) & group["topics"] and similar(words, group["anchor"]):
                group["items"].append(item)
                break
        else:
            groups.append({"anchor": words, "topics": set(item["topics"]), "items": [item]})
    result = []
    for group in groups:
        items = group["items"]
        sources = {item["source_id"] for item in items}
        if len(sources) < 2:
            continue
        related_prior = sum(
            bool(set(x["topics"]) & group["topics"] and similar(tokens(x), group["anchor"]))
            for x in previous[:limit]
        )
        result.append({
            "anchor_title": items[0]["title"], "shared_title_terms": sorted(group["anchor"]),
            "current_article_count": len(items), "current_source_count": len(sources),
            "similar_prior_count": related_prior,
            "evidence": [{key: x[key] for key in ("title", "url", "source_name", "published_at")} for x in items[:10]],
        })
    return {"groups": sorted(result, key=lambda x: (-x["current_source_count"], -x["current_article_count"]))[:20],
            "current_sampled": min(len(current), limit), "previous_sampled": min(len(previous), limit),
            "sample_limit_per_window": limit,
            "method": "Near-matching headline tokens; may include syndication. Not verified narrative, event identity, independent sources or coordination."}
