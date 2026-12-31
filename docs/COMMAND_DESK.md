# Command desk — review preview

Start the existing application with `python -m uvicorn app.main:app --host 127.0.0.1 --port 8000` (after installation and `python -m alembic upgrade head`). Open http://127.0.0.1:8000/command. On Windows, `start_windows.bat` prints that URL. Authentication is unchanged. No new migration or external service is needed.

- **Alerts:** existing frozen watchlist and official notice records, with unread filter and paging. Configure a watchlist in the monitoring desk via its existing workflow, collect permitted sources, and run `python -m app.monitor run --drain`. Alerts are coverage signals, not incident severity. Authorized operators can acknowledge an alert with the existing CLI: `python -m app.monitor ack ALERT_ID`.
- **Map:** Natural Earth public-domain land outlines and the existing broad regional anchor registry. Choose an alert or search and select a stored report. Click a region marker or its accessible region button to filter the currently displayed evidence, briefing and timeline. Markers are region mentions extracted from report text, never verified event positions. No marker does not mean safety. Unmapped records appear separately. Geographic coverage is limited to the existing registry; the map cannot infer city, road or site locations.
- **Briefing and timeline:** captured claims, reviewed publisher labels, publication timestamps and alert generation time, with original links and stored record IDs. No fabricated impact, confirmed incident, source independence, confidence, chronology or risk. Alert metrics apply to the whole frozen alert. The map, report preview and timeline apply to the displayed evidence page (100 records maximum); the timeline shows up to four dated reports plus the stored alert time. Excluded/copy candidate records remain labeled. Dates are UTC.
- **Navigation:** the other desks keep their existing interfaces and permissions. The Admin link requires named admin access; the research link requires the appropriate staff access. Access is still enforced on the server. With legacy auth, report review/account tools remain locked as before.
- Fonts are served locally; Redis, maps APIs, geocoders and paid APIs are not required. Rajdhani and Share Tech Mono are distributed with their upstream SIL Open Font Licenses under `app/fonts`.

## Proposed follow-up, not implemented

Requires review and approval before coding. There is no saved client-place registry, reliable event coordinates, proximity engine or assessed severity field today. Existing location assessments record regional mention judgments, not exact incident positions.

1. Add a role-scoped client-site registry (public business/organizational facilities, not private-person locations) with manually supplied, verified coordinates and optional user-set proximity thresholds. Restrict management to authorized administrators, log changes, and keep sensitive site information out of released exports by default.
2. Require analyst-reviewed event locations supported by stored source evidence and explicit precision/uncertainty. List ambiguous or unmappable locations instead of guessing coordinates.
3. Calculate approximate straight-line geodesic distance only when the location precision is sufficient; label uncertainty, distinguish road/path distance, and never label a site safe merely because no event marker exists.
4. Add analyst-assessed event severity with evidence, reason and timestamp. Distinguish severity, operational exposure, source reliability and confidence; default to unassessed. Use explicit severity text plus color. No automatic action recommendation without verification.

## Tests

`python -m pytest -q`, `python -m ruff check app tests migrations`, `python -m alembic check`.

Browser acceptance: `python -m pip install -e '.[dev,browser]'`, `python -m playwright install chromium`, then `GC_BROWSER_TEST=1 python -m pytest -q tests/test_browser.py` (Windows CMD: `set GC_BROWSER_TEST=1`). Synthetic evidence fixtures exercise selection, marker filtering, timeline, links, error recovery, responsive widths and access checks. They are not live data.
