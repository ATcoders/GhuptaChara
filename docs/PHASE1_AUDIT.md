# Phase 1 verification — v0.3 candidate (30 December 2026)

Reviewed against the user-supplied audit of 059f7c5, implemented on the later
private main base c4d9ce016630011c27126a4703a6f6521d809704.
This phase is a deterministic English-language public-news analyst pilot,
not an operational intelligence-agency accreditation or field-accuracy claim.

## Audit disposition

| No. | Baseline finding | Change and evidence |
| --- | --- | --- |
| 1 | Four required spelling/compound examples failed. | Added explicit common forms; regression tests cover floods, cyberattack, data centre and import/export. |
| 2 | Keyword matching ignored most context. | Clause-local matching, occurrence-level false-phrase exclusions and short negation scope; mixed/no-signal separated. Not semantic understanding. |
| 3 | Fetch already preceded the write transaction, but a run was not visible during fetch; error created a separate row. | Commit running row first, update same ID on completion or failure. Second writer and partial rollback tested. |
| 4 | Body-loop deadline did not cover DNS/header/TLS waits. | Total 30-second wall-clock deadline; bounded worker slots, operation timeout, connected-socket shutdown on timeout. Slow DNS and actual local trickle fixture tested. |
| 5 | All redirects refused. | Up to 3 relative/absolute public hops, address validation and pinning per hop; reject loops, private addresses, HTTP downgrade and missing Location. |
| 6 | RDF feed not parsed. | RSS 1.0 RDF item and dc:date parsing. No invented dates. |
| 7 | Link variants did not match. | Separate indexed matching key with same normalized title and registered source/publisher guard; canonical/original link retained; preserve distinct path case/query. |
| 8 | Comparisons above 5,000 rows were suppressed. | 0004 backfills stored topic, mention, tone, evidence terms and version; SQL aggregates full dated windows. 100k-row regression below. |
| 9 | Overview returned neutral for no matches. | Unified no_signal in stored analysis, API, brief and CSV. |
| 10 | Invalid/over-cap entries disappeared. | Valid/new/skipped accounting and health/UI display; historic/unavailable skipped counts remain null/unknown. |

Removed unused narrative and daily-topic helpers; the bounded headline review
and SQL daily topic counts are now the production paths. Added paginated
metric-specific evidence queries and dashboard links, including prior/current,
daily, source, topic, intersection, tone and coverage-gap records. Headline
similarity results contain current and similar prior source evidence, not
coordination conclusions. Existing network and output safeguards retained.
Report schema 3 changes the old limit parameter to bound previews, not counts.

## Recorded local verification

- Baseline: editable install, migration to 0003, 49 tests passed / 1 browser
  test skipped, Ruff and Alembic check clean.
- First regression run on the unchanged baseline: 12 failures out of 12
  (tests/test_phase1.py at the initial red stage).
- Final local run: **66 passed**, no skips, in 39.70 s, with browser and
  scale test explicitly enabled. Two dependency deprecation warnings
  (AnyIO pytest plugin / Starlette TestClient), not failures.
- Python 3.12, SQLite, actual Chromium desktop (1366×900) and mobile
  (390×844) browser flow, including 90-day view, metric drill-down,
  pagination, source review, CSV/JSON export, dossier and frozen review.
- Ruff app/tests/migrations: clean.
- Alembic upgrade head from 0003 and alembic check: clean; 0001–0003
  unchanged. Original 0001 migration regression still passes.
- 100,001 **synthetic** legacy rows on a copied 0003 SQLite database:
  100,000 dated plus one genuinely undated. Final run migration time
  **13.271 s**. Three 90-day comparative brief measurements:
  **1.891 s, 1.957 s, 1.975 s**. 50,000 articles per window; economy
  25,000 per window; all 100,000 included, 180 daily buckets, 50 recent
  preview records. Exact counts, topic and mention intersections, original
  canonical URL, legacy run, unknown date, and old database version verified.
  Timings are one local test environment; not a throughput or SLA promise.

Reproduce:

```bash
python -m pip install -e '.[dev,browser]'
python -m alembic upgrade head
python -m alembic check
python -m ruff check app tests migrations
GC_SCALE_TEST=1 GC_BROWSER_TEST=1 python -m pytest -q -s
```

Install the Playwright Chromium browser first (`python -m playwright install chromium`);
set GC_CHROMIUM_PATH if using a preinstalled compatible executable. Windows
CMD: set GC_SCALE_TEST=1 and GC_BROWSER_TEST=1 separately, then run pytest.

## Limits and pending acceptance

- The user's real local database and publisher permission records were not
  available. The migration was exercised against a synthetic copy of the prior
  schema; back up and test the actual operator database before upgrading.
- Live publisher RSS/RDF/Atom downloads, publisher permissions/completeness,
  production network controls and independent field evaluation remain unverified.
  HTTP fixtures and a local slow server are not live feed certification.
- Docker not available locally; repository container CI may independently
  verify the build. Remote CI status should be checked on the pull request.
- Classification is a small English lexicon with limited negation/exceptions,
  not a calibrated sentiment, claim verification or target-specific stance engine.
- Duplicate variants may still escape matching when titles change or publisher
  grouping is missing; no destructive historical merge or alternative-link log.
  A matching key is a candidate guard, not a proof of identical content.
- SQLite remains for a single operator. Multiple collectors, cross-process
  leases, scheduling, ETag/304 handling, retry backoff and PostgreSQL writer
  deployment are Phase 2. Database query drill-down links reflect current
  records and may not reproduce old frozen counts after changes; preserved
  snapshot data and captured evidence are checksummed, not a frozen full census.
- No identity profiling, influence bots, access bypass or paid API integration.

**Phase 1 candidate ready for review. Stop for owner approval before Phase 2.**
