# Analyst method and acceptance gates

Purpose: support public-news research on geopolitical, economic, security,
technology, energy, humanitarian and climate coverage. This is a decision-support
research tool, not an agency intelligence assessment or prediction engine.

## Research workflow

1. **Define a question.** Specify exact keywords, timeframe, source inclusion
   criteria and which decision the research may inform.
2. **Collect.** Use a documented, permission-reviewed source set. Check
   source-level latest attempt, latest success, and number of dated articles.
3. **Measure.** Compare consecutive equal UTC publication windows. Unknown
   publication dates never enter time trends. Today's incomplete data is marked;
   the default ends yesterday. Clear filter and change dates to test sensitivity.
4. **Compare.** Raw volume change is (current - prior) / prior × 100; zero
   denominator means undefined. Topic share is topic-matched articles / all
   selected articles in that window. Articles can match multiple topics.
5. **Check coverage mix.** Use sources represented in both periods; report each
   period's denominator and the difference in topic shares (percentage points).
   Withhold the matched-source change when either period has fewer than 10
   matched articles or fewer than two common registered feeds. This is a
   conservative product threshold, not a statistical significance test. A new
   source, missing issue/date or syndication may still distort the analysis.
6. **Investigate related headlines.** Review high lexical overlap across
   registered sources. Limit to 250 latest headlines per window; compare to a
   fixed anchor (three shared non-stopword tokens and Jaccard ≥0.7). Use publisher
   links to establish whether reports concern the same development and whether
   they are independently sourced. Automated grouping proves neither.
7. **Review claims.** Read linked evidence and alternate reports. Distinguish
   reported allegations, primary observations, official claims and analyst
   judgments. Treat keyword tone as language matching only, not public opinion
   or an author's stance. No score is a probability.
8. **Deliver.** Export the brief JSON (dates, denominators, methodology,
   warnings, observations and evidence links); export bounded CSV for the
   evidence library. Record analyst name, review date, conflicting evidence,
   assumptions and unanswered questions separately before external delivery.

## Acceptance criteria for the current increment

| Gate | Reproducible verification |
| --- | --- |
| Accurate windowing | Cross-timezone RSS; Atom published vs updated; old/future/undated records; midnight boundaries |
| Source accountability | Source-attributed success/failure, legacy runs, latest successful date, exact URL and source name |
| Analytical validity | 10 prior / 18 current scenario, actual 4→16 topic articles; 300% raw volume but +40 pp among two matched feeds; sparse and over-cap suppression |
| Evidence and safety | Source-linked observations; plain excerpts; tracking-only deduplication; search escaping; CSV formula protection |
| Real operator flow | Browser auth, date change, evidence disclosure, source health, pagination, filtered CSV and report JSON, empty state, mobile layout |
| Migration | Existing data preserved on upgrade 0001→0002, schema matches models |
| Operational release | Live feed verification, rights review and longer real-world analyst pilot still required |

## Research and model roadmap (not yet complete)

- P0: onboard a balanced permitted source set; collect at least two complete
  windows and check for missing/late articles and syndicated copies.
- P1: construct an independently annotated English article benchmark for topics,
  tone and grouping; use two annotators, resolve disagreement, hold out test
  data and report precision/recall, macro-F1, per-class errors and abstentions.
  Compare the rule baseline with local trained models. No paid API is required
  for the current system; no accuracy claim or AI model integration is yet made.
- P1: improve publisher-level provenance, source completeness monitoring,
  syndication clustering, archive/backfill rules and query performance.
- P2: human-authored report review, saved research questions, evaluation of
  uncertainty and disagreement, role-based access, audit logs and load testing.
- P2: staged production deployment, independent security review, data-retention
  and governance review.

No data is collected from private social channels or individual profiles.

## Research desk increment

The research lifecycle now has a dedicated saved dossier workspace, explicit
hypothesis and evidence assessment, alternative explanations, human confidence
rationale and frozen exportable reviews. Source registry approval and
publisher grouping are operator-entered, not independently validated.
See [research desk](RESEARCH_DESK.md) for methodology, controls and evaluation.
