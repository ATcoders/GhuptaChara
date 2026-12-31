# Phase 6 — Visual intelligence (v0.8)

The visual desk is an evidence explorer for permitted public news. It does not track private people, identify faces, geolocate photos, access private accounts, conduct influence operations, or make predictive/forensic verdicts. No paid API, third-party map requests, or external image-search service is required.

## Upgrade and start

Stop the web and worker processes and keep a **verified backup** of your database before migrating. Test the upgrade on a copy of real data before a production change.

```console
python -m pip install -e ".[dev,browser]"
python -m alembic upgrade head
python -m alembic check
python -m app.monitor run --drain
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Open http://127.0.0.1:8000/visual and select an appropriate publication-date window. Existing public RSS collection and story-analysis workflows remain unchanged. Migration 0009 only adds location assessment and image inspection tables/indexes; the existing article, story, alert, report, permission and discovery records are not modified. Downgrade refuses to erase recorded assessments or image inspections; restore a pre-upgrade backup instead. SQLite-to-PostgreSQL transfer requires both databases at the current head (0009).

The visual desk can show automatic, low-confidence evidence in legacy mode. For analyst judgments and image checks, configure named accounts and roles using [Phase 4 setup](PHASE4_WORKFLOW.md). Only admin and analyst can write. Reviewers may inspect staff evidence; viewers/legacy mode see automatic map, graph and timing clues but not private draft assessments or image registry. Named-account users must use the configured HTTPS origin when behind a proxy; no new write route bypasses CSRF.

## Event map and location judgment

- Select up to 30 story candidates in a 1–90 day **UTC publication** window. The newest 50 dated linked reports per story are considered; undated reports and discovery leads are not treated as dated events. The latest story candidates are selected by the most recent article publication in the window. Coverage and evidence limits are displayed; this is not a complete world event database.
- Uses explicit stored v3 lexical entity mentions. City/region references are generalized to a broad region, and pin positions are rounded approximate display anchors rather than actual event coordinates. Natural Earth simplified land outlines give context without drawing political borders or asserting sovereignty. No map query is sent externally.
- Automatic candidate: low confidence, `unverified_mention`. A place mentioned in a headline need not be where the event happened. Click a region/story to see every supporting sampled record with original URL and stored ID.
- A named analyst can record low/medium/high or not-supported judgment, a reason and 1–20 citations. Every citation must be a member of the story, come from a reviewed source and mention that region. High requires two different recorded publisher labels with non-identical normalized headlines and no identical long excerpt. This is a validation minimum, not proof of independent corroboration. All judgments have actor, time and captured source citations and append-only history. The latest judgment is clearly identified; historical citations may lie outside the selected window. Viewer mode does not reveal draft analyst judgments.
- All confidence levels are subjective analyst judgments (or automatic low-confidence mention), never numeric probabilities, exact locations or official conclusions.

Basemap: Made with Natural Earth, public-domain 1:110m land polygons. Source [terms](https://www.naturalearthdata.com/about/terms-of-use/), [upstream GeoJSON](https://github.com/nvkelso/natural-earth-vector/blob/master/geojson/ne_110m_land.geojson), source blob SHA `04811d72fff2701ec67587e30ad8942675b511e3`. Simplified to outer rings at 0.55-degree tolerance, rounded to tenths of degrees. No geopolitical boundaries. Geographic anchors are intentionally coarse, not measured event positions.

## Relationship graph

Story–region and story–organisation edges mean a stored article in a story candidate mentions the named place or public institution. Organisation–region and organisation–organisation edges mean same-article co-mention, **not organisational affiliation, support, control, or causality**. No personal identities are extracted. Per report, up to 18 recognized organizations/regions are included; the 180 highest-priority graph edges (story edges first, count then stable order) are displayed. The canvas has a smaller layout cap, and the edge list exposes every returned edge and all its sampled citation IDs. Date/window changes produce a new live, bounded snapshot, not a frozen report. Existing [Phase 4 approval workflow](PHASE4_WORKFLOW.md) is the way to release analyst reports.

## Publishing clues

A candidate flag requires an identical normalized headline (at least four non-stopword tokens) or identical normalized excerpt (at least 12 words), within one story candidate, from at least three distinct source-review-approved nonempty publisher labels with publication timestamps spanning at most 60 minutes. Exact duplicate/source-family reports remain visible but publisher labels are deduplicated for the threshold. If headline and excerpt detect the same set, the stronger duplicate clue is presented once. The strongest matching interval per text fingerprint is shown. Every flag lists the source records, publication timestamps and observed span. No undated/discovery items are eligible.

These thresholds are a deterministic screening heuristic, **not a statistical anomaly test, a claim of coordinated behaviour, or proof of independent publishing**. Shared press releases, ordinary wire syndication, timezone/timestamp truncation and publisher grouping mistakes can explain the same result. No automated enforcement or engagement actions exist.

## Local image checks

1. Use a named analyst/admin account. Inspect a stored article with a reviewed source and copy its record ID into **Image checks**, or use the citation's image-check button.
2. Select a local permitted JPEG, PNG or WebP file (max 5 MiB; max 12 megapixels; one frame; actual format checked). Confirm rights and public article association. Do not upload images for identifying/tracking private people.
3. Inspect saved clues: actual image format, dimensions, file SHA-256, orientation-normalized RGBA pixel SHA-256, 64-bit grayscale difference hash (when useful), metadata-presence booleans and narrowly allowlisted editing-software indicators.
4. Matching file and pixel hashes across the collection are checked exhaustively with paginated evidence. Recent non-exact fingerprints are compared against at most 2,000 prior/current records using Hamming distance ≤5, flagged as similarity only. Low detail/no useful hash is explicitly withheld. Candidate counts and sample limits are stated. The operator-attested source association is not independently verified, and images are not scraped or searched externally.

No raw image bytes are persisted or sent to other services. Do not retain/share unauthorized images. Arbitrary metadata values, filenames, GPS coordinates, camera serials, author names and capture timestamp values are not stored or displayed. Editor tags can be absent, forged or reflect innocent processing. No error-level analysis, authenticity score, reverse image search or face recognition is claimed. Exact file matches indicate identical bytes, pixel matches indicate identical normalized rendering; neither determines origin or context. Retain originals lawfully outside this system if needed for independent examination. The application retains derived fingerprints and captured article references for audit; define an organizational retention policy and approved deletion procedure before real deployment.

## API and tests

Authenticated endpoints (read-only for legacy automatic exploration):

- GET `/api/v1/visual/snapshot?as_of=2024-01-15&days=7&limit=20` (optional `story_id`).
- GET `/api/v1/visual/basemap` (local asset) and `/api/v1/visual/capabilities`.
- GET/POST `/api/v1/visual/stories/{id}/assessments` (staff history, analyst writes; GET `region`, pagination).
- GET `/api/v1/visual/images` (staff, optional article ID, pagination), GET `/api/v1/visual/images/{id}` (exact reuse pagination and bounded perceptual clues).
- POST `/api/v1/visual/images?article_id=ID&confirmed=true`, named analyst/admin, same-origin write headers, supported raw image content type. Bodies are streamed and size-capped; from v0.9 there is also a 30-second body deadline. Upload/decode concurrency is bounded. Repeating exact bytes for the same article returns the existing record.

```console
python -m pytest -q tests/test_phase6.py
python -m pytest -q
python -m ruff check app tests migrations
python -m alembic check
```

Opt-in Chromium desktop/mobile acceptance: `python -m playwright install chromium`, then `GC_BROWSER_TEST=1 python -m pytest -q tests/test_browser.py` (Windows CMD: `set GC_BROWSER_TEST=1` separately).
Opt-in 100k migration: `GC_SCALE_TEST=1 python -m pytest -q -s tests/test_phase1_scale.py`.
CI exercises PostgreSQL migration, SQLite transfer, Docker/Compose and browser flows.

### Pilot limitations

The system is a tested software pilot, not a production agency accreditation. No live source-permission verification, real customer database, independent headline labels, operational geolocation ground truth, or image-forensics accuracy benchmark was supplied. Synthetic tests validate functional behavior, not analytical accuracy. Use evidence review and professional judgment before decisions.
