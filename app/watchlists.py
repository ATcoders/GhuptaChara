"""Public-interest watchlist rules and durable, evidence-backed descriptive alerts."""
from datetime import timedelta
from collections import defaultdict
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from sqlalchemy import and_, or_, select
from sqlalchemy.orm import joinedload

from app.brief import article_record
from app.coverage import ALIASES
from app.intelligence import TOPICS
from app.models import Alert, AlertEvidence, Article, ArticleMention, ArticleTopic, Source
from app.scheduling import aware
from app.stories import copy_keys, digest

MATCH_LIMIT = 10000
OFFICIAL_LIMIT = 1000


class Rules(BaseModel):
    model_config = ConfigDict(extra="forbid")
    topics: list[str] = Field(default_factory=list, max_length=20)
    places: list[str] = Field(default_factory=list, max_length=20)
    organizations: list[str] = Field(default_factory=list, max_length=20)
    phrases: list[str] = Field(default_factory=list, max_length=20)
    mode: Literal["any", "all"] = "any"
    min_reports: int = Field(5, ge=5, le=1000)
    min_publishers: int = Field(3, ge=3, le=100)
    multiplier: float = Field(3.0, ge=3, le=100)
    window_hours: int = Field(24, ge=1, le=168)
    baseline_windows: int = Field(7, ge=3, le=30)
    min_baseline_active: int = Field(3, ge=1, le=30)
    cooldown_hours: int = Field(24, ge=1, le=168)
    official_sources: list[int] = Field(default_factory=list, max_length=20)
    official_phrases: list[str] = Field(default_factory=list, max_length=20)

    @field_validator("topics", "places", "organizations", "phrases", "official_phrases")
    @classmethod
    def validate_terms(cls, terms):
        clean = []
        for term in terms:
            term = " ".join(term.split())
            if not 2 <= len(term) <= 200 or any(ord(c) < 32 for c in term):
                raise ValueError("Terms must contain 2–200 printable characters")
            clean.append(term.casefold())
        return sorted(set(clean))

    @field_validator("official_sources")
    @classmethod
    def source_ids(cls, ids):
        if any(x <= 0 for x in ids):
            raise ValueError("Official source IDs must be positive")
        return sorted(set(ids))

    @model_validator(mode="after")
    def validate_rule(self):
        if not (self.topics or self.places or self.organizations or self.phrases):
            raise ValueError("Provide at least one watchlist criterion")
        if set(self.topics) - set(TOPICS):
            raise ValueError("Unknown topic; use configured topic names")
        if self.min_publishers > self.min_reports or self.min_baseline_active > self.baseline_windows:
            raise ValueError("Publisher and baseline thresholds exceed their denominators")
        if bool(self.official_sources) != bool(self.official_phrases):
            raise ValueError("Select both official sources and explicit warning headline phrases")
        return self


ALIASES_CASEFOLD = {name.casefold(): name for name in ALIASES}


def literal(term, title_only=False):
    title = Article.title.icontains(term, autoescape=True)
    return title if title_only else or_(title, Article.summary.icontains(term, autoescape=True))


def named(term):
    if term in ALIASES_CASEFOLD:
        return select(ArticleMention.article_id).where(ArticleMention.article_id == Article.id,
                   ArticleMention.value == ALIASES_CASEFOLD[term]).exists()
    return literal(term)


def matching_predicate(rule):
    groups = []
    if rule.topics:
        groups.append(select(ArticleTopic.article_id).where(ArticleTopic.article_id == Article.id,
                                                           ArticleTopic.value.in_(rule.topics)).exists())
    for terms, helper in ((rule.places, named), (rule.organizations, named), (rule.phrases, literal)):
        if terms:
            groups.append(or_(*(helper(t) for t in terms)))
    return and_(*groups) if rule.mode == "all" else or_(*groups)


def reviewed_publisher(source):
    label = (source.publisher or "").strip()
    if (source.review_status == "approved" and label and source.permission_url and source.permission_note
            and source.url.startswith("https://")):
        return " ".join(label.casefold().split())
    return None


def approved_official(source):
    return reviewed_publisher(source) is not None and source.source_kind == "official" and source.enabled


def validate_selected_sources(session, rule):
    if rule.official_sources:
        for sid in rule.official_sources:
            row = session.get(Source, sid)
            if row is None or not approved_official(row):
                raise ValueError("Immediate warnings require selected, permission-reviewed official HTTPS sources")


def bounds(rule, now):
    window = timedelta(hours=rule.window_hours)
    return now - window * (rule.baseline_windows + 1), now - window, window


def capture(row):
    item = article_record(row)
    # Snapshot enough to replay attribution; full stored excerpt remains at article ID.
    item["excerpt"] = item["excerpt"][:1000]
    return item


def scan_matches(session, rule, now):
    baseline_start, current_start, window = bounds(rule, now)
    query = select(Article).options(joinedload(Article.source)).where(
        Article.published_at >= baseline_start, Article.published_at <= now, matching_predicate(rule)
    ).order_by(Article.published_at, Article.id).limit(MATCH_LIMIT + 1).execution_options(yield_per=250)
    matches = []
    # Dedup exact title or meaningful exact excerpt per equal-width bucket.
    fingerprints = defaultdict(dict)
    counts, reviewed, duplicate_counts, raw = defaultdict(int), defaultdict(set), defaultdict(int), defaultdict(int)
    parents = {}

    def root(id):
        while parents[id] != id:
            parents[id] = parents[parents[id]]
            id = parents[id]
        return id
    for row in session.scalars(query):
        if len(matches) == MATCH_LIMIT:
            return {"status": "scope_too_large", "as_of": now.isoformat(), "match_limit": MATCH_LIMIT,
                    "reason": "Matching scope exceeded the processing bound; no burst alert or partial statistics."}, []
        published = aware(row.published_at)
        period = "current" if published >= current_start else "baseline"
        bucket = 0 if period == "current" else int((published - baseline_start) // window)
        key = (period, bucket)
        publisher = reviewed_publisher(row.source)
        raw[period] += 1
        duplicate_of = None
        exclusion = None
        if not publisher:
            exclusion = "publisher_unreviewed_or_unknown"
        else:
            title_key, excerpt_key = copy_keys(row.title, row.summary or "")
            keys = [("title", title_key)] + ([("excerpt", excerpt_key)] if excerpt_key else [])
            # Union duplicate components, including later records bridging two prior keys.
            parents[row.id] = row.id
            for fp in keys:
                if fp in fingerprints[key]:
                    a, b = root(row.id), root(fingerprints[key][fp])
                    parents[max(a, b)] = min(a, b)
                fingerprints[key].setdefault(fp, row.id)
        matches.append({"article_id": row.id, "period": period, "bucket": bucket, "included": exclusion is None,
                        "duplicate_of_id": duplicate_of, "exclusion": exclusion, "publisher_group": publisher,
                        "captured_article": capture(row)})
    for match in matches:
        if not match["included"]:
            continue
        key = (match["period"], match["bucket"])
        representative = root(match["article_id"])
        if representative != match["article_id"]:
            match.update(included=False, duplicate_of_id=representative, exclusion="possible_duplicate")
            duplicate_counts[match["period"]] += 1
        else:
            counts[key] += 1
            reviewed[match["period"]].add(match["publisher_group"])
    current = counts[("current", 0)]
    baseline = sum(v for (period, _), v in counts.items() if period == "baseline")
    active = sum(bool(counts[("baseline", b)]) for b in range(rule.baseline_windows))
    enough_baseline = baseline > 0 and active >= rule.min_baseline_active
    ratio = current * rule.baseline_windows / baseline if baseline else None
    qualified = enough_baseline and current >= rule.min_reports and len(reviewed["current"]) >= rule.min_publishers and ratio >= rule.multiplier
    metrics = {"status": "qualified" if qualified else "below_threshold" if enough_baseline else "insufficient_baseline",
               "as_of": now.isoformat(), "current_start": current_start.isoformat(), "baseline_start": baseline_start.isoformat(),
               "window_hours": rule.window_hours, "baseline_windows": rule.baseline_windows,
               "current_reports": current, "baseline_reports": baseline,
               "current_raw_matches": raw["current"], "baseline_raw_matches": raw["baseline"],
               "current_duplicate_candidates": duplicate_counts["current"], "baseline_duplicate_candidates": duplicate_counts["baseline"],
               "current_publisher_groups": sorted(reviewed["current"]), "baseline_publisher_groups": sorted(reviewed["baseline"]),
               "baseline_bucket_counts": [counts[("baseline", b)] for b in range(rule.baseline_windows)],
               "baseline_active_windows": active, "baseline_mean": round(baseline / rule.baseline_windows, 3),
               "volume_ratio": round(ratio, 3) if ratio is not None else None,
               "ratio_baseline_adequate": enough_baseline,
               "method": "Reviewed known publisher labels, conservative duplicate exclusion, publisher independence not proven. Collected coverage only."}
    return metrics, matches


def make_alert(session, watch, kind, digest_key, now, metrics, reason, evidence):
    existing = session.scalar(select(Alert.id).where(Alert.dedupe_key == digest_key))
    if existing is not None:
        return False
    alert = Alert(watchlist_id=watch.id, kind=kind, dedupe_key=digest_key, created_at=now,
                  rule_snapshot={"watchlist": watch.name, "revision": watch.revision, "rules": watch.rules},
                  metrics=dict(metrics), reason=reason)
    session.add(alert)
    session.flush()
    # Insert frozen evidence membership without ORM-loading the full collection.
    from sqlalchemy import insert
    for i in range(0, len(evidence), 500):
        session.execute(insert(AlertEvidence), [{"alert_id": alert.id, **x} for x in evidence[i:i+500]])
    return True


def official_alerts(session, watch, rule, now):
    if not rule.official_sources:
        return 0, False
    _, current_start, _ = bounds(rule, now)
    query = select(Article).options(joinedload(Article.source)).where(
        Article.source_id.in_(rule.official_sources), Article.published_at >= current_start,
        Article.published_at <= now, matching_predicate(rule), or_(*(literal(t, True) for t in rule.official_phrases))
    ).order_by(Article.published_at.desc(), Article.id.desc()).limit(OFFICIAL_LIMIT + 1)
    rows = session.scalars(query).all()
    if len(rows) > OFFICIAL_LIMIT:
        return 0, True
    n = 0
    for row in rows:
        if not approved_official(row.source):
            continue
        headline_key, excerpt_key = copy_keys(row.title, row.summary or "")
        day = aware(row.published_at).date().isoformat()
        key = digest(f"official:{watch.id}:{row.source_id}:{headline_key}:{excerpt_key}:{day}")
        phrases = [x for x in rule.official_phrases if x in row.title.casefold()]
        if not phrases:
            continue
        evidence = [{"article_id": row.id, "period": "current", "bucket": 0, "included": True,
                     "duplicate_of_id": None, "exclusion": None, "publisher_group": reviewed_publisher(row.source),
                     "captured_article": capture(row)}]
        metrics = {"matched_warning_phrases": phrases, "official_source_id": row.source_id,
                   "published_at": aware(row.published_at).isoformat(), "as_of": now.isoformat(), "reports": 1}
        n += int(make_alert(session, watch, "official_notice", key, now, metrics,
                           "Selected reviewed official source and configured headline phrase matched. Read the original notice; urgency or accuracy is not independently verified.",
                           evidence))
    return n, False


def evaluate_watchlist(session, watch, now):
    rule = Rules.model_validate(watch.rules)
    metrics, evidence = scan_matches(session, rule, now)
    alerts = 0
    if metrics["status"] == "qualified":
        cooldown_ok = not watch.last_burst_at or now >= aware(watch.last_burst_at) + timedelta(hours=rule.cooldown_hours)
        if not watch.burst_active and cooldown_ok:
            key = digest(f"burst:{watch.id}:{watch.revision}:{now.isoformat()}")
            if make_alert(session, watch, "coverage_burst", key, now, metrics,
                          "Watchlist coverage met minimum distinct-report, reviewed publisher-group and historical-volume thresholds. "
                          "A descriptive coverage change, not independent corroboration, a prediction or public sentiment.", evidence):
                watch.burst_active = True
                watch.last_burst_at = now
                alerts += 1
        metrics["episode_active"] = watch.burst_active
        metrics["cooldown_active"] = not cooldown_ok
    elif metrics["status"] == "below_threshold":
        watch.burst_active = False
    # Incomplete/insufficient baseline evaluation must not reset active episodes.
    official_count, official_limited = official_alerts(session, watch, rule, now)
    metrics["official_scope_limited"] = official_limited
    watch.assessment = metrics
    watch.last_evaluated_at = now
    return alerts + official_count
