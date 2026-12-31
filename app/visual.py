"""Bounded, evidence-backed visual exploration of public story candidates."""
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from itertools import combinations

from sqlalchemy import func, select
from sqlalchemy.orm import joinedload

from app.brief import utc_stamp
from app.coverage import entity_kind
from app.models import Article, LocationAssessment, Story, StoryArticle
from app.stories import title_tokens
from app.visual_regions import REGION_ANCHORS, region_for

MAX_STORIES = 30
MAX_REPORTS = 50
MAX_ENTITIES_PER_REPORT = 18
MAX_EDGES = 180
MIN_GROUPS = 3
SYNC_WINDOW = timedelta(minutes=60)


def brief_evidence(article):
    return {
        "id": article.id, "title": article.title, "url": article.canonical_url,
        "publisher": article.source.publisher, "source_name": article.source.name,
        "source_review_status": article.source.review_status,
        "published_at": utc_stamp(article.published_at).isoformat() if article.published_at else None,
        "content_sha256": article.content_sha256,
        "record_url": f"/api/v1/articles/{article.id}",
    }


def assessment_record(row):
    return {"id": row.id, "story_id": row.story_id, "region": row.region,
            "confidence": row.confidence, "reason": row.reason, "analyst_id": row.analyst_id,
            "citations": row.citations, "created_at": utc_stamp(row.created_at).isoformat()}


def publisher_group(article):
    source = article.source
    return " ".join((source.publisher or "").casefold().split()) if source.review_status == "approved" else ""


def sync_flags(story, articles):
    """Exact sufficiently long text candidates within a 60-minute window.

    Counts distinct reviewed publisher labels, not proven independent publishers.
    Only a single strongest window per text fingerprint, deterministic tie order.
    """
    grouped = defaultdict(list)
    for article, relation in articles:
        if not article.published_at or not publisher_group(article):
            continue
        if len(title_tokens(article.title)) >= 4:
            grouped[("same_normalized_headline", relation.headline_key)].append(article)
        if relation.copy_key:
            grouped[("same_normalized_excerpt", relation.copy_key)].append(article)
    flags = []
    for (kind, _), values in sorted(grouped.items()):
        values.sort(key=lambda a: (utc_stamp(a.published_at), a.id))
        best = []
        best_count = 0
        right = 0
        for i, first in enumerate(values):
            start = utc_stamp(first.published_at)
            right = max(i, right)
            while right < len(values) and utc_stamp(values[right].published_at) - start <= SYNC_WINDOW:
                right += 1
            # Keep every matching record in the selected interval; dedupe publisher labels for the threshold.
            current = values[i:right]
            groups = {publisher_group(a) for a in current}
            if len(groups) >= MIN_GROUPS and (len(groups), len(current)) > (best_count, len(best)):
                best_count, best = len(groups), current
        if best:
            flags.append({"story_id": story.id, "kind": kind, "publisher_groups": best_count,
                          "report_count": len(best), "start": utc_stamp(best[0].published_at).isoformat(),
                          "end": utc_stamp(best[-1].published_at).isoformat(),
                          "span_seconds": int((utc_stamp(best[-1].published_at) - utc_stamp(best[0].published_at)).total_seconds()),
                          "article_ids": [a.id for a in best]})
    # Exact excerpt and exact headline may describe the same set; retain only one strongest clue.
    unique = {}
    for flag in flags:
        key = tuple(sorted(flag["article_ids"]))
        unique.setdefault(key, flag)
    return sorted(unique.values(), key=lambda f: (-f["publisher_groups"], -f["report_count"], f["span_seconds"], f["kind"]))


def visual_snapshot(session, *, as_of, days, limit=MAX_STORIES, story_id=None, include_assessments=True):
    """Build bounded visual view and include every evidence record in the returned sample."""
    if not date(1971, 1, 1) <= as_of <= date(2099, 12, 31) or not 1 <= days <= 90 or not 1 <= limit <= MAX_STORIES:
        raise ValueError("Choose a supported date, 1–90 days and 1–30 stories")
    end = datetime.combine(as_of + timedelta(days=1), datetime.min.time(), tzinfo=timezone.utc)
    start = end - timedelta(days=days)
    scope = (Article.published_at >= start, Article.published_at < end)
    eligible = (select(StoryArticle.story_id.label("story_id"), func.max(Article.published_at).label("latest"))
                .join(Article, Article.id == StoryArticle.article_id).where(*scope)
                .group_by(StoryArticle.story_id))
    if story_id is not None:
        eligible = eligible.where(StoryArticle.story_id == story_id)
    sub = eligible.subquery()
    total = session.scalar(select(func.count()).select_from(sub))
    selected = session.scalars(select(Story).join(sub, sub.c.story_id == Story.id)
                               .order_by(sub.c.latest.desc(), Story.id.desc()).limit(limit)).all()
    latest = {}
    if selected and include_assessments:
        # One row per story/region: do not load unbounded judgment history.
        by_region = (select(func.max(LocationAssessment.id).label("id"))
                     .where(LocationAssessment.story_id.in_([s.id for s in selected]))
                     .group_by(LocationAssessment.story_id, LocationAssessment.region).subquery())
        for row in session.scalars(select(LocationAssessment).join(by_region, by_region.c.id == LocationAssessment.id)):
            latest[(row.story_id, row.region)] = assessment_record(row)
    evidence, events, places, flags = {}, [], [], []
    nodes, edges = {}, defaultdict(set)
    sampled_reports = 0
    truncated_stories = 0
    limited_entities = 0
    for story in selected:
        articles = session.execute(select(Article, StoryArticle)
            .join(StoryArticle, StoryArticle.article_id == Article.id)
            .options(joinedload(Article.source))
            .where(StoryArticle.story_id == story.id, *scope)
            .order_by(Article.published_at.desc(), Article.id.desc()).limit(MAX_REPORTS + 1)).all()
        truncated = len(articles) > MAX_REPORTS
        truncated_stories += int(truncated)
        articles = articles[:MAX_REPORTS]
        sampled_reports += len(articles)
        event_node = f"story:{story.id}"
        nodes[event_node] = {"id": event_node, "kind": "event_candidate", "label": story.anchor_title, "story_id": story.id}
        region_ids = defaultdict(set)
        valid_ids = []
        for article, _relation in articles:
            a = brief_evidence(article)
            evidence[article.id] = a
            valid_ids.append(article.id)
            names = sorted({x.value for x in article.mention_links})
            entities = sorted({("organization", name) if entity_kind(name) == "organization" else
                               ("region", region_for(name)) for name in names
                               if entity_kind(name) == "organization" or region_for(name)})
            if len(entities) > MAX_ENTITIES_PER_REPORT:
                limited_entities += 1
            entities = entities[:MAX_ENTITIES_PER_REPORT]
            org_nodes, region_nodes = [], []
            for kind, label in entities:
                node_id = f"{kind}:{label}"
                nodes[node_id] = {"id": node_id, "kind": kind, "label": label}
                edges[("story_mention", event_node, node_id)].add(article.id)
                if kind == "region":
                    region_ids[label].add(article.id)
                    region_nodes.append(node_id)
                else:
                    org_nodes.append(node_id)
            for left, right in ((o, r) for o in org_nodes for r in region_nodes):
                edges[("same_article", left, right)].add(article.id)
            for left, right in combinations(org_nodes, 2):
                edges[("same_article", left, right)].add(article.id)
        events.append({"id": story.id, "title": story.anchor_title, "report_ids": valid_ids,
                       "sampled_reports": len(articles), "reports_truncated": truncated,
                       "regions": sorted(region_ids), "evidence_url": f"/api/v1/stories/{story.id}/articles"})
        for region, ids in sorted(region_ids.items()):
            assessed = latest.get((story.id, region))
            # Old assessments may reference reports outside the current period; preserve the
            # separate captured citations and date, never silently treat them as current.
            places.append({"story_id": story.id, "region": region, "anchor": REGION_ANCHORS[region],
                           "article_ids": sorted(ids), "confidence": assessed["confidence"] if assessed else "low",
                           "basis": "analyst_assessment" if assessed else "unverified_mention",
                           "assessment": assessed})
        flags.extend(sync_flags(story, articles))
    edge_records = [{"kind": kind, "source": left, "target": right, "article_ids": sorted(ids),
                     "report_count": len(ids)} for (kind, left, right), ids in edges.items()]
    # Prioritize event edges, then by observed count. Return all citations for shown edges.
    edge_records.sort(key=lambda e: (e["kind"] != "story_mention", -e["report_count"], e["source"], e["target"]))
    shown = edge_records[:MAX_EDGES]
    connected = {n for e in shown for n in (e["source"], e["target"])}
    graph_nodes = [nodes[n] for n in sorted(nodes) if n in connected or nodes[n]["kind"] == "event_candidate"]
    flags.sort(key=lambda f: (-f["publisher_groups"], -f["report_count"], f["span_seconds"], f["story_id"]))
    return {"period": {"start": start.isoformat(), "end_exclusive": end.isoformat(), "date_basis": "publication"},
            "scope": {"eligible_stories": total, "sampled_stories": len(events), "sampled_reports": sampled_reports,
                      "stories_truncated": total > len(events), "report_limited_stories": truncated_stories,
                      "entity_limited_reports": limited_entities, "story_limit": limit, "reports_per_story_limit": MAX_REPORTS,
                      "entities_per_report_limit": MAX_ENTITIES_PER_REPORT},
            "events": events, "locations": places, "graph": {"nodes": graph_nodes, "edges": shown,
                      "eligible_edges": len(edge_records), "truncated": len(shown) < len(edge_records)},
            "synchronized_candidates": flags, "evidence": list(evidence.values()),
            "method": "Sampled dated public-news story candidates. Places are coarse mention anchors, not geolocated events; "
                      "low confidence until analyst assessment. Graph edges mean lexical mentions or same-article co-occurrence. "
                      "Publishing flags require identical normalized text from >=3 reviewed publisher labels within 60 minutes; "
                      "ordinary syndication and timestamp rounding can explain them. Not proof of coordination."}
