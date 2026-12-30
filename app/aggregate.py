"""Database aggregation over all matching records; bounded detail retrieval."""
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from urllib.parse import urlencode

from sqlalchemy import case, func, or_, select
from sqlalchemy.orm import joinedload

from app.coverage import ALIASES, evidence, publisher_key, entity_kind
from app.intelligence import ANALYSIS_VERSION
from app.models import Article, ArticleMention, ArticleTopic, Source


def scope_filters(as_of, days, q, side="both"):
    from app.brief import search_predicate, window_bounds
    previous, current, end = window_bounds(as_of, days)
    def stamp(day):
        return datetime.combine(day, datetime.min.time(), timezone.utc)
    if side == "undated":
        filters = [Article.published_at.is_(None)]
    else:
        filters = [Article.published_at >= stamp(current if side == "current" else previous),
                   Article.published_at < stamp(current if side == "previous" else end)]
    if q:
        filters.append(search_predicate(q))
    return filters


def detail_filters(filters, *, source_ids=None, topic=None, mention=None, tone=None, day=None,
                   topic2=None, mention2=None, missing_excerpt=False, unknown_publisher=False, unreviewed=False,
                   unclassified=False, has_mention=False):
    filters = list(filters)
    if source_ids is not None:
        filters.append(Article.source_id.in_(source_ids))
    for model, values in ((ArticleTopic, (topic, topic2)), (ArticleMention, (mention, mention2))):
        for value in values:
            if value:
                filters.append(select(model.article_id).where(model.article_id == Article.id,
                                                               model.value == value).exists())
    if tone:
        filters.append(Article.tone == tone)
    if day:
        lower = datetime.combine(day, datetime.min.time(), timezone.utc)
        filters.extend([Article.published_at >= lower, Article.published_at < lower + timedelta(days=1)])
    if missing_excerpt:
        filters.append(func.trim(func.coalesce(Article.summary, "")) == "")
    if unknown_publisher:
        filters.append(Article.source.has(or_(Source.publisher.is_(None), func.trim(Source.publisher) == "")))
    if unreviewed:
        filters.append(Article.source.has(Source.review_status != "approved"))
    if unclassified:
        filters.append(~select(ArticleTopic.article_id).where(ArticleTopic.article_id == Article.id).exists())
    if has_mention:
        filters.append(select(ArticleMention.article_id).where(ArticleMention.article_id == Article.id).exists())
    return filters


def records(session, filters, limit, offset=0):
    from app.brief import article_record
    rows = session.scalars(select(Article).options(joinedload(Article.source)).where(*filters)
                           .order_by(Article.published_at.desc(), Article.id.desc()).limit(limit).offset(offset)).all()
    return [article_record(row) for row in rows]


def links(as_of, days, q, side="both", **kwargs):
    params = dict(as_of=as_of.isoformat(), days=days, q=q, side=side, **kwargs)
    return "/api/v1/brief/evidence?" + urlencode(params, doseq=True)


def aggregate(session, as_of, days, q, limit):
    from app.brief import window_bounds
    previous, current, _end = window_bounds(as_of, days)
    filters = scope_filters(as_of, days, q)
    split = datetime.combine(current, datetime.min.time(), timezone.utc)
    side = case((Article.published_at >= split, "current"), else_="previous").label("side")
    scope = select(Article.id.label("id"), Article.source_id.label("source_id"),
                   Article.published_at, Article.tone, Article.summary, Article.analysis_version,
                   side).where(*filters).cte("scope")
    if session.scalar(select(func.count()).select_from(scope).where(
            or_(scope.c.analysis_version != ANALYSIS_VERSION, scope.c.analysis_version.is_(None)))):
        raise ValueError("Stored analysis missing or stale; migrate/reanalyse before building a brief.")
    source_info = {s.id: s for s in session.scalars(select(Source)).all()}
    counts = defaultdict(Counter)
    missing = Counter()
    for sid, period, n, no_excerpt in session.execute(
            select(scope.c.source_id, scope.c.side, func.count(), func.sum(case(
                (func.trim(func.coalesce(scope.c.summary, "")) == "", 1), else_=0)))
            .group_by(scope.c.source_id, scope.c.side)):
        counts[period][sid] = n
        missing[period] += no_excerpt
    sides = ("previous", "current")
    totals = {s: sum(counts[s].values()) for s in sides}
    common = counts["previous"].keys() & counts["current"].keys()
    matched = {s: sum(counts[s][sid] for sid in common) for s in sides}
    sufficient = len(common) >= 2 and min(matched.values()) >= 10
    source_rows = []
    def drill(period="both", **kwargs):
        return links(as_of, days, q, period, **kwargs)
    def sample(period, cap, **kwargs):
        return records(session, detail_filters(scope_filters(as_of, days, q, period), **kwargs), cap)
    for sid in counts["previous"].keys() | counts["current"].keys():
        source_rows.append({"source_id": sid, "source_name": source_info[sid].name,
                                "previous": counts["previous"][sid], "current": counts["current"][sid],
                                "drilldown": {s: drill(s, source_ids=[sid]) for s in sides}})

    topic_by_feed = defaultdict(Counter)
    for period, sid, topic, n in session.execute(
            select(scope.c.side, scope.c.source_id, ArticleTopic.value, func.count())
            .select_from(scope.join(ArticleTopic, ArticleTopic.article_id == scope.c.id))
            .group_by(scope.c.side, scope.c.source_id, ArticleTopic.value)):
        topic_by_feed[period, topic][sid] = n
    topics = {}
    all_topics = sorted({t for _, t in topic_by_feed})
    groups = {s: defaultdict(list) for s in sides}
    for s in sides:
        for sid in counts[s]:
            groups[s][publisher_key({"publisher": source_info[sid].publisher, "source_id": sid})].append(sid)
    common_groups = groups["previous"].keys() & groups["current"].keys()
    group_sizes = {s: {g: sum(counts[s][sid] for sid in ids) for g, ids in groups[s].items()} for s in sides}
    eligible = sorted((g for g in common_groups if min(group_sizes[s][g] for s in sides) >= 3), key=str)
    eligible_totals = {s: sum(group_sizes[s][g] for g in eligible) for s in sides}
    balance_ok = len(eligible) >= 2 and min(eligible_totals.values()) >= 10
    for topic in all_topics:
        by = {s: topic_by_feed[s, topic] for s in sides}
        p, c = (sum(by[s].values()) for s in sides)
        mp, mc = (sum(by[s][sid] for sid in common) for s in sides)
        shares = {s: sum(sum(by[s][sid] for sid in groups[s][g]) / group_sizes[s][g]
                         for g in eligible) / len(eligible) if eligible else None for s in sides}
        examples = sample("current", min(5, limit), topic=topic)
        topics[topic] = {
            "previous": p, "current": c, "absolute_change": c-p,
            "percent_change": round((c-p)/p*100, 2) if p else None, "new_in_window": p == 0 and c > 0,
            "current_share_pct": round(c/totals["current"]*100, 2) if totals["current"] else None,
            "previous_share_pct": round(p/totals["previous"]*100, 2) if totals["previous"] else None,
            "matched_previous": mp, "matched_current": mc,
            "matched_share_change_pp": round(100*(mc/matched["current"]-mp/matched["previous"]), 2) if sufficient else None,
            "publisher_balanced_change_pp": round(100*(shares["current"]-shares["previous"]), 2) if balance_ok else None,
            "current_source_count": len(by["current"]),
            "evidence": [{**evidence(x), "matched_terms": x["matched_terms"]} for x in examples],
            "drilldown": {**{s: drill(s, topic=topic) for s in sides},
                          **{f"matched_{s}": drill(s, topic=topic, source_ids=sorted(common)) for s in sides if common},
                          **{f"balanced_{s}": drill(s, topic=topic, source_ids=sorted(
                              sid for g in eligible for sid in groups[s][g])) for s in sides if eligible}},
        }
    balance = {"status": "descriptive" if balance_ok else "insufficient_data",
                   "eligible_groups": len(eligible), "common_groups": len(common_groups),
                   "unverified_feed_groups": sum(k[0] == "unverified_feed" for k in eligible),
                   "previous_articles": eligible_totals["previous"], "current_articles": eligible_totals["current"],
                   "method": "Equal-weight within-group topic shares; operator-assigned publisher or unverified feed. "
                          "Minimum 3 articles/group/period, 2 groups and 10 articles/period. Not a significance test.",
                   "drilldown": {s: drill(s, source_ids=sorted(sid for g in eligible for sid in groups[s][g]))
                              for s in sides if eligible}}

    dates = dict(session.execute(select(func.date(scope.c.published_at), func.count()).group_by(
        func.date(scope.c.published_at))).all())
    # PostgreSQL returns date objects; SQLite returns strings.
    dates = {str(k): v for k, v in dates.items()}
    daily_topics = defaultdict(dict)
    for d, t, n in session.execute(select(func.date(scope.c.published_at), ArticleTopic.value, func.count())
                                  .select_from(scope.join(ArticleTopic, ArticleTopic.article_id == scope.c.id))
                                  .group_by(func.date(scope.c.published_at), ArticleTopic.value)):
        daily_topics[str(d)][t] = n
    daily = [{"date": d.isoformat(), "articles": dates.get(d.isoformat(), 0), "topics": daily_topics[d.isoformat()],
                  "drilldown": drill(day=d.isoformat()),
                  "topic_drilldown": {t: drill(day=d.isoformat(), topic=t) for t in daily_topics[d.isoformat()]}}
             for d in (previous + timedelta(days=i) for i in range(2 * days))]
    quality = {}
    for s in sides:
        n = totals[s]
        quality[s] = {"articles": n, "active_publication_days": sum(
            (d["date"] >= current.isoformat()) == (s == "current") and d["articles"] > 0 for d in daily),
            "window_days": days, "feeds": len(counts[s]), "publisher_groups": len(groups[s]),
            "unknown_publisher_articles": sum(counts[s][sid] for sid in counts[s] if not (source_info[sid].publisher or "").strip()),
            "largest_feed_share_pct": round(100*max(counts[s].values())/n, 2) if n else None,
            "missing_excerpt_articles": missing[s],
            "unreviewed_source_articles": sum(counts[s][sid] for sid in counts[s] if source_info[sid].review_status != "approved"),
            "drilldown": {"all": drill(s), **{k: drill(s, **{k: True}) for k in
                        ("unknown_publisher", "missing_excerpt", "unreviewed")}}}
    quality["method"] = "Observed coverage diagnostics only; missing days do not establish feed completeness."

    mention_counts = defaultdict(Counter)
    mention_sources = Counter()
    for period, name, n, feeds in session.execute(
            select(scope.c.side, ArticleMention.value, func.count(), func.count(func.distinct(scope.c.source_id)))
            .select_from(scope.join(ArticleMention, ArticleMention.article_id == scope.c.id))
            .group_by(scope.c.side, ArticleMention.value)):
        mention_counts[name][period] = n
        if period == "current":
            mention_sources[name] = feeds
    mentions = [{"mention": name, "kind": entity_kind(name), "previous": v["previous"], "current": v["current"], "feed_count": mention_sources[name],
                     "evidence": [evidence(x) for x in sample("current", min(5, limit), mention=name)],
                     "drilldown": {s: drill(s, mention=name) for s in sides}}
                for name, v in sorted(mention_counts.items(), key=lambda x: (-x[1]["current"], x[0]))]
    def pairs(model, field):
        a, b = model.__table__.alias("a"), model.__table__.alias("b")
        rows = session.execute(select(a.c.value, b.c.value, func.count().label("n"))
                               .select_from(scope.join(a, a.c.article_id == scope.c.id).join(
                                   b, (b.c.article_id == a.c.article_id) & (a.c.value < b.c.value)))
                               .where(scope.c.side == "current").group_by(a.c.value, b.c.value)
                               .order_by(func.count().desc(), a.c.value, b.c.value).limit(20))
        return [{"pair": [x, y], "articles": n,
                     "evidence": [evidence(r) for r in sample("current", min(3, limit), **{field: x, field+"2": y})],
                     "drilldown": drill("current", **{field: x, field+"2": y})} for x, y, n in rows]
    current_filter = scope_filters(as_of, days, q, "current")
    def count_details(**kwargs):
        return session.scalar(select(func.count(Article.id)).where(*detail_filters(current_filter, **kwargs)))
    explorer = {"mentions": mentions, "co_mentions": pairs(ArticleMention, "mention"),
                    "topic_intersections": pairs(ArticleTopic, "topic"), "dictionary_size": len(ALIASES),
                    "current_mention_articles": count_details(has_mention=True), "current_total": totals["current"],
                    "drilldown": drill("current", has_mention=True),
                    "method": "Explicit lexical mentions and same-article co-occurrence, not event locations, relationships or stance."}
    tone = dict(session.execute(select(scope.c.tone, func.count()).where(scope.c.side == "current")
                               .group_by(scope.c.tone)).all())
    after = sample("current", min(250, limit))
    before = sample("previous", min(250, limit))
    return {"topics": topics, "daily": daily, "sources": sorted(source_rows, key=lambda x: (-x["current"], x["source_id"])),
                "quality": quality, "publisher_balance": balance, "coverage_explorer": explorer, "tone_counts": tone,
                "tone_drilldown": {t: drill("current", tone=t) for t in tone}, "previous_total": totals["previous"],
                "current_total": totals["current"], "matched_source_status": "descriptive" if sufficient else "insufficient_data",
                "matched_source_count": len(common), "matched_previous_total": matched["previous"], "matched_current_total": matched["current"],
                "matched_drilldown": {s: drill(s, source_ids=sorted(common)) for s in sides if common},
                "unclassified_current": count_details(unclassified=True), "unclassified_drilldown": drill("current", unclassified=True),
                "evidence": after[:50], "after": after, "before": before}
