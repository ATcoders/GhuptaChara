# Phase 3 — monitoring desk (v0.5.0)

This is a review candidate for lawful public-source coverage monitoring, not a
verified intelligence assessment or a production agency deployment.

## Upgrade and run

Stop the web app and worker. Back up the actual database and test the following
against a separate copy before migrating the working database. Migration 0006 is
additive: existing collection, article, analysis and research data are untouched.
Stories are populated incrementally after the upgrade, not during migration.

```bash
python -m pip install -e ".[dev]"
python -m alembic upgrade head
python -m alembic check
python -m app.monitor add "India trade" --topic economy --place India --mode all
python -m app.monitor add "Maritime coverage" --phrase "shipping lanes" --phrase "port disruption"
python -m app.monitor list
python -m app.monitor run --drain
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Open http://127.0.0.1:8000/monitor (or use the Monitoring desk link on the existing
dashboard/research desk). The worker also performs one bounded analysis cycle
following due feed collection, even if no feed is due. A manual collection
does not automatically run analysis in manual-only mode; run the monitor CLI
after it finishes. For deployed PostgreSQL Compose installations use
`docker compose -f compose.postgres.yaml exec worker python -m app.monitor list`
and the equivalent commands above. Stop other SQLite writers for manual runs.
No paid API or model service is needed.

## Operator controls

The web monitoring desk and new API routes are read-only. Existing single-user
authentication and same-origin write safeguards remain in place; role-based
accounts and login throttling belong to Phase 4. Only a trusted database
operator can manage new watchlists, acknowledge alerts and run analysis:

```bash
python -m app.monitor edit 1 --min-reports 10 --min-publishers 4 --multiplier 4
python -m app.monitor disable 1
python -m app.monitor enable 1
python -m app.monitor ack 1
python -m app.monitor run --batch-size 500 --max-watchlists 20
```

Repeated rule flags are OR alternatives within a category. `--mode all` requires
one match per specified category; `any` accepts any category. Topics use stored
keyword analysis; places and organizations use known public institutional/place
mentions when recognized, otherwise literal case-insensitive headline/excerpt
search. Free phrases are literal substrings (including escaped SQL wildcard
characters); they are not entity disambiguation. Use only public-interest topics,
places and organizations; do not track people or identify private accounts.
`edit` replaces provided fields and retains other rule values. To clear a field,
replace all rules with `--rules-file path/to/rule.json`, for example:

```json
{"topics":["economy"],"places":["India"],"mode":"all","min_reports":10,
 "min_publishers":4,"multiplier":4,"window_hours":24,"baseline_windows":7,
 "min_baseline_active":3,"cooldown_hours":24}
```

The rules file is a local operator-controlled JSON object, not code. An edit
increments the rule revision, clears the current evaluation and resets the
active episode while retaining the cooldown timestamp and alert history.

## Method and evidence

**Story candidates.** Fixed-anchor English title-token Jaccard similarity
(minimum 0.65; four common terms, or three plus a common topic), with an anchor
time window of plus/minus 72 hours. Publication timestamps and collection
timestamps are never mixed in the same story. An explicit contradictory
numeric-title signal prevents matching some clearly distinct reports.
Membership is stored once per article; late inserts are not missed by an
ID watermark. Candidate search is capped at 200 anchors, with a flag when
truncated; titles with fewer than three useful terms remain singletons.
First/latest seen are collection times; anchor date basis is shown. Identical
normalized titles or meaningful exact excerpts are possible copy clues within a
story, not proof of syndication, factual equivalence or coordination. The
original link for every stored report is available through paged evidence.

**Coverage burst.** Defaults: at least five deduplicated matching reports, at
least three distinct permission-reviewed known publisher labels and at least
3 times the average count in the preceding seven equal 24-hour UTC windows.
At least three baseline windows must contain eligible reports. No zero-baseline
division or alert. Thresholds can be increased and windows configured.
Missing publication dates and future-dated records are excluded rather than
imputed. Exact normalized headline or meaningful excerpt duplicate components
are counted once per window; unreviewed or unknown publisher labels are
excluded from alert arithmetic. Operator-assigned group labels do not establish
actual editorial independence; absence of a near-duplicate match does not prove
independence either. Counts measure stored coverage, not underlying event
frequency, population sentiment, truth or statistical significance.

If the threshold is met, save the rule revision, current and baseline bounds,
bucket counts, ratio, inclusion/exclusion decisions, matched stored article
IDs and attributed snapshots. Each alert includes all matching dated records
(up to the scope cap), including excluded possible copies and unknown groups.
The snapshot excerpt is capped at 1,000 characters; the stored record link
provides the full stored excerpt. The burst stays active until a later adequate
evaluation falls below the threshold; repeated passes do not generate another
alert. A configurable cooldown also applies. Insufficient baseline never clears
the episode. Current watchlist match pages are a live replay, not a frozen
historical audit; only the alert inbox freezes its evidence.

**Selected official notices.** Configure both an approved, enabled official
HTTPS source ID and narrow explicit warning headline phrases:

```bash
python -m app.monitor add "India transport notices" --place India --official-source 7 --official-phrase "official warning"
```

Replace 7 with the actual source ID after reviewing its permission and official
identity. This path can alert without volume or historical baseline but still
requires watchlist criteria and a publisher timestamp in the current window.
It is deduplicated by source/headline/excerpt/publication day. It does not
verify the warning's accuracy or urgency. "Immediate" means the next evaluation
of that watchlist, not real-time delivery. No email or webhook is configured;
delivery is the dashboard inbox. Optional external delivery remains deferred.

## Operational limits

Default 500 pending articles and 20 enabled watchlists per cycle (least recently
evaluated first); one analysis transaction is serialized across workers so
duplicates and partial alert writes are avoided. No network calls are made
inside this transaction. A broad watchlist exceeding 10,000 matching records
in its current and baseline scope suppresses the burst rather than presenting
partial counts. The selected official notice path has a separate 1,000-record
cap. Narrow broad rules and monitor assessment statuses. Manual `--drain`
processes the article backlog and rotates evaluated watchlists; it does not
guarantee that every enabled watchlist was evaluated in one invocation.
Source changes or late collection can alter live replays. Story memberships
are historical algorithmic candidates; no automatic recomputation after article
edits in this increment. No calibrated accuracy figures, ownership inference,
live publisher availability, private user data, or cross-platform engagement.

## Read-only API

- GET /api/v1/monitor/status
- GET /api/v1/stories?min_reports=2&offset=0&limit=30&q=trade
- GET /api/v1/stories/{id}/articles
- GET /api/v1/watchlists
- GET /api/v1/watchlists/{id}/matches?period=current
- GET /api/v1/alerts?unread=true
- GET /api/v1/alerts/{id}/evidence?period=baseline
- GET /api/v1/articles/{id}

Evidence supports offset/limit pagination. With production authentication use
the existing analyst credentials; do not expose private data, database ports,
or credentials.

## Verification commands

```bash
python -m pytest -q
python -m ruff check app tests migrations
python -m alembic check
python -m pip install -e ".[dev,browser]"
python -m playwright install chromium
GC_BROWSER_TEST=1 python -m pytest -q tests/test_browser.py
GC_SCALE_TEST=1 python -m pytest -q -s tests/test_phase1_scale.py
```

For PostgreSQL integration use a **dedicated empty test database** and set
`GC_TEST_POSTGRES_URL`, then run `python -m pytest -q tests/test_phase2_postgres.py`.
GitHub Actions runs Python 3.11/3.12, browser, PostgreSQL and container tests.
On Windows CMD set environment variables with `set NAME=value` before commands.
Tests use synthetic source data and exercise migration from a populated copy,
not the user's actual database. Live feeds, publisher independence, alert
precision/recall, workload sizing for many large watchlists, enterprise
authentication and real-world operational deployment remain unverified.

Local acceptance run (Python 3.12, Linux, Chromium; 30 December 2026):
99 passed, 1 skipped (dedicated PostgreSQL service not available locally), two
upstream dependency deprecation warnings. Both browser acceptance flows
(desktop/mobile) passed. Existing 100,001-row synthetic migration took 16.896 s;
three 100,000-dated-record 90-day brief runs took 2.146 s, 1.504 s and 2.491 s.
These are brief timings, not story-clustering or watchlist throughput claims.
Ruff and migration checks were clean. See the pull request for CI results.
