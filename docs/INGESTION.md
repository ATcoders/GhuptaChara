# Manual RSS ingestion

After [setup](../SETUP.md), migrate the database:

```bash
python -m alembic upgrade head
python -m app.cli add-source "Example public RSS" "https://example.org/feed.xml"
python -m app.cli list-sources
python -m app.cli collect
```

Replace the example URL with a feed whose publisher permits automated retrieval. Feed source URLs are validated before retrieval, redirect following is disabled, and XML payloads are size-limited. This is a manual-only collector; there is no scheduler, no source preloaded by default, and no social media collection. The database records a collection run and deduplicates by article URL.

## Known limitations
- RSS/Atom publication dates are not parsed yet.
- The collector does not extract article bodies or follow article links.
- DNS rebinding is not fully prevented by preflight DNS validation; do not expose this CLI to untrusted users or run it on privileged networks.
- Source-level errors are printed to the CLI and counted; error details are not persisted.
- The database is SQLite for local development. Concurrent writers require additional design.
