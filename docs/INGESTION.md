# Manual RSS/Atom/RDF ingestion

Migrate the database, then configure feeds whose publishers permit the intended use.

```bash
python -m alembic upgrade head
python -m app.cli seed-catalog
python -m app.cli list-sources
python -m app.cli collect --approved-only
```

Record each source permission in the dashboard or CLI before collecting; see
[SOURCE_CATALOG.md](SOURCE_CATALOG.md). Manual collection is the default; the separately configured worker can collect explicitly scheduled approved HTTPS feeds. See PHASE2_COLLECTION.md.
Use `collect --source-id ID` for one configured feed. The command returns
a nonzero exit code if any attempted source failed or if no source was found.

The collector validates public HTTP(S) addresses, follows at most three revalidated redirects and bounds
XML payloads and item counts. It stores publisher-reported dates in UTC, leaves
ambiguous dates unknown, converts embedded HTML excerpts to plain text,
deduplicates URLs after removing common tracking parameters and fragments, and
backfills a previously missing date if the same source later provides it.
Source-attributed run status and a safe error type are visible in the dashboard.
The 0002 migration preserves old records; prior unattributed runs remain
unattributed and missing dates remain unknown until a feed provides them.

## Limits
- No full-article fetching or paid APIs. Built-in catalog registration is offline; permission approval and scheduling are opt-in.
- No bypassing access controls or redirect restrictions; use the final
  permission-reviewed HTTPS feed URL when a redirect occurs.
- 250 parsed entries per feed, max 2 MB; invalid and over-limit entries are counted as skipped (historic counts unknown); old records not currently in the feed may never
  receive a publication timestamp. Historic tracking URL variants aren't merged
  automatically; cross-publisher syndication remains a known limitation.
- Trusted operator only, isolated network egress, no arbitrary user-provided feed URLs in a public-facing API.
- SQLite is for one local operator; use the PostgreSQL Compose deployment for app plus background workers.

## Research-desk increment (2026-12-30)

The source registry and dashboard now support permission review and manual
collection from approved, registered HTTPS feeds. CLI registration remains
local/trusted. All CLI collection now requires approved enabled HTTPS feeds with recorded permission. `--approved-only` remains accepted; paused and unreviewed feeds are excluded.

The previous DNS preflight-only gap is addressed by connecting to a validated
numeric address and retaining HTTPS hostname verification. Redirects are capped and revalidated as described in SECURITY.md; uncompressed responses and bounded XML are required. This is not
a substitute for production egress controls or an independent security review.
The live publisher network tests remain outstanding.

## Phase 1 collection semantics

A run is committed as running before any download, then updated under the same ID.
Failures roll back article writes. Valid entries are found, distinct new rows are inserted, and invalid or over-cap entries are skipped; existing duplicates are valid but not new. Legacy skip counts remain unknown. The original feed link is stored separately from the canonical URL for newly collected rows. Scheme/www/single trailing slash variants may match only with the same normalized headline and a shared registered feed or operator-assigned publisher. Query order and path case are preserved; historical duplicates are not deleted.
