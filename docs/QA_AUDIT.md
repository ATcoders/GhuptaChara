# Analyst acceptance audit — 2026-12-29

**Verdict:** improved, functional local analyst pilot. Not an agency-certified
or enterprise-ready release. Tests use controlled fictional public-news records,
not evidence of present geopolitical events.

## Baseline findings and remediation

| Finding | Priority | Fix / evidence |
| --- | --- | --- |
| Publication dates ignored; old content could distort trends | Critical | Parse RSS/Atom published dates as UTC, exclude unknown dates from windows, preserve old records |
| Latest-collected sample selected before date filtering | Critical | SQL filters on publication window before analysis; suppress over-limit comparisons |
| Changing source mix exaggerates raw volume | High | Comparable-source topic share, explicit denominators and minimum sample gates |
| HTML excerpts and tracking-link duplicates | High | Clean text, filter unsafe links, normalize common tracking query/fragment components |
| Source errors not attributable | High | Migration adds source ID and safe error kind; show latest attempt/success and counts |
| Dashboard lacked trend chart, evidence detail and source health | High | Actual interactive analyst workspace with filters, daily volume, related headlines and evidence |
| Export insufficient for review | High | Source, date, excerpt, topic and matched terms CSV; date-window brief JSON |
| No browser interaction tested | High | Desktop/mobile acceptance test plus CI browser job |
| Keyword engine mistook generic intelligence for AI | Medium | Phrase-based technology matching, plural variants; additional humanitarian and energy categories |
| Inline-script exposure | Medium | Dashboard-specific script-hash CSP, safe text rendering, safe external links |

## Local tests actually executed

- Baseline: 25 tests passed before changes, demonstrating tests alone missed
  analytical flaws. Manual baseline probe showed no publication date and HTML
  retained in the parsed data.
- Updated: **39 tests passed**, including the real Chromium desktop/mobile
  browser acceptance test; Python 3.12. Browser includes login/unauthenticated
  access, report generation, topic evidence disclosure, empty-state handling,
  paginated search, CSV and JSON downloads, source failures and responsive
  viewport. No page-script errors observed.
- Ruff lint passed after fixing one import-style violation.
- Alembic fresh migration and schema check passed. Legacy migration test
  seeded 0001 database and preserved original source, article and collection
  run on upgrade; unknown timestamps and legacy source attribution remain unknown.
- HTTP fixture cases: normal feed response, redirect refusal, HTTP 429 and
  oversize feed handling passed. No live publisher test implied.
- Scenario: 31 synthetic records; 28 in two target windows (10 prior, 18
  current), one undated excluded and two out-of-window. Economy topic raw
  counts 4→16 (+300%), matched-feed topic share 40→80% (+40 percentage points).
  Two common feeds; a third only in current window. Search with sparse and
  empty data, low cap and boundaries verified.
- Controlled one-process SQLite benchmark: 5,000 short synthetic article
  records across ten sources, report built in ~0.404 s on this workspace.
  Over-limit suppression ~0.003 s. Not a concurrency, sustained-load or
  production SLA measurement.
- Two non-failing dependency deprecation warnings (AnyIO pytest alias and
  Starlette TestClient httpx support) remain.

## Reproduce

```bash
python -m pip install -e '.[dev,browser]'
python -m pytest -q
python -m ruff check app tests migrations
python -m alembic upgrade head
python -m alembic check
python -m playwright install chromium
GC_BROWSER_TEST=1 python -m pytest -q
```

PowerShell: set `$env:GC_BROWSER_TEST = "1"` before the last command.
If Chromium is already installed, optionally set `GC_CHROMIUM_PATH` to the
binary path. On Linux, Playwright may require `install --with-deps chromium`.

## Open release gates

- Live feeds: official source discovery pages checked. Feed payload downloads
  were unavailable here; no live uptime, permission-for-commercial-use or
  coverage completeness is asserted. Use the source onboarding checklist.
- ML: no independent annotated evaluation corpus or trained local model.
  Keyword tone cannot determine stance or opinion; near-headline grouping is
  imperfect. Human review mandatory.
- Operations: no deployed live instance, no multi-tenant RBAC, no full
  threat model/penetration test or multi-user load benchmark. Use isolated
  trusted single-operator setup until these are addressed.
- Analytics: counts are about observed collection only; matched feeds do not
  guarantee publisher independence or full coverage. Topic thresholds are
  heuristic and not statistical confidence. URLs are deduplicated on ingestion,
  but existing historic tracking variants and syndicated content can remain.

See [analyst method](ANALYST_METHOD.md) for the prioritized next phase and
[development tracker](../ROADMAP.md).
