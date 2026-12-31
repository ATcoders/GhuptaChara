# Development tracker

| Phase | Deliverable | Status | Acceptance criteria |
| --- | --- | --- | --- |
| 0 | Repo setup and scope | Complete | README, roadmap, issues and initial structure committed |
| 1 | App foundation | Complete | FastAPI starts, health endpoint works, database migration and tests pass |
| 2 | Public-data collectors | Baseline merged; live validation pending | Manual RSS ingestion, validation, attribution, deduplication, failure reporting |
| 3 | Intelligence processing | Keyword baseline merged | Topic classification, summaries with source citations, transparent sentiment baseline |
| 4 | Trend and narrative analysis | Basic comparisons merged; normalization pending | Time-series comparisons, baseline-adjusted trends, evidence-backed narrative grouping |
| 5 | Dashboard and reports | Basic dashboard and CSV merged | Search, filters, charts, source drilldown, CSV/JSON export |
| 6 | Quality and security | Security baseline merged; audit pending | Automated tests, security checks, source compliance and realistic workflow testing |
| 7 | Deployment | Container smoke tests passed; live hosting pending | Documented production configuration, deployment and smoke tests |

## Definition of done
- Changes are committed on a feature branch and reviewed through a pull request.
- Automated tests run successfully; failures and limitations are documented.
- The user can reproduce the feature using documented commands.
- A phase is not marked complete based only on planned work.

## MVP scope
English-language geopolitical monitoring initially, designed to support other domains later. Manual runs, free/permitted sources, explainable statistics, no paid APIs. Social media connectors require separate compliance review and are not part of the first ingestion milestone.

## Analyst pilot audit increment, 2026-12-29

- [x] Publication dates, excerpts and source-attributed run status; schema migration.
- [x] Date-filtered two-window comparison with source-mix controls, coverage
  warnings, topic evidence, related headlines and evidence-linked observations.
- [x] Web analyst brief, source health, pagination, filtered CSV and brief JSON.
- [x] Synthetic acceptance scenarios and local Chromium user-flow test.
- [ ] Permission-reviewed live source pilot, data-quality monitoring and
  independent labeled model benchmark.
- [ ] Multi-user analyst review workflow, production hardening and operational
  deployment.

See the [method and acceptance gates](docs/ANALYST_METHOD.md) and
[audit results](docs/QA_AUDIT.md) for detailed evidence.


## Research desk increment, 2026-12-30

- [x] Saved analyst dossiers, hypothesis/evidence assessment, uncertainty and frozen reports.
- [x] Publisher-group provenance, permission review and manual dashboard collection controls.
- [x] Equal-weight publisher/feed comparison, coverage diagnostics and lexical mention explorer.
- [x] Pin validated TCP destination; preserve TLS hostname verification; local-host and same-origin protections.
- [x] Controlled topic benchmark and reusable labeled-dataset evaluator.
- [ ] Live publisher retrieval, archival coverage and genuinely independent annotated benchmark.
- [ ] Production security audit, multi-user roles, audit logs, retention and load testing.

See [research desk](docs/RESEARCH_DESK.md), [acceptance audit](docs/RESEARCH_QA.md) and issue #17.

## Independent audit plan (new phase numbering, 2026-12-30)

The following supersedes the old development milestones for subsequent work.

| Phase | Scope | Status |
| --- | --- | --- |
| 1 | Defect remediation and full-corpus evidence-backed reports | Merged (PR #19); real database/live source pilot pending |
| 2 | Scheduler, conditional feed fetching, source management, worker health | Merged (PR #20); local tests and all six GitHub CI jobs passed |
| 3 | Event stories, watchlists, evidence-threshold alerts | Merged (PR #21); all six CI jobs passed |
| 4 | Analyst workflow, credibility, audit history, roles and CSRF/rate limits | Merged (PR #23); both merged-commit workflows passed |
| 5 | English model improvement, evaluation workflow, permitted connectors | Merged (PR #24); all PR checks passed; multilingual deferred, independent labels pending |
| 6 | Visual evidence explorer, map and graph, image checks | Merged (PR #25); all main-commit CI jobs passed; operational validation pending |

See [Phase 1 audit and verification](docs/PHASE1_AUDIT.md), [Phase 2 setup and verification](docs/PHASE2_COLLECTION.md), and [Phase 3 monitoring desk](docs/PHASE3_MONITOR.md).

See [Phase 4 analyst workflow](docs/PHASE4_WORKFLOW.md).

See [Phase 5 analysis and permitted discovery](docs/PHASE5_ANALYSIS.md).

See [Phase 6 visual intelligence](docs/PHASE6_VISUAL.md).

## v0.9 audit increment

- [x] Robust long-baseline publisher-panel coverage screening, duplicate-component audit and insufficient-coverage diagnostics.
- [x] Reproduced publisher-label whitespace grouping issue and image upload deadline issue; regression tests added.
- [x] Replayed existing English development benchmarks; no independent accuracy claim.
- [ ] Independent real-world labels, live source pilot, production operational/security validation.

See [coverage signals method](docs/COVERAGE_SIGNALS.md).
