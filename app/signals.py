"""Publisher-matched robust coverage shifts, not event or population predictions."""
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from math import ceil
from statistics import median
from urllib.parse import urlencode

from sqlalchemy import func, select

from app.brief import utc_stamp
from app.intelligence import ANALYSIS_VERSION, TOPICS
from app.models import Article, ArticleTopic, Source
from app.stories import copy_keys
from app.watchlists import reviewed_publisher

METHOD = "publisher-panel-median-mad-v1"
MAX_RECORDS = 100_000
MAX_PUBLISHERS = 200
MIN_UNITS = 10
MIN_PUBLISHERS = 3
MIN_CHANGE_PP = 10
MIN_MEMBER_CHANGE_PP = 5
MIN_ROBUST_SCORE = 3
SCALE_FLOOR_PP = 2


@dataclass
class Item:
    publisher: str | None
    period: int
    topics: set[str]
    day: date
    representative: int | None = None


@dataclass
class Bucket:
    parents: dict[int, int] = field(default_factory=dict)
    keys: dict[tuple[str, str], int] = field(default_factory=dict)
    days: set[date] = field(default_factory=set)
    units: dict[int, set[str]] = field(default_factory=dict)

    def root(self, i):
        # Iterative path compression avoids deep recursion and insertion-order bias.
        while self.parents[i] != i:
            self.parents[i] = self.parents[self.parents[i]]
            i = self.parents[i]
        return i

    def add(self, i, item, title, summary):
        self.parents[i] = i
        self.days.add(item.day)
        headline, excerpt = copy_keys(title, summary or "")
        keys = [("headline", headline)] + ([("excerpt", excerpt)] if excerpt else [])
        for key in keys:
            if key in self.keys:
                left, right = self.root(i), self.root(self.keys[key])
                self.parents[max(left, right)] = min(left, right)
            self.keys.setdefault(key, i)

    def finish(self, items):
        for i in self.parents:
            representative = self.root(i)
            items[i].representative = representative
            self.units.setdefault(representative, set()).update(items[i].topics)


def period_bounds(as_of, days, history):
    if not (date(1971, 1, 1) <= as_of < datetime.now(timezone.utc).date()
            and as_of <= date(2099, 12, 31) and 1 <= days <= 14 and 4 <= history <= 8):
        raise ValueError("Choose a completed UTC date (1971–2099), 1–14 period days and 4–8 prior periods.")
    start = as_of + timedelta(days=1-days*(history+1))
    return [start+timedelta(days=days*i) for i in range(history+2)]


def snapshot_transaction(session):
    if not session.in_transaction() and session.get_bind().dialect.name == "postgresql":
        session.connection(execution_options={"isolation_level": "REPEATABLE READ"})
    connection = session.connection()
    if connection.dialect.name == "sqlite" and not connection.connection.driver_connection.in_transaction:
        connection.exec_driver_sql("BEGIN")


def evidence_url(as_of, days, history, **kwargs):
    return "/api/v1/signals/evidence?" + urlencode(dict(as_of=as_of.isoformat(), days=days, history=history, **kwargs))


def prepare(session, as_of, days, history):
    bounds = period_bounds(as_of, days, history)
    snapshot_transaction(session)
    start, end = (datetime.combine(d, datetime.min.time(), timezone.utc) for d in (bounds[0], bounds[-1]))
    filters = [Article.published_at >= start, Article.published_at < end]
    total = session.scalar(select(func.count(Article.id)).where(*filters))
    scope = {"as_of": as_of.isoformat(), "days": days, "history": history, "method_version": METHOD,
             "dated_records": total, "record_limit": MAX_RECORDS, "publisher_limit": MAX_PUBLISHERS,
             "scope_evidence_url": evidence_url(as_of, days, history, population="all"),
             "periods": [{"index": i, "start": d.isoformat(), "end": (bounds[i+1]-timedelta(days=1)).isoformat()}
                         for i, d in enumerate(bounds[:-1])]}
    if total > MAX_RECORDS:
        return {**scope, "status": "scope_too_large", "reason": "Too many dated records; shorten the period. No partial trend."}, None
    publishers = {s.id: reviewed_publisher(s) for s in session.scalars(select(Source))}
    topics = defaultdict(set)
    for i, label in session.execute(select(ArticleTopic.article_id, ArticleTopic.value)
                                   .join(Article, Article.id==ArticleTopic.article_id).where(*filters)):
        topics[i].add(label)
    items = {}
    buckets = {}
    seen_publishers = set()
    for row in session.execute(select(Article.id, Article.source_id, Article.published_at, Article.title,
                                      Article.summary, Article.analysis_version).where(*filters)
                               .order_by(Article.id).execution_options(yield_per=500)):
        publisher = publishers.get(row.source_id)
        day = utc_stamp(row.published_at).date()
        period = (day-bounds[0]).days // days
        item = Item(publisher, period, topics.get(row.id, set()), day)
        items[row.id] = item
        if not publisher:
            continue
        if row.analysis_version != ANALYSIS_VERSION:
            raise ValueError("Stored analysis is stale. Migrate/reanalyse before screening coverage.")
        seen_publishers.add(publisher)
        if len(seen_publishers) > MAX_PUBLISHERS:
            return {**scope, "status": "scope_too_large", "reason": "Too many reviewed publisher labels; no partial trend."}, None
        key = (publisher, period)
        if key not in buckets:
            buckets[key] = Bucket()
        buckets[key].add(row.id, item, row.title, row.summary)
    for bucket in buckets.values():
        bucket.finish(items)
        # No longer needed for aggregation or drilldown.
        bucket.keys.clear()
        bucket.parents.clear()
    min_days = ceil(days/2)
    eligible = []
    diagnostics = []
    for publisher in sorted(seen_publishers):
        periods = []
        for i in range(history+1):
            bucket = buckets.get((publisher, i))
            n = len(bucket.units) if bucket else 0
            active = len(bucket.days) if bucket else 0
            periods.append({"index": i, "units": n, "active_days": active,
                            "sufficient": n >= MIN_UNITS and active >= min_days,
                            "evidence_url": evidence_url(as_of, days, history, period=i,
                                                         publisher=publisher, population="all")})
        accepted = all(p["sufficient"] for p in periods)
        if accepted:
            eligible.append(publisher)
        diagnostics.append({"publisher": publisher, "eligible": accepted, "periods": periods})
    scope.update(status="descriptive" if len(eligible)>=MIN_PUBLISHERS else "insufficient_data",
                 eligible_publishers=len(eligible), observed_reviewed_publishers=len(seen_publishers),
                 excluded_unreviewed_records=sum(x.publisher is None for x in items.values()),
                 excluded_incomplete_publisher_records=sum(x.publisher is not None and x.publisher not in eligible
                                                           for x in items.values()),
                 duplicate_records=sum(x.representative is not None and x.representative!=i for i,x in items.items()),
                 publisher_diagnostics=diagnostics,
                 thresholds={"min_publishers": MIN_PUBLISHERS, "min_units_per_period": MIN_UNITS,
                             "min_active_days_per_period": min_days, "min_change_pp": MIN_CHANGE_PP,
                             "min_publisher_change_pp": MIN_MEMBER_CHANGE_PP,
                             "min_agreement_fraction": 2/3, "min_robust_score": MIN_ROBUST_SCORE,
                             "scale_floor_pp": SCALE_FLOOR_PP})
    return scope, (items, buckets, set(eligible))


def build_signals(session, as_of, days=7, history=6):
    result, data = prepare(session, as_of, days, history)
    result.update(topics=[], method=(
        "Equal-weight topic share for the same reviewed publisher labels in every period. Exact normalized headline "
        "or meaningful exact excerpt components are collapsed within each publisher and period; their topics are unioned. "
        "Historical median and scaled median absolute deviation (MAD), with a floor, and cross-publisher directional "
        "agreement screen shifts. This is a heuristic, not a p-value, event probability, source independence or public sentiment. "
        "Publisher labels and record availability are not proof of reporting completeness; live drilldowns can change."))
    if result["status"] != "descriptive":
        return result
    _, buckets, eligible = data
    eligible = sorted(eligible)
    # Precompute denominators and topic counts, rather than rescan every record per topic.
    counts = {k: Counter(t for labels in b.units.values() for t in labels)
              for k,b in buckets.items() if k[0] in eligible}
    for topic in sorted(TOPICS):
        shares = {g: [100*counts[g,i][topic]/len(buckets[g,i].units) for i in range(history+1)] for g in eligible}
        balanced = [sum(shares[g][i] for g in eligible)/len(eligible) for i in range(history+1)]
        center = median(balanced[:-1])
        mad = median(abs(x-center) for x in balanced[:-1])
        delta = balanced[-1]-center
        score = delta/max(SCALE_FLOOR_PP, 1.4826*mad)
        direction = 1 if delta>0 else -1
        member_deltas = {g: shares[g][-1]-median(shares[g][:-1]) for g in eligible}
        agreeing = sum(direction*v>=MIN_MEMBER_CHANGE_PP for v in member_deltas.values())
        flag = ("increase" if direction>0 else "decrease") if (
            abs(delta)>=MIN_CHANGE_PP and abs(score)>=MIN_ROBUST_SCORE and agreeing>=ceil(2*len(eligible)/3)) else "none"
        periods = [{"index": i, "share_pct": round(p, 3),
                    "matching_units": sum(counts[g,i][topic] for g in eligible),
                    "all_units": sum(len(buckets[g,i].units) for g in eligible),
                    "evidence_url": evidence_url(as_of, days, history, period=i, topic=topic),
                    "denominator_url": evidence_url(as_of, days, history, period=i)}
                   for i,p in enumerate(balanced)]
        result["topics"].append({"topic": topic, "flag": flag, "baseline_median_pct": round(center,3),
                                 "baseline_mad_pp": round(mad,3), "current_share_pct": round(balanced[-1],3),
                                 "change_pp": round(delta,3), "robust_score": round(score,3),
                                 "agreeing_publishers": agreeing, "current_units": periods[-1]["matching_units"],
                                 "publishers": [{"publisher": g, "change_pp": round(member_deltas[g],3),
                                                 "period_shares_pct": [round(v,3) for v in shares[g]]}
                                                for g in eligible], "periods": periods})
    result["topics"].sort(key=lambda t: (t["flag"]=="none", -abs(t["change_pp"]), t["topic"]))
    return result


def signal_evidence(session, as_of, days, history, *, period=None, topic=None, publisher=None,
                    population="cohort", offset=0, limit=50):
    if period is not None and not 0<=period<=history:
        raise ValueError("Period outside selected history")
    if topic is not None and topic not in TOPICS:
        raise ValueError("Unknown topic")
    result, data = prepare(session, as_of, days, history)
    if data is None:
        return {**result, "records": [], "total_records": None, "matching_units": None}
    items, buckets, eligible = data
    matching, units = [], set()
    for i, item in items.items():
        if (period is not None and item.period!=period or publisher is not None and item.publisher!=publisher
                or population=="cohort" and item.publisher not in eligible):
            continue
        labels = (buckets[item.publisher,item.period].units[item.representative]
                  if item.representative is not None else item.topics)
        if topic and topic not in labels:
            continue
        matching.append(i)
        if item.representative is not None:
            units.add(item.representative)
    page = sorted(matching, reverse=True)[offset:offset+limit]
    from app.aggregate import records
    captured = {r["id"]: r for r in records(session, [Article.id.in_(page)], limit)} if page else {}
    return {"status": result["status"], "method_version": METHOD, "total_records": len(matching),
            "matching_units": len(units), "offset": offset, "limit": limit,
            "population": population, "records": [
                {"article": captured[i], "period": items[i].period, "publisher": items[i].publisher,
                 "eligible": items[i].publisher in eligible, "representative_id": items[i].representative,
                 "duplicate": items[i].representative is not None and items[i].representative!=i,
                 "unit_topics": sorted(buckets[items[i].publisher,items[i].period].units[items[i].representative]
                                       if items[i].representative is not None else items[i].topics)}
                for i in page],
            "notice": "Live evidence from the current database. Unreviewed rows have no analysis unit; duplicate component "
                      "membership and topic unions do not establish identical events."}
