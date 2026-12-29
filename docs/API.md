# Dashboard API (first increment)

- GET /api/v1/articles?limit=50&offset=0 — most recently collected article metadata.
- GET /api/v1/overview — source-linked, keyword-based topic and tone overview.
- GET /api/v1/trends?as_of=2026-12-29&days=7 — bounded article-volume comparison.

These endpoints are read-only and deliberately bounded. This is an API foundation, not yet a complete interactive dashboard. No authentication is provided; do not expose to the public internet until access controls are implemented.
