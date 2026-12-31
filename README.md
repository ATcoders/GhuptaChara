# GhuptaChara

Open-source intelligence platform for turning permitted public information into evidence-backed insights.

## Command desk preview
Start the app as described in [SETUP.md](SETUP.md), then open `http://127.0.0.1:8000/command`. The existing desks remain available. See [Command desk scope and limitations](docs/COMMAND_DESK.md).

## Goals
- Collect news and public data from permitted RSS feeds and open sources.
- Deduplicate, timestamp and attribute every record to a source.
- Analyze topics, trends, sentiment and competing narratives with transparent methods.
- Provide a web dashboard, source links, filters and CSV/JSON exports.
- Support manual and explicitly opted-in scheduled collection; no paid APIs required.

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
**Analyst pilot:** manual approved-source collection, UTC date-aware coverage, source health,
matched-source comparisons, evidence-linked briefs, related-headline review,
search/pagination, CSV and JSON exports, single-operator authentication.
Research dossiers, evidence matrices, frozen reviews, publisher-balanced analytics,
coverage diagnostics and geographic/institutional mention exploration are available.
Phase 1 audit fixes (v0.3): stored/versioned analysis, full-window aggregation, evidence drill-down, collection integrity, RDF and source skip diagnostics. See [Phase 1 audit](docs/PHASE1_AUDIT.md).
Phase 2 (v0.4): durable collection leases, conditional HTTP, source management, scheduled worker and operational health; [setup and verification](docs/PHASE2_COLLECTION.md).
Phase 3 (v0.5): story candidates, public-interest watchlists and evidence-backed coverage alerts; [monitoring desk setup](docs/PHASE3_MONITOR.md).
Phase 4 (v0.6): named accounts, separate source and information judgments, evidence-backed claim history, two-person report approval and audit; [analyst workflow setup](docs/PHASE4_WORKFLOW.md).
See [research desk](docs/RESEARCH_DESK.md) and [increment audit](docs/RESEARCH_QA.md).
See [setup](SETUP.md), [analyst method](docs/ANALYST_METHOD.md),
[source onboarding](docs/SOURCE_CATALOG.md) and [audit results](docs/QA_AUDIT.md).
No paid API or social-account automation. Not a production agency release:
live feed permissions/availability, model validation, enterprise security and
longitudinal analyst verification remain outstanding.

Phase 5 (v0.7): contextual English topic/tone analysis, expanded explicit public entities, baseline comparison and blinded annotation workflow; reviewed GDELT and official notice-index discovery; optional transient YouTube API preview. [Setup and evaluation](docs/PHASE5_ANALYSIS.md). Multilingual and AI integration deferred by request.

Phase 6 (v0.8): offline broad-region event-mention maps, evidence-linked public institution graphs, cited analyst location judgments, synchronized publishing clues, and redacted local image inspection/reuse checks. [Visual intelligence setup](docs/PHASE6_VISUAL.md).

v0.9 audit increment: [Coverage signals](docs/COVERAGE_SIGNALS.md) — fixed-panel, duplicate-aware multi-period topic-share screening using robust historical median/MAD and publisher agreement, with complete evidence drill-down. No multilingual/paid AI model; image uploads now have an overall body deadline.

Built-in [source catalog](docs/SOURCE_CATALOG.md): 35 English RSS/Atom candidates, idempotent startup registration, publisher grouping, source filters, individual permission review and sequential approved-source collection. No paid API or automatic rights approval.
