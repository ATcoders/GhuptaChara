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
