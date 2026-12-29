"""Simple transparent narrative grouping by shared topic and matched terms."""
from collections import defaultdict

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
