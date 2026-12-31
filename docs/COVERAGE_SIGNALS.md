# Coverage signals (v0.9) — audit increment

This desk screens unusually large changes in **collected English-language public-news coverage**. It does not infer actual event probability, population opinion, coordination, publisher independence, or future developments. The existing two-window brief and configured watchlist alerts are unchanged. No model, paid API, new migration or network action is required.

## Operate

Upgrade/install as usual, after backing up the database:

```console
python -m pip install -e ".[dev]"
python -m alembic upgrade head
python -m alembic check
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Open http://127.0.0.1:8000/signals. Choose the last completed UTC day, 1–14 days per period and 4–8 previous periods. Default: 7 days and 6 previous periods. Every period is of equal length. The current day is deliberately excluded. Collect sufficient dated articles from at least three separately labelled, permission-reviewed HTTPS publisher sources. Do not invent missing records or dates to obtain a signal. When coverage is sparse the screen withholds flags.

Inspect flagged topic cards, the prior period series, numerator and denominator evidence, and publisher-by-publisher directional changes. Expand the publisher coverage panel to see why a group was excluded. The evidence pane shows original articles, stored IDs, duplicate representatives, eligibility and pagination. The JSON link returns the same live calculation. Because source review and records may change, these are live analyses; use the existing human approval workflow for frozen released reports.

## Algorithm: publisher-panel-median-mad-v1

1. Select all dated articles in the requested UTC period scope, refusing scopes above 100,000 records or above 200 reviewed publisher labels rather than returning a partial trend. Undated/discovery leads are not used. A source needs current approval, nonempty publisher label, permission record and an HTTPS feed URL. Normalize label case and whitespace. Labels are operator-assigned, not proof of independent ownership.
2. Inside each publisher and period, collapse transitively linked identical normalised headline or identical meaningful (12+ words) excerpt keys into text units. The lowest stored record ID is the representative; topics are the **union** of component record labels. Preserve every original record in the evidence view. This reduces one publisher's duplicate-driven volume but does not identify all syndication, paraphrases or duplicate events across publishers.
3. Form a fixed panel of labels that have at least 10 distinct text units and observed publication records on at least half of the calendar days in **every** period (rounded up). Require at least three eligible labels. Publication activity is not proof feeds were complete. Ineligible publishers and missing review metadata are shown separately rather than treated as zero coverage.
4. For every supported topic and period, calculate topic-unit / all-unit share within each eligible publisher, then take the equal-weight mean over the **same** publishers. Topics can overlap; shares need not sum to 100%. Pooled raw record totals are not the equal-weight denominator; every group and period has its own evidence.
5. Let M be the median of previous balanced shares and MAD their median absolute deviation. Compute D = current balanced share − M (percentage points), and S = D / max(2 percentage points, 1.4826 × MAD). Also compare each publisher's current share to its own historical median.
6. Flag an increase/decrease only when |D| ≥ 10 percentage points, |S| ≥ 3, and at least two-thirds of the panel labels shift in the same direction by ≥ 5 percentage points. A large shift from only one label is insufficient. A zero-MAD baseline uses the stated floor rather than a division by zero. The heuristic score is **not** a calibrated z-score, p-value, accuracy, confidence probability or causal conclusion. These initial numeric thresholds are deliberately conservative and must be calibrated with independent longitudinal data before operational use.

The API and UI expose the full calculation, sample bounds, period-level raw record counts, duplicate unit IDs, panel eligibility and method version. Each evidence request recomputes against a consistent current database snapshot (SQLite read transaction or PostgreSQL repeatable-read when started by the API). Changes between separate requests are possible. The two-slot process-local screen concurrency gate avoids unbounded concurrent scans; use deployment-level throttling for multiple web processes.

## API

- GET `/api/v1/signals?as_of=2024-01-15&days=1&history=4`.
- GET `/api/v1/signals/evidence?as_of=2024-01-15&days=1&history=4&period=4&topic=security`. Optional publisher label, population=cohort (default) or all, offset, limit (max 200). Period indexes start at 0; last is the current period. Evidence includes every matching raw record, not just its duplicate representative. The matching unit count excludes unreviewed records.
- Existing login/host checks apply. No write endpoints. Stale reviewed stored analysis is refused.
- Upload hardening in this increment: image request body streaming is capped at 30 seconds alongside the existing 5 MiB limit, decode caps and concurrent-slot caps.

## Tests and limitations

```console
python -m pytest -q tests/test_signals.py tests/test_phase6.py
python -m pytest -q
python -m ruff check app tests migrations
python -m alembic check
GC_SCALE_TEST=1 python -m pytest -q -s tests/test_signal_scale.py
```

Windows CMD: set `GC_SCALE_TEST=1` separately. Browser tests: install `.[dev,browser]`, then `python -m playwright install chromium` and set `GC_BROWSER_TEST=1` (see SETUP.md). GitHub CI also runs the PostgreSQL and Compose/worker acceptance jobs.

Local 100,000-row synthetic one-process SQLite test: 2.588 s screening and 2.039 s exact paginated evidence retrieval, with 10 eligible publishers and 16,000 current matching units. These are measured fixture results from one environment, not an SLA. Synthetic cases cover historical outliers, flat baseline, consistent increases/decreases, one-publisher shifts, missing coverage/permissions, duplicate components across feeds, stale labels and scope/input bounds.

Existing frozen curated topic fixtures (30 headlines) and English challenge fixtures (50) were replayed with the current keyword-v3 classifier. Micro-F1 was 1.000 on both; keyword-v2 scored 0.9737 and 0.5714 respectively. These were development fixtures, **not independent accuracy estimates**. Neither the keyword model nor existing stored analysis was changed. Independent analyst labels, sustained live source collection, historical data completeness, deployment security/retention and real-world outcome validation remain open.

### Regression audit

The v0.8 main commit completed all six GitHub CI jobs (Python 3.11/3.12, browser, PostgreSQL, container smoke and PostgreSQL Compose); the same code locally passed 129 tests with six optional tests skipped. v0.9's final local default suite passed **139 tests, 8 optional skips**, with the extra 100k screening test passed separately. Ruff, JavaScript syntax, dependency consistency and Alembic schema check on a copied existing SQLite database passed. Two dependency deprecation warnings remain in pytest. The existing tests exercise:

| Surface | Regression evidence |
| --- | --- |
| RSS/Atom/RDF, SSRF, malformed feeds, redirects, deadlines, rate limits, ETags and collection leases | test_collector, test_collector_failures, test_phase1, test_phase2, test_security |
| Stored dated analysis, export, trend/brief accuracy, citations and historical migration | test_intelligence, test_trends, test_phase1, test_migrations, test_analyst_workflow |
| Clusters, watchlists, deduplication, alert evidence and thresholds | test_phase3 |
| Accounts, approval, roles, audit history and CSRF including reverse proxy | test_phase4, test_security |
| English context, explicit locations/organisations and permitted discovery | test_phase5 |
| Visual map, graph, cited location confidence and local image checks | test_phase6 |
| Robust coverage screening, duplicate attribution, panel gating and exact drill-down | test_signals, test_signal_scale |

This is a software regression and synthetic scenario audit, not an independent security penetration test or a test using real operational intelligence. This workspace's Chromium binary, Docker and PostgreSQL service are unavailable; new browser/real PostgreSQL/Compose verification is delegated to the repository's CI, not claimed as local success.
