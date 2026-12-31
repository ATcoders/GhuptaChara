# Phase 5 — English analysis and permitted discovery

English only for this increment. Hindi/Hinglish and optional AI/LLM integration remain deferred; the default needs no external model or paid API.

## Upgrade and run

Back up the database and stop web/worker processes before migrating. Run from repository root:

```console
python -m pip install -e ".[dev,browser]"
python -m alembic upgrade head
python -m alembic check
python -m pytest -q
python -m ruff check app tests migrations
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Migration 0008 adds connector identity, discovery records and notice-index fingerprints, and reclassifies stored articles in 1,000-row batches with keyword-v3. It preserves titles, original links, publication/collection times, first-seen timestamps, content hashes, and existing captured snapshots. Historical approved reports, alerts and story membership are not silently rewritten. Downgrade refuses if discovery sources or records would lose provenance. Existing RSS sources remain RSS, with schedules unchanged. For a SQLite-to-PostgreSQL copy, upgrade both to the current head (0009 for v0.8) first.

## English analysis v3

- Contextual multi-label topic recognition; added terms for cyber incidents, diplomacy, macroeconomics, climate, energy and humanitarian affairs; compound phrases, local exclusions and scoped negation. Matched words and phrases remain visible as evidence.
- Expanded explicit public place and institution vocabulary (cities, countries, waterways, international organisations and agencies). Full names are case-insensitive; acronyms case-sensitive; longer overlapping mentions take priority. These are mentions, not geolocation, identity, relationships, entity sentiment or verification.
- The dashboard's brief, evidence, trends, exports and watchlists now use the current model on stored articles. Publication date, not collection or discovery time, determines time windows. Labelled article tone is a lexical signal, not public opinion.
- No personal profiling, covert collection, engagement bots or model-generated factual claims.

### Evaluation

Run both models against the *same* labels:

```console
python -m app.evaluate evaluation/curated_topics.jsonl --compare
python -m app.evaluate evaluation/english_challenge.jsonl --compare
```

Measured on the synthetic development/regression sets (not held-out or independently human-labelled):

| Set | Model | Micro precision | Micro recall | Micro F1 | Exact topic set |
| --- | --- | ---: | ---: | ---: | ---: |
| Existing 30 | v2 | 100% | 94.87% | 97.37% | 93.33% |
| Existing 30 | v3 | 100% | 100% | 100% | 100% |
| New 50 | v2 | 74.29% | 46.43% | 57.14% | 38% |
| New 50 | v3 | 100% | 100% | 100% | 100% |

The new set was intentionally used when developing v3; perfect scores do **not** establish field accuracy. JSON output includes individual errors, support and per-topic metrics. No human-labelled data was available; the independently labelled holdout remains required before claiming accuracy.

To prepare an actual review on collected, approved articles:

```console
python -m app.label_sample --limit 100 --seed 42 > english_blinded.jsonl
```

This samples from at most the latest 5,000 approved records; use separate time/source strata and reserve a final independent holdout. Keep the sample private and handle rights according to the source terms. Two reviewers independently read the title/excerpt and original link where permitted; fill `labels` (list of any combination of geopolitics, security, economy, technology, climate, energy, humanitarian, or an empty list) and `annotator` (a reviewer alias). Use adjudication for disagreements; don't show model labels before annotation. Record sample date, review criteria, disagreement and adjudication in a separate evaluation report. Do not use the evaluation set for rule tuning.

```console
python -m app.evaluate english_blinded.jsonl --compare --require-human-labels
```

The tool checks declared reviewer and source fields, not whether a human actually labelled them. Keep the labelled set, cohort, model version and labels fixed across comparisons.

## Source connectors

GDELT and official notice-index pages are **discovery**, not dated article collection. Each stores original link/title, actual collection time, source and content fingerprint (GDELT may supply its discovery time). Publication time remains unknown. A separate table prevents an aggregator link from suppressing a later publisher RSS article or becoming an independent corroboration. Discovery leads are searchable and paginated on the dashboard, or via authenticated `GET /api/v1/discoveries?q=trade&limit=20&offset=0`. Topics and mentions are computed against each stored lead at read time and versioned. Lead results are excluded from dated briefs, story clustering, alert baselines and article CSV. The existing RSS export and evidence tools remain unchanged.

Links are not followed. Before retaining or sharing any data, review terms, attribution, licensing, retention, and organisational policy for the source; permission is recorded per source and must be confirmed by the operator, not assumed by the software. Do not use authenticated or restricted sources. Examples below are command templates, not assertions that a publisher has granted permission; replace review notes and placeholders only after actually reviewing.

### GDELT DOC 2.0

Public API documentation: https://blog.gdeltproject.org/gdelt-doc-2-0-api-debuts/

```console
python -m app.connector_cli add-gdelt "Trade policy leads" "trade policy" --permission-url "https://blog.gdeltproject.org/gdelt-doc-2-0-api-debuts/" --permission-note "REPLACE WITH YOUR ACTUAL TERMS AND RIGHTS REVIEW" --confirm-permission
python -m app.cli list-sources
python -m app.cli test-source SOURCE_ID
python -m app.cli collect --source-id SOURCE_ID --approved-only
```

Uses one bounded English ArtList query for the preceding 24 hours (maximum 50, no pagination). Non-English/unknown-language, malformed, private-address and over-limit entries are counted as skipped. GDELT's `seendate` represents discovery, not publication. Original publisher URLs are evidence leads; the GDELT source is never assigned an independent publisher group. No article content is scraped.

### Official notice-index watcher

```console
python -m app.connector_cli add-page "Official notices" "https://OFFICIAL-HOST/notices" --publisher "PUBLIC INSTITUTION" --permission-url "https://OFFICIAL-HOST/terms" --permission-note "REPLACE WITH ACTUAL PERMISSION, RETENTION AND ATTRIBUTION REVIEW" --confirm-permission
python -m app.cli test-source SOURCE_ID
python -m app.cli collect --source-id SOURCE_ID --approved-only
```

Register English-language institutional indexes only. Supports simple UTF-8 HTML index pages with a `<main>` landmark, with up to 250 named same-origin HTTPS anchor links. It observes new links and changes in the bounded URL/title set (fingerprint on each successful run); title changes on already collected URLs are flagged by the fingerprint but do not rewrite historical lead records. It does not render JS, inspect images, crawl linked pages, scrape full text, or infer date from page markup. It cannot detect all notice-body changes, removals beyond the cap or hidden/dynamic content.

Every live check reads the same origin's robots.txt through the pinned, size- and deadline-limited fetch path. It respects user-agent groups, longest matching wildcard rules and supported crawl delays; missing, malformed, unsupported, redirected or disallowing rules fail closed. No redirect is followed for these connectors; register the final reviewed HTTPS URL. It honours the existing database host throttle and Retry-After. A crawl delay beyond 15 seconds or unsupported request-rate prevents collection rather than bypassing the rule. Nonstandard/encoded index paths, query strings, off-origin links and login pages are unsupported. Source permission confirmation is separate from robots permission. Review again if terms or URL change.

### Scheduling or stopping

Manual remains the default. After a successful probe and actual rights review:

```console
python -m app.cli enable-source SOURCE_ID --schedule
python -m app.worker --once
python -m app.cli health
python -m app.cli disable-source SOURCE_ID
```

Existing worker handles due sources, leases, conditional requests, failure backoff and health. An approved connector can be paused from the dashboard review too. Source health displays discovery counts, skipped entries and notice-index change status.

### Official YouTube Data API v3 (optional, transient)

Requires your own official API key and quota. No paid key required to use the rest of GhuptaChara. Review current YouTube API terms, policies and the channel before use; only public institutional channels are in scope.

- Search API: https://developers.google.com/youtube/v3/docs/search/list
- Policies: https://developers.google.com/youtube/terms/developer-policies

Set `GC_YOUTUBE_API_KEY` in your shell from your local key/secret manager (do not commit or paste it into a repository). Then:

```console
python -m app.connector_cli youtube-preview UC_CHANNEL_ID --query "trade" --limit 10 --confirm-institutional-channel
```

The preview performs one bounded official `search.list` request, checks matching channel ID and video ID, displays titles, actual API-provided publication dates and original URLs. English relevance requested, not guaranteed. Key passed only in a header to the fixed official HTTPS endpoint; redirects refused. No comments, users, profiles, scraping, engagement or collection of personal data. Preview is transient: no persistent video content, derived metrics, archiving, or integration into reports, alerts or scheduler. Do not save or redistribute the output beyond permitted use. API quotas apply; no live key or quota has been validated in the development environment.

## Testing and limitations

```console
python -m pytest -q tests/test_phase5.py
GC_SCALE_TEST=1 python -m pytest -q -s tests/test_phase1_scale.py
GC_BROWSER_TEST=1 python -m pytest -q tests/test_browser.py
```

For Windows cmd use `set GC_SCALE_TEST=1` or `set GC_BROWSER_TEST=1` on a separate line. Playwright Chromium install: `python -m playwright install chromium`.

Tests use deterministic synthetic public fixtures and a copied synthetic legacy database, not your own production data. Live GDELT, official site rights/robots, YouTube credentials, publisher feed availability and an independent human annotation pilot must still be verified. The Phase 6 map, relationship graph and image investigation work are not part of this increment.

Local acceptance run: 121 passed, 5 opt-in tests skipped in the default suite; opt-in 100,001-row synthetic migration/100,000 dated-record brief passed (52.172 seconds migration, briefs in 2.493, 1.780 and 1.705 seconds). Ruff, Alembic upgrade/check and dashboard JavaScript syntax check passed. Local browser execution was blocked by missing Chromium executable and a 403 downloading Playwright Chromium; GitHub CI is the independent browser/PostgreSQL/container verification path. No live customer data or external API key was tested.
