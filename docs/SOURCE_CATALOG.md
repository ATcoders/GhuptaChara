# Built-in English public-source catalog

The bundled register contains 35 RSS/Atom candidates across 29 publisher groups, covering international
news, government/diplomacy, trade and economics, defensive cybersecurity,
technology, environment/energy and humanitarian/public health. It uses explicit
publisher groups (related feeds share a group). The source registry is not a
list of independently verified publishers or a measure of public sentiment.

## Install or update

Windows: launch `start_windows.bat` as usual. It now installs missing catalog
entries after the database migration. Docker/Compose startup does the same.
For an existing installation using the manual setup, stop other local SQLite
writers, back up your database and run:

```bash
python -m alembic upgrade head
python -m app.cli seed-catalog
python -m app.cli catalog
```

Or open **Dashboard → Source health → Install built-in catalog** (admin in
named-account mode). The catalog import adds only absent exact URLs, never
changes existing names, publisher labels, review records, enablement,
schedules or collected records. Running it twice adds zero on the second
run. It does not resolve DNS or download any publisher content and requires
no new API key or schema migration.

## Review and collect

1. Use the Source health domain, review and text filters. Select **Review**
   on a source; its suggested publisher group and information page are filled
   in if those fields have not been entered before.
2. Read the linked publisher feed directory/terms and locate the applicable
   permission. Confirm automated fetching, storage, retention, attribution,
   allowed excerpts, redistribution and intended (personal or commercial)
   use. Enter the actual permission-page URL and your own review notes.
   The suggested information page alone is not proof of permission.
3. Set Approved, explicitly confirm rights, and save. To collect an
   approved enabled HTTPS source, click its Collect button or click **Collect
   approved sources** to collect all eligible entries sequentially. Progress,
   new article count and per-source errors/deferments are displayed. Stop
   after current source cancels the remainder, not the in-progress request.
   Requests still use the existing URL validation, deadlines, host cooldowns,
   leases, ETag/304 and bounded parsing. Wait and retry deferred sources only
   when the cooldown permits.
4. Inspect the original links, source health, dates, excerpts, and duplicate
   handling before using the results. Feed availability is not assured.
5. For automatic collection, explicitly enable the source schedule through
   the existing trusted CLI and use the PostgreSQL worker as documented.
   Catalog install never turns on scheduling.

CLI alternatives (no arbitrary public-facing registration API):

```bash
python -m app.cli list-sources
python -m app.cli review-source ID --publisher "Publisher group" --kind official --permission-url "https://publisher.example/terms" --permission-note "Actual permission and intended use" --confirm-permission
python -m app.cli collect --approved-only
python -m app.monitor run --drain
```

Replace the example ID, URL and notes with the actual reviewed source. The
`--approved-only` flag is retained for compatibility; all CLI collection now
requires an approved enabled HTTPS source and stored review information.
`test-source ID` is an approved-source probe that stores no article.

## Catalog provenance and limitations

The machine-readable register is [app/source_catalog.py](../app/source_catalog.py);
`python -m app.cli catalog` exposes the actual URLs, groups, suggested
intervals, regions, types and publisher information pages. The registry includes
BBC, Guardian, Al Jazeera, CNA, Indian Express, Yonhap, NDTV, SCMP, India PIB,
UK Government, EU Council, Canada, UN, WTO, Federal Reserve, ECB, BLS, RBA,
Eurostat, RBI, Bank of Japan, Bank of Canada, BIS, US DOJ Antitrust, EIA, USGS, NIST, NASA JPL and WHO AFRO. Publisher directories/terms
were checked on 2026-12-31 where accessible, including [Yonhap](https://en.yna.co.kr/channel/index),
[Indian Express](https://indianexpress.com/rss/), [Canada](https://www.canada.ca/en/news/subscribe-emails.html),
[RBA](https://www.rba.gov.au/updates/rss-feeds.html),
[NIST](https://www.nist.gov/coo/nist-rss-feeds), and [WHO AFRO](https://www.afro.who.int/rss-feeds).
Some URLs (including Al Jazeera, NDTV, SCMP and UN News) are candidates rather
than independently confirmed current feed payloads; confirm their exact
endpoints before approval. No live-feed availability or completeness claim
is made. Several publishers explicitly limit free RSS to personal/non-commercial
use; for example Guardian, CNA, Indian Express and NDTV. Leave them unreviewed
for enterprise use unless you obtain the necessary permission. Check all other
publishers' terms too. Government statements are institutional accounts,
not independent confirmation.

Expand to additional independently reviewed regional publishers over time.
Do not add fake accounts, private sources or engagement automation.
