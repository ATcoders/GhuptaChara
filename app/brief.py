"""Publication-date, sample-aware analyst brief for collected public news."""
from datetime import date, datetime, timedelta, timezone

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from urllib.parse import urlsplit
from app.aggregate import aggregate, links, scope_filters
from app.intelligence import ANALYSIS_VERSION
from app.coverage import entity_kind
from app.models import Article, CollectionRun, DiscoveryRecord, Source
from app.narratives import headline_coverage_groups
from app.source_catalog import catalog_details

MIN_MATCHED_ARTICLES = 10
MIN_MATCHED_SOURCES = 2


def utc_stamp(stamp):
    return stamp.replace(tzinfo=timezone.utc) if stamp.tzinfo is None else stamp.astimezone(timezone.utc)


def article_record(row: Article) -> dict:
    return {
        "id": row.id, "title": row.title, "url": row.canonical_url,
        "source_id": row.source_id, "source_name": row.source.name,
        "source_domain": urlsplit(row.canonical_url).hostname or "", "excerpt": row.summary or "",
        "publisher": row.source.publisher, "source_kind": row.source.source_kind,
        "source_review_status": row.source.review_status, "mentions": sorted(x.value for x in row.mention_links),
        "entities": [{"name": x.value, "kind": entity_kind(x.value)} for x in sorted(row.mention_links, key=lambda x: x.value)],
        "connector_kind": row.source.connector_kind,
        "published_at": utc_stamp(row.published_at).isoformat() if row.published_at else None,
        "collected_at": utc_stamp(row.collected_at).isoformat(),
        "first_seen_at": utc_stamp(row.first_seen_at).isoformat() if row.first_seen_at else None,
        "content_sha256": row.content_sha256,
        "topics": sorted(x.value for x in row.topic_links), "tone": row.tone,
        "analysis_version": row.analysis_version, "original_url": row.original_url,
        "tone_hits": {"positive": row.positive_hits, "negative": row.negative_hits},
        "matched_terms": row.matched_terms,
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
    previous, current, _end = window_bounds(as_of, days)
    # SQLite's legacy driver does not begin a read transaction for SELECT.
    # Hold a consistent read snapshot across all aggregate and evidence queries.
    if not session.in_transaction() and session.get_bind().dialect.name == "postgresql":
        session.connection(execution_options={"isolation_level": "REPEATABLE READ"})
    connection = session.connection()
    if connection.dialect.name == "sqlite" and not connection.connection.driver_connection.in_transaction:
        connection.exec_driver_sql("BEGIN")
    unknown = session.scalar(select(func.count(Article.id)).where(*scope_filters(as_of, days, q, "undated"))) or 0
    result = aggregate(session, as_of, days, q, limit)
    before, after = result.pop("before"), result.pop("after")
    p, c = result["previous_total"], result["current_total"]
    total = p + c
    sufficient = result["matched_source_status"] == "descriptive"
    warnings = ["Feed completeness, syndication and source independence are not verified.",
                ("Counts cover all matching stored records. Evidence previews and headline similarity are bounded. "
                "Drill-down links query current stored records, not an immutable snapshot.")]
    if unknown:
        warnings.append(f"{unknown} matching articles lack a publication date and were excluded.")
    if as_of >= datetime.now(timezone.utc).date():
        warnings.append("Current or future UTC date: collection window may be incomplete.")
    if result["quality"]["current"]["unknown_publisher_articles"]:
        warnings.append("Some current articles lack verified publisher grouping; feed counts do not establish independent corroboration.")
    if result["quality"]["current"]["unreviewed_source_articles"]:
        warnings.append("Some current articles come from sources without recorded permission review.")
    if not sufficient:
        warnings.append("Matched-source share changes withheld: need ≥2 sources in both windows and ≥10 articles in each matched sample.")
    if not p:
        warnings.append("No dated articles in the prior window; a new topic is not evidence of a new event.")
    if not c:
        warnings.append("No dated articles in the current window; collection gaps cannot establish that events stopped.")
    if sufficient:
        warnings.append("Matched-source shares reduce source-mix distortion, but cannot remove collection gaps or prove a statistically significant change.")
    observations = []
    topics = result["topics"]
    if c and topics:
        top, entry = max(topics.items(), key=lambda pair: (pair[1]["current"], pair[0]))
        if entry["current"]:
            observations.append({"text": f"{top.title()} had the largest current keyword-matched coverage: "
                                 f"{entry['current']} of {c} articles across {entry['current_source_count']} registered sources.",
                                 "evidence": entry["evidence"], "drilldown": entry["drilldown"]})
    if sufficient and topics:
        topic, value = max(topics.items(), key=lambda pair: abs(pair[1]["matched_share_change_pp"]))
        change = value["matched_share_change_pp"]
        if change:
            observations.append({"text": f"Among sources represented in both windows, {topic} had the largest absolute "
                                 f"topic-share shift ({change:+.2f} percentage points). This is descriptive, not a prediction.",
                                 "evidence": value["evidence"], "drilldown": value["drilldown"]})
    if c:
        most = max(result["sources"], key=lambda item: item["current"])
        if most["current"] * 2 > c:
            observations.append({"text": f"Coverage is concentrated: {most['source_name']} supplied "
                                 f"{most['current']} of {c} current articles.",
                                 "evidence": [], "drilldown": most["drilldown"]})
    result.update(schema_version=3, analysis_version=ANALYSIS_VERSION, as_of=as_of.isoformat(), window_days=days,
                  time_basis="Publisher-reported publication timestamp (UTC)", query=q,
                  windows={"previous_start": previous.isoformat(), "previous_end": (current - timedelta(days=1)).isoformat(),
                           "current_start": current.isoformat(), "current_end": as_of.isoformat()},
                  dated_articles_in_windows=total, undated_articles_excluded=unknown, sample_limit=limit,
                  truncated=False, status="descriptive" if total else "no_data",
                  method="Descriptive database counts of collected articles, not public opinion, event probability or coordination.",
                  warnings=warnings, observations=observations,
                  drilldown={side: links(as_of, days, q, side) for side in ("both", "previous", "current", "undated")},
                  related_coverage=headline_coverage_groups(after, before, min(250, limit)))
    return result


def source_health(session: Session) -> dict:
    sources = session.scalars(select(Source).order_by(Source.id)).all()
    output = []
    now = datetime.now(timezone.utc)
    from app.scheduling import LEASE_SECONDS
    for src in sources:
        base = select(CollectionRun).where(CollectionRun.source_id == src.id)
        latest = session.scalar(base.order_by(CollectionRun.id.desc()).limit(1))
        success = session.scalar(base.where(CollectionRun.status == "completed").order_by(CollectionRun.id.desc()).limit(1))
        count, dated = session.execute(select(func.count(Article.id), func.count(Article.published_at))
                                       .where(Article.source_id == src.id)).one()
        discoveries, last_discovery = session.execute(select(func.count(DiscoveryRecord.id), func.max(DiscoveryRecord.collected_at))
                                                        .where(DiscoveryRecord.source_id == src.id)).one()
        last_new = session.scalar(select(func.max(Article.collected_at)).where(Article.source_id == src.id))
        if src.connector_kind != "rss":
            last_new = last_discovery
        first_success = session.scalar(select(func.min(CollectionRun.finished_at)).where(
            CollectionRun.source_id == src.id, CollectionRun.status == "completed"))
        stalled_from = last_new or first_success
        flags = []
        if src.failure_count >= 3:
            flags.append("repeated_failures")
        if stalled_from and now - utc_stamp(stalled_from) >= timedelta(seconds=max(86400, 3 * src.interval_seconds)):
            flags.append("no_new_articles" if src.connector_kind == "rss" else "no_new_discoveries")
        if latest and ((latest.status == "running" and now - utc_stamp(latest.started_at) >= timedelta(seconds=LEASE_SECONDS))
                       or latest.error_kind == "WorkerCrash"):
            flags.append("stale_run" if latest.status == "running" else "crash_recovered")
        output.append({
            "id": src.id, "name": src.name, "url": src.url, "articles": count,
            "catalog": catalog_details(src.url),
            "publisher": src.publisher, "source_kind": src.source_kind, "connector_kind": src.connector_kind,
            "review_status": src.review_status, "permission_url": src.permission_url,
            "permission_note": src.permission_note, "reviewed_at": utc_stamp(src.reviewed_at).isoformat() if src.reviewed_at else None,
            "dated_articles": dated, "discovery_records": discoveries, "status": latest.status if latest else "not_collected",
            "last_attempt": utc_stamp(latest.started_at).isoformat() if latest else None,
            "last_success": utc_stamp(success.finished_at).isoformat() if success and success.finished_at else None,
            "last_new_articles": latest.inserted_count if latest else None,
            "last_found_articles": latest.found_count if latest else None,
            "last_skipped_articles": latest.skipped_count if latest else None,
            "error_kind": latest.error_kind if latest else None,
            "enabled": src.enabled, "schedule_enabled": src.schedule_enabled, "interval_seconds": src.interval_seconds,
            "next_run_at": utc_stamp(src.next_run_at).isoformat() if src.next_run_at else None,
            "retry_not_before": utc_stamp(src.retry_not_before).isoformat() if src.retry_not_before else None,
            "failure_count": src.failure_count, "health_flags": flags,
            "last_new_at": utc_stamp(last_new).isoformat() if last_new else None,
            "last_run_id": latest.id if latest else None,
            "last_page_fingerprint": latest.page_fingerprint if latest else None,
            "last_page_changed": latest.page_changed if latest else None,
            "last_http_status": latest.http_status if latest else None,
            "last_trigger": latest.trigger if latest else None,
        })
    return {"sources": output, "legacy_unattributed_runs": session.scalar(
        select(func.count(CollectionRun.id)).where(CollectionRun.source_id.is_(None))) or 0}
