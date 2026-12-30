# Analyst API

The original analytics routes are read-only; operator write routes are listed below. An operator token is required when configured and
mandatory in production. Use HTTPS and network access controls in production.

- `GET /api/v1/articles?limit=50&offset=0&q=trade` — paginated evidence library,
  source attribution, publisher excerpt, UTC publication/collection timestamps,
  topic and lexical tone matches. Search is case-insensitive literal substring.
- `GET /api/v1/overview` — legacy bounded article overview (collection order).
- `GET /api/v1/brief?as_of=2024-01-14&days=7&q=trade` — publication-date report,
  matched-source shares, daily volume, related headlines, key observations and
  evidence links. Default end is yesterday UTC; max 5,000 matching dated
  articles; too-large comparisons are withheld, not silently sampled.
- `GET /api/v1/trends?as_of=2024-01-14&days=7` — report with legacy topic-volume
  fields. Now excludes undated articles; no collection-time substitution.
- `GET /api/v1/sources` — latest attempt and successful run per configured source.
- `GET /api/v1/export.json` — downloadable brief with the same parameters.
- `GET /api/v1/export.csv?q=trade&limit=1000` — bounded evidence-library CSV,
  sorted by collection time, with source and timestamps. This is not a
  date-window export; use JSON to preserve the selected brief's window.

## Research and source operations (schema 0003)

- `GET /ready` — schema/database readiness (503 when incomplete).
- `PUT /api/v1/sources/{id}/review` — operator publisher/type/permission review.
- `POST /api/v1/sources/{id}/collect` — manual single approved HTTPS feed;
  reports success or controlled failure, enforces retry cooldown.
- `GET/POST /api/v1/research/cases` — list/create research dossiers.
- `GET/PUT /api/v1/research/cases/{id}` — read/update draft.
- `POST /api/v1/research/cases/{id}/evidence` — attach captured article
  (article_id, assessment, note); same article updates assessment only.
- `DELETE /api/v1/research/cases/{id}/evidence/{evidence_id}` — remove from draft.
- `POST /api/v1/research/cases/{id}/review` — freeze reviewed report.
- `GET /api/v1/research/cases/{id}/snapshots/{snapshot_id}` — frozen evidence
  and checksum verification; add `/export` for JSON attachment.

Mutations require X-GC-Write: 1 and matching Origin when supplied.
`/brief` schema 2 adds publisher-balanced deltas, diagnostics and explicit
coverage mentions/co-occurrence, plus preserved legacy fields.
See [research desk](RESEARCH_DESK.md) for methodology and limits.
