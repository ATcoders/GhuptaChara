# Research desk increment — verification, 2026-12-30

**Release assessment:** GhuptaChara 0.2 is a more capable, tested public-source
analyst pilot. It is not an accredited agency system or an enterprise service.

## Findings addressed

| Previous gap | Change / verification |
| --- | --- |
| Pooled matched sources still biased by relative volume | Equal-weight within-publisher/feed share; known synthetic 90/10 to 10/90 volume swap produces 0 pp balanced change when within-feed topic shares are unchanged |
| No explicit source governance | Permission-page and use notes, publisher grouping, source type and approved/unreviewed/paused status; approval requires human attestation |
| Manual collection only through terminal | Single approved HTTPS source collection from dashboard, with test doubles for normal feed, cooldown, failure and pause |
| DNS preflight check could resolve twice | Numeric destination pinning; controlled socket tests reject mixed public/private results, check numeric address use and preserve TLS hostname and cert verification |
| DB write lock held during feed fetch | Fetch/parse before inserting run; success and failure runs preserved |
| No saved research judgment | Persistent research dossier, evidence classification and notes, versioned frozen JSON reports with checksum |
| No structured coverage geography | Explicit geography/institution lexical mentions, co-mention and topic-intersection evidence; test ambiguity suppression |
| Local write operations needed security | Unauthenticated nonloopback Host refused; X-GC-Write and matching Origin required; no untrusted web feed URL registration |
| Database readiness unclear | /ready checks required tables/columns; SQLite foreign keys enforced |
| Ambiguous keyword matches | Mixed tone, field-boundary phrase separation, improved plural/phrase matches and false-positive suppression; development evaluator |
| Windows startup friction | start_windows.bat added; equivalent commands tested on Linux, not executed on Windows |

## Local test evidence

- 50 tests in final suite including one real Chromium end-to-end test. Covers
  previous regressions, browser login, report generation, source permission
  review, dossier creation, search, evidence capture, checksummed review,
  JSON download, persistence after reload, mobile layout and clean JS console.
- Migration from 0001 to 0003 preserves old article and legacy collection run;
  Alembic diff check passed; fresh database/foreign-key readiness checked.
- Controlled collector tests: pinned numeric destination + TLS original host,
  mixed public/private DNS answer rejection, redirect refusal, HTTP 429,
  oversized and compressed response refusal. No live RSS publisher network
  result is claimed.
- Existing API tests were switched to an explicit localhost TestClient URL
  because unauthenticated nonloopback Host values are now intentionally refused.
- Frozen review survives draft edits, evidence removal and changes to original
  article record; tampered stored payload fails digest comparison.
- Ruff lint passed. Two pre-existing dependency deprecation warnings remain.
- Controlled 5,000 short fictional articles, 10 feeds, 5 group labels:
  full analytics report in about **1.06 seconds** locally. This is a
  single-process synthetic benchmark, not load or SLA testing.

## Curated topic benchmark

30 fictional hand-labeled development examples (39 positive labels).
The rules were adjusted based on these examples, so the improved figures
are **development regression performance**, not independent estimates.

| Metric | Before rule tuning | After |
| --- | ---: | ---: |
| Exact multi-label agreement | 73.33% | 93.33% |
| Micro precision | 94.12% | 100% |
| Micro recall | 82.05% | 94.87% |
| Micro F1 | 0.8767 | 0.9737 |
| Macro F1 (supported labels) | 0.8670 | 0.9714 |

Two remaining examples miss broad geopolitical context. This reflects limits
of lexical classification. No trained model, true sentiment/stance classifier
or independent gold corpus has been verified. Run `python -m app.evaluate
evaluation/curated_topics.jsonl` or supply an independently annotated JSONL.

## Outstanding release gates

- Actual publisher endpoint access, terms compliance and observed field
  reliability: not testable in this restricted environment. Operator approval
  does not independently verify legal rights. The newer collector refuses
  compressed responses and redirects; compatibility needs a live pilot.
- Longitudinal real source collection and held-out topic/tone/grouping benchmark.
- Role-based access, immutable external audit log, concurrent multi-user load,
  deployment monitoring, retention and independent security review.
- No production hosting and no Windows-specific execution test.

See [research desk](RESEARCH_DESK.md) and issue #17 for the next validation gate.
