"""Publication-date, sample-aware analyst brief for collected public news."""
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta, timezone

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, joinedload

from app.intelligence import analyze
from app.coverage import coverage_explorer, mentions, publisher_balanced, quality_window
from app.models import Article, CollectionRun, Source
from app.narratives import headline_coverage_groups
from app.trends import compare_windows

MIN_MATCHED_ARTICLES = 10
MIN_MATCHED_SOURCES = 2


def utc_stamp(stamp):
    return stamp.replace(tzinfo=timezone.utc) if stamp.tzinfo is None else stamp.astimezone(timezone.utc)


def article_record(row: Article) -> dict:
    analysis = analyze(row.title, row.summary or "", row.canonical_url)
    return {
        "id": row.id, "title": row.title, "url": row.canonical_url,
        "source_id": row.source_id, "source_name": row.source.name,
        "source_domain": analysis.source_domain, "excerpt": row.summary or "",
        "publisher": row.source.publisher, "source_kind": row.source.source_kind,
        "source_review_status": row.source.review_status, "mentions": mentions(row.title, row.summary or ""),
        "published_at": utc_stamp(row.published_at).isoformat() if row.published_at else None,
        "collected_at": utc_stamp(row.collected_at).isoformat(),
        "topics": list(analysis.topics), "tone": analysis.sentiment,
        "tone_hits": {"positive": analysis.positive_hits, "negative": analysis.negative_hits},
        "matched_terms": list(analysis.evidence_terms),
    }


def search_predicate(q: str):
    return or_(Article.title.icontains(q, autoescape=True),
               Article.summary.icontains(q, autoescape=True))


def window_bounds(as_of: date, days: int):
    if not date(1971, 1, 1) <= as_of <= date(2099, 12, 31) or not 1 <= days <= 90:
        raise ValueError("Choose dates from 1971–2099 and a 1–90 day window.")
    end = as_of + timedelta(days=1)
    current = end - timedelta(days=days)
    previous = current - timedelta(days=days)
    return previous, current, end


def build_brief(session: Session, as_of: date, days: int = 7, q: str = "", limit: int = 5000) -> dict:
    previous, current, end = window_bounds(as_of, days)
    lower = datetime.combine(previous, datetime.min.time(), timezone.utc)
    upper = datetime.combine(end, datetime.min.time(), timezone.utc)
    criteria = [Article.published_at >= lower, Article.published_at < upper]
    search = [search_predicate(q)] if q else []
    unknown = session.scalar(select(func.count(Article.id)).where(Article.published_at.is_(None), *search)) or 0
    total = session.scalar(select(func.count(Article.id)).where(*criteria, *search)) or 0
    windows = {
        "previous_start": previous.isoformat(), "previous_end": (current - timedelta(days=1)).isoformat(),
        "current_start": current.isoformat(), "current_end": as_of.isoformat(),
    }
    result = {
        "schema_version": 2, "as_of": as_of.isoformat(), "window_days": days,
        "time_basis": "Publisher-reported publication timestamp (UTC)",
        "query": q, "windows": windows, "dated_articles_in_windows": total,
        "undated_articles_excluded": unknown, "sample_limit": limit, "truncated": total > limit,
        "method": "Descriptive counts of collected articles, not public opinion, event probability or coordination.",
        "warnings": ["Feed completeness, syndication and source independence are not verified."],
    }
    if unknown:
        result["warnings"].append(f"{unknown} matching articles lack a publication date and were excluded.")
    if as_of >= datetime.now(timezone.utc).date():
        result["warnings"].append("Current or future UTC date: collection window may be incomplete.")
    if total > limit:
        result.update(status="over_limit", topics={}, daily=[], sources=[], evidence=[], tone_counts={},
                      matched_source_status="unavailable", previous_total=None, current_total=None, observations=[], related_coverage=None, coverage_explorer=None, publisher_balance=None, quality=None)
        result["warnings"].append("Comparison suppressed: narrow the date range or search to fit the analysis limit.")
        return result

    rows = session.scalars(select(Article).options(joinedload(Article.source))
                           .where(*criteria, *search)
                           .order_by(Article.published_at.desc(), Article.id.desc())).all()
    records = [article_record(row) for row in rows]
    before, after = [], []
    dates = defaultdict(int)
    sources = defaultdict(lambda: {"previous": 0, "current": 0})
    for item in records:
        day = date.fromisoformat(item["published_at"][:10])
        side = "current" if day >= current else "previous"
        (after if side == "current" else before).append(item)
        dates[day.isoformat()] += 1
        source = sources[item["source_id"]]
        source.update(source_id=item["source_id"], source_name=item["source_name"])
        source[side] += 1

    common = {sid for sid, entry in sources.items() if entry["previous"] and entry["current"]}
    comparable_before = [x for x in before if x["source_id"] in common]
    comparable_after = [x for x in after if x["source_id"] in common]
    sufficient = (len(common) >= MIN_MATCHED_SOURCES
                  and min(len(comparable_before), len(comparable_after)) >= MIN_MATCHED_ARTICLES)
    count_topics = lambda items: Counter(t for item in items for t in item["topics"])
    matched_before, matched_after = count_topics(comparable_before), count_topics(comparable_after)
    raw = compare_windows([{"timestamp": x["published_at"], "topics": x["topics"]} for x in records], as_of, days)
    topics = raw["topics"]
    for topic, entry in topics.items():
        entry["current_share_pct"] = round(entry["current"] / len(after) * 100, 2) if after else None
        entry["previous_share_pct"] = round(entry["previous"] / len(before) * 100, 2) if before else None
        entry["matched_previous"] = matched_before[topic]
        entry["matched_current"] = matched_after[topic]
        entry["matched_share_change_pp"] = (
            round(100 * (matched_after[topic] / len(comparable_after)
                         - matched_before[topic] / len(comparable_before)), 2) if sufficient else None
        )
        entry["current_source_count"] = len({x["source_id"] for x in after if topic in x["topics"]})
        entry["evidence"] = [
            {key: x[key] for key in ("id", "title", "url", "source_name", "published_at", "matched_terms")}
            for x in after if topic in x["topics"]
        ][:5]

    balance = publisher_balanced(before, after, topics)
    quality = {"previous": quality_window(before, days), "current": quality_window(after, days),
               "method": "Observed coverage diagnostics only; missing days do not establish feed completeness."}
    if quality["current"]["unknown_publisher_articles"]:
        result["warnings"].append("Some current articles lack verified publisher grouping; feed counts do not establish independent corroboration.")
    if quality["current"]["unreviewed_source_articles"]:
        result["warnings"].append("Some current articles come from sources without recorded permission review.")
    tone_counts = Counter(
        x["tone"] if any(x["tone_hits"].values()) else "no_signal" for x in after)
    if not sufficient:
        result["warnings"].append("Matched-source share changes withheld: need ≥2 sources in both windows and ≥10 articles in each matched sample.")
    if not before:
        result["warnings"].append("No dated articles in the prior window; a new topic is not evidence of a new event.")
    if not after:
        result["warnings"].append("No dated articles in the current window; collection gaps cannot establish that events stopped.")
    if sufficient:
        result["warnings"].append("Matched-source shares reduce source-mix distortion, but cannot remove collection gaps or prove a statistically significant change.")
    observations = []
    if after and topics:
        top, entry = max(topics.items(), key=lambda pair: (pair[1]["current"], pair[0]))
        if entry["current"]:
            observations.append({
                "text": f"{top.title()} had the largest current keyword-matched coverage: "
                        f"{entry['current']} of {len(after)} articles across "
                        f"{entry['current_source_count']} registered sources.",
                "evidence": entry["evidence"],
            })
    if sufficient and topics:
        topic, value = max(topics.items(), key=lambda pair: abs(pair[1]["matched_share_change_pp"]))
        change = value["matched_share_change_pp"]
        if change:
            observations.append({
                "text": f"Among sources represented in both windows, {topic} had the largest absolute "
                        f"topic-share shift ({change:+.2f} percentage points). This is descriptive, not a prediction.",
                "evidence": value["evidence"],
            })
    if after:
        most = max(sources.values(), key=lambda item: item["current"])
        if most["current"] * 2 > len(after):
            observations.append({"text": f"Coverage is concentrated: {most['source_name']} supplied "
                                 f"{most['current']} of {len(after)} current articles.", "evidence": []})
    result.update(
        observations=observations, related_coverage=headline_coverage_groups(after, before),
        publisher_balance=balance, coverage_explorer=coverage_explorer(before, after), quality=quality,
        status="descriptive" if total else "no_data",
        previous_total=len(before), current_total=len(after), topics=topics,
        daily=[{"date": (previous + timedelta(days=i)).isoformat(),
                "articles": dates[(previous + timedelta(days=i)).isoformat()]} for i in range(2 * days)],
        sources=sorted(sources.values(), key=lambda x: (-x["current"], x["source_id"])),
        matched_source_status="descriptive" if sufficient else "insufficient_data",
        matched_source_count=len(common),
        matched_previous_total=len(comparable_before), matched_current_total=len(comparable_after),
        tone_counts=dict(sorted(tone_counts.items())), unclassified_current=sum(not x["topics"] for x in after),
        evidence=after[:50],
    )
    return result


def source_health(session: Session) -> dict:
    sources = session.scalars(select(Source).order_by(Source.id)).all()
    output = []
    for src in sources:
        base = select(CollectionRun).where(CollectionRun.source_id == src.id)
        latest = session.scalar(base.order_by(CollectionRun.id.desc()).limit(1))
        success = session.scalar(base.where(CollectionRun.status == "completed").order_by(CollectionRun.id.desc()).limit(1))
        count, dated = session.execute(select(func.count(Article.id), func.count(Article.published_at))
                                       .where(Article.source_id == src.id)).one()
        output.append({
            "id": src.id, "name": src.name, "url": src.url, "articles": count,
            "publisher": src.publisher, "source_kind": src.source_kind,
            "review_status": src.review_status, "permission_url": src.permission_url,
            "permission_note": src.permission_note, "reviewed_at": utc_stamp(src.reviewed_at).isoformat() if src.reviewed_at else None,
            "dated_articles": dated, "status": latest.status if latest else "not_collected",
            "last_attempt": utc_stamp(latest.started_at).isoformat() if latest else None,
            "last_success": utc_stamp(success.finished_at).isoformat() if success and success.finished_at else None,
            "last_new_articles": latest.inserted_count if latest else None,
            "last_found_articles": latest.found_count if latest else None,
            "error_kind": latest.error_kind if latest else None,
        })
    return {"sources": output, "legacy_unattributed_runs": session.scalar(
        select(func.count(CollectionRun.id)).where(CollectionRun.source_id.is_(None))) or 0}
