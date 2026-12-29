# GhuptaChara

Open-source intelligence platform for turning permitted public information into evidence-backed insights.

## Goals
- Collect news and public data from permitted RSS feeds and open sources.
- Deduplicate, timestamp and attribute every record to a source.
- Analyze topics, trends, sentiment and competing narratives with transparent methods.
- Provide a web dashboard, source links, filters and CSV/JSON exports.
- Support manual collection first; no paid APIs required for the initial version.

## Principles
- Use public, permitted data only; respect source terms, robots rules and rate limits.
- No fake engagement, coordinated manipulation or unauthorized account access.
- Clearly distinguish observed facts, automated estimates and analyst interpretation.
- Do not treat article counts as public opinion polls.

## Proposed stack
Python 3.11+, FastAPI, SQLAlchemy + SQLite for local development (migration path to PostgreSQL), HTML/CSS/JavaScript web UI, pytest, GitHub Actions.

## Roadmap
See [ROADMAP.md](ROADMAP.md) and GitHub Issues. Each phase needs working code, tests and verification before it is marked complete.

## Status
**MVP baseline:** RSS collection, keyword intelligence, trend comparisons, dashboard, CSV export and single-operator security are merged. Docker deployment passed CI and container smoke tests; live hosting is not configured. See [deployment instructions](docs/DEPLOYMENT.md). Advanced trained models, live source validation and enterprise security remain outstanding.
