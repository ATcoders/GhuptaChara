# Phase 2 — scheduled collection and operational health (v0.4)

## What changed

Collection remains manual by default. A separate worker automatically collects only
registered, enabled, explicitly scheduled, permission-reviewed public HTTPS feeds.
No accounts are automated, no access controls bypassed, no paid API required.
Existing sources stay enabled for manual use; migration 0005 does **not** enable
scheduling. A paused, disabled or unapproved source cannot be asynchronously
collected by the worker.

### Register, review and schedule a source

Replace all example URLs and notes with an actual publisher's permission-reviewed
feed and terms. Never schedule the example domains or assume a publicly visible
page permits scraping, redistribution or commercial use.

```bash
python -m pip install -e ".[dev]"
python -m alembic upgrade head
python -m alembic check
python -m app.cli add-source "Publisher" "https://publisher.example/rss" --interval 1800
python -m app.cli list-sources
python -m app.cli review-source 1 --publisher "Publisher" --kind news --permission-url "https://publisher.example/terms" --permission-note "Record your actual review of permitted access and usage" --confirm-permission
python -m app.cli test-source 1
python -m app.cli enable-source 1 --schedule
python -m app.cli health
```

The test command fetches and parses the approved feed without storing articles
or saving validators. It records a test run and respects shared host limits.
Schedule after successful validation. Set intervals from 300 to 86,400 seconds;
the default is 1,800 (30 minutes). Increment intervals to honour stricter
publisher terms. Editing an interval applies to future run calculations; it does
not advance an already-set due time. To change a feed URL after any collection or
test, register a new source and disable the old one to retain attribution.

```bash
python -m app.cli edit-source 1 --name "Publisher world" --interval 3600
python -m app.cli disable-source 1
python -m app.cli enable-source 1
python -m app.cli enable-source 1 --schedule
python -m app.cli health --recover
```

Enable without --schedule restores manual-only use. Disabling retains articles,
runs and permissions; a source cannot be edited/disabled while a claim is active
(retry once it completes or stale recovery has finished). Dashboard source review
can approve or pause sources; scheduling is configured by trusted local CLI.
Manual dashboard collection is still permission-reviewed and subject to a
one-minute source cooldown plus durable host and failure cooldowns.
The legacy local CLI manual collect permits explicitly configured unreviewed
feeds for compatibility; operator must ensure permission, or use --approved-only.

For a single local test worker, with the web application and other collectors
stopped:

```bash
python -m app.worker --local-sqlite --once
python -m app.worker --local-sqlite --poll-seconds 30
```

Press Ctrl+C to stop. SQLite is not the multi-writer deployment. Use PostgreSQL
for the separate deployed app and worker services.

## PostgreSQL deployment and existing data

The original compose.yaml remains the SQLite/manual deployment and its existing
data volume is not replaced or deleted. The new compose.postgres.yaml contains
the PostgreSQL 16 database, a one-shot Alembic migration, the app and a separate
collection worker. PostgreSQL has no published host port; the app binds to
127.0.0.1:8000. Keep both GC_ACCESS_TOKEN and GC_POSTGRES_PASSWORD secret.
Generate separate random hex values with `python -c "import secrets; print(secrets.token_hex(32))"`
and place them in the ignored .env file (no quotes needed for hex). The hex
password avoids URL escaping issues in the Compose database URL.

For a fresh PostgreSQL installation:

```bash
docker compose -f compose.postgres.yaml up -d --build
docker compose -f compose.postgres.yaml ps
docker compose -f compose.postgres.yaml logs worker
docker compose -f compose.postgres.yaml exec worker python -m app.cli list-sources
```

Open http://127.0.0.1:8000/dashboard; Basic auth username analyst and configured
GC_ACCESS_TOKEN. Use CLI commands inside the container via
`docker compose -f compose.postgres.yaml exec worker python -m app.cli ...`.
The worker starts idle until explicitly scheduled approved sources are configured.
Stop the old SQLite deployment before binding the same port.

For existing SQLite data, stop all old writers, keep a separate backup
(including any SQLite WAL data; perform a coordinated offline backup), migrate
the **backup** to the current migration head (0008 for v0.7), and verify it before transferring. Do not point this
command at your only database. Set GC_DATABASE_URL to the backup file during the
following migration, e.g. Windows CMD:

```bat
set GC_DATABASE_URL=sqlite:///D:/backup/ghuptachara-copy.db
python -m alembic upgrade head
python -m alembic check
python -m app.cli health --recover
set GC_DATABASE_URL=
```

From a directory containing another copy named ghuptachara-copy.db (and the
project Compose file), run the following while the app and worker remain stopped.
Use an empty PostgreSQL database. The transfer refuses active/running leases,
wrong schema versions and nonempty targets, copies all model tables and IDs
in one transaction, verifies row counts, and adjusts serial sequences.

```bash
docker compose -f compose.postgres.yaml up -d db
docker compose -f compose.postgres.yaml run --rm --build migrate
docker compose -f compose.postgres.yaml run --rm --no-deps -v "./ghuptachara-copy.db:/backup/copy.db:ro" app python -m app.db_transfer /backup/copy.db
docker compose -f compose.postgres.yaml up -d --build
```

On Windows CMD, use an absolute bind path such as
`-v "%CD%/ghuptachara-copy.db:/backup/copy.db:ro"`.
Confirm article/run/dossier counts and inspect a known report after transfer;
retain the original offline backup. The transfer is explicit, not automatic
or destructive. If import fails, review the error and leave the prior DB intact.
PostgreSQL target uniqueness limits and data quality can reject incompatible
legacy records rather than silently discarding them.

## Politeness and coordination

- Source claims and the running run row are committed atomically before fetching.
  All actual collectors (manual and scheduled, including test-source) use these
  durable claims. Lease duration is five minutes. The final transaction fences
  ownership before storing results, so an expired/recovered worker cannot
  overwrite its successor. A worker's SIGTERM stops new claims after current
  work; failed/abandoned attempts are recovered on a later worker cycle.
- Per-host reservations persist in the database (www alias conservatively
  shares a bucket). At least five seconds between request reservations,
  including each validated redirect hop. Short same-host redirect waits
  remain inside the total download deadline; competing or long-cooldown
  requests defer without counting as source failures. Publisher-specific
  stricter limits still require operator configuration/review.
- Last successful HTTP ETag/Last-Modified values are sent only for the exact
  validated URL where they were obtained. A legitimate 304 completes a run
  without XML parsing or inserts. Unsolicited 304 fails safely; validators
  never cross to a different redirect target. Malformed/oversize header
  values are ignored. The conditional state changes only after successful
  ingestion, not after parse errors or probes.
- Honour Retry-After delta seconds and HTTP-date; 429/503 without usable
  advice use a conservative shared one-minute host cooldown. Exponential
  source backoff doubles from the configured interval and caps at 24 h;
  a longer publisher-provided Retry-After takes precedence. Successful
  collections (including 304) reset failure streaks. Host deferrals do not
  increment the streak. Scheduling uses UTC; keep host clocks synchronized.
- Health flags: repeated_failures (3+ consecutive failures), no_new_articles
  (since last inserted article or first successful empty feed, at least
  max(24 h, 3 configured intervals)), stale_run (running beyond five minutes),
  crash_recovered (latest attempt was abandoned). These are operational
  diagnostics, not judgments about publishers or geopolitical activity.
  The worker logs health flags each cycle. Dashboard and CLI expose
  next-run, cooldown, failure streak, HTTP status and record counts.
- Crash recovery cannot promise exactly-once network requests if a machine
  crashes after a publisher responds; it prevents stale result commits,
  and article uniqueness still deduplicates canonical URLs. Cross-publisher
  story clustering is Phase 3. More than one writer requires PostgreSQL;
  cross-process validation is tested by the dedicated PostgreSQL CI job.

## Local verification

Python 3.12, SQLite, controlled HTTP fixtures, real Chromium. Full suite with
browser and 100k scale test enabled: **76 passed, 1 skipped** (PostgreSQL requires
a dedicated integration service). Two dependency deprecation warnings only.
Ruff and Alembic check clean. The previous 0004 copy migration preserves reviewed
source metadata and known failure history without scheduling any old sources.
The 100,001-row synthetic copy also migrates; the 100,000 dated-row brief remains
complete (measured in the latest local full run: 2.380, 1.703, 1.643 seconds).
The new phase tests cover opt-in scheduling, manual/scheduled contention,
simultaneous atomic claims, 304, scoped validators, 429 and 48-hour retry,
shared host reservation, crash fencing/recovery, no-new flags and CLI lifecycle.

```bash
python -m pytest -q tests/test_phase2.py tests/test_migrations.py
python -m ruff check app tests migrations
python -m alembic check
```

Real PostgreSQL and Compose acceptance ran in GitHub Actions at code commit d3683d3788e0ebb44e6200537522b620e27e5e39: all six jobs passed (Python 3.11, Python 3.12 including scale, Chromium, real PostgreSQL migration/transfer and concurrent claims/host reservation, SQLite container smoke and PostgreSQL Compose app/worker smoke). The local runner lacks PostgreSQL server and Docker; these particular checks were verified remotely. Tests use synthetic records and controlled HTTP responses.
Live publishers, actual operator data and stricter source-specific rate limits
are not certified. No claim of agency production readiness or field accuracy.

## HTTPS reverse proxy compatibility fix

The earlier same-origin check failed valid HTTPS writes when the app received
HTTP internally. The regression reproduced a 403 before the fix. Configure
GC_PUBLIC_ORIGIN to the exact browser-facing HTTPS origin; both Compose files
pass the optional environment variable through. The existing explicit
X-GC-Write guard and authentication remain required. Unrelated origins, HTTP
downgrades, different ports, duplicate/malformed origins, spoofed forwarded
headers and cross-site fetch metadata are rejected. Non-browser clients retain
the explicit-header contract. See SECURITY.md for deployment details. The
actual user's reverse-proxy service was not available for live testing.

Final local rerun including the proxy fix: **89 passed, 1 skipped**
(dedicated PostgreSQL service only), browser and 100k scale enabled;
Ruff and Alembic check clean. No Phase 3 work was performed.
