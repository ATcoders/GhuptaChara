# Local setup
Requires Python 3.11+. Windows: extract the ZIP and double-click `start_windows.bat` (not run on Windows in our Linux test environment).

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate
# macOS/Linux: source .venv/bin/activate
python -m pip install -e '.[dev]'
python -m alembic upgrade head
python -m app.cli seed-catalog
python -m pytest -q
python -m uvicorn app.main:app --reload --port 8000
```

Visit http://localhost:8000/command for the Command desk. The original coverage dashboard remains at http://localhost:8000/dashboard. Windows startup preloads the 35-source catalog. In Source health, review permitted sources and then click Collect approved sources. No manual RSS typing required. See [catalog](docs/SOURCE_CATALOG.md). See [ingestion](docs/INGESTION.md) to register and collect permission-reviewed feeds.
Set GC_DATABASE_URL in .env to override SQLite location. Do not commit credentials.
For an existing database, back it up before running the migration. No paid APIs are needed. See [research desk and source collection](docs/RESEARCH_DESK.md). For browser tests, install Playwright plus Chromium and set GC_BROWSER_TEST=1; see the audit report.

## Phase 1 upgrade (existing database)

Stop the application and collector, back up the SQLite database, and test the migration against a separate copy first. Preserve the old installation until verified.

```bash
python -m pip install -e ".[dev]"
python -m alembic upgrade head
python -m alembic check
python -m pytest -q
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Open http://127.0.0.1:8000/dashboard. Migration 0004 backfills topic, tone and lexical mentions; it does not infer legacy original URLs or skipped counts. For the opt-in 100k synthetic benchmark: Linux/macOS `GC_SCALE_TEST=1 python -m pytest -q -s tests/test_phase1_scale.py`; Windows CMD `set GC_SCALE_TEST=1` then `python -m pytest -q -s tests/test_phase1_scale.py`. See docs/PHASE1_AUDIT.md.

## Phase 2: optional collection worker

Manual mode is unchanged. Upgrade to the current migration head, record permission and explicitly schedule sources. For the separate PostgreSQL database, migration, web and worker Compose services, exact CLI commands and offline SQLite-to-PostgreSQL backup transfer, follow [Phase 2 setup](docs/PHASE2_COLLECTION.md). Never start multiple SQLite writers.

## Behind an HTTPS reverse proxy

Set GC_PUBLIC_ORIGIN in .env to your exact external HTTPS origin
(e.g. https://intelligence.example), alongside your strong GC_ACCESS_TOKEN in legacy mode, or named accounts in account mode.
Restart the application (recreate the app service for Compose).
Do not use the internal HTTP URL or a wildcard. The write guard continues to
enforce authentication and CSRF. See docs/SECURITY.md.

## Phase 3: monitoring desk

Follow [Phase 3 setup](docs/PHASE3_MONITOR.md) for additive migration 0006, watchlist CLI, story analysis and the alert inbox. After manual collection run `python -m app.monitor run --drain`, then visit http://127.0.0.1:8000/monitor.

## Phase 4: named accounts and approval workflow

Upgrade to migration 0007, create analyst and reviewer accounts with `python -m app.accounts add USER --role ROLE`, set `GC_AUTH_MODE=accounts` in .env and use http://127.0.0.1:8000/workflow. See [Phase 4 setup](docs/PHASE4_WORKFLOW.md) for all commands and role/approval rules.

## Phase 5

Upgrade to the current head (0009) with `python -m alembic upgrade head` after making a backup. See [English analysis, GDELT, official notice indexes, and optional YouTube preview](docs/PHASE5_ANALYSIS.md).

## Phase 6

Back up your database, run `python -m alembic upgrade head`, and `python -m app.monitor run --drain`. Open http://127.0.0.1:8000/visual. Named analyst accounts are required for location judgments and image checks. See [Phase 6 instructions](docs/PHASE6_VISUAL.md).

## v0.9: long-baseline coverage signals

No new schema migration. After the usual backup/install/upgrade, open http://127.0.0.1:8000/signals. Select a completed UTC date, period length and historical depth; collect sufficient approved-source data to build a comparable publisher panel. See [method and exact commands](docs/COVERAGE_SIGNALS.md).
