# Research desk and source governance

This is a public-news, single-operator analyst pilot. It helps structure
research questions and evidence, not conduct covert collection, individual
profiling, automated engagement, event predictions or official intelligence.

## Start

On Windows, extract the full ZIP and double-click `start_windows.bat`
(Python 3.11+ required). The script creates a local environment, installs the
package, migrates the database and starts a loopback server. The script itself
has not been executed on Windows in this Linux test environment.

Or run:
```bash
python -m pip install -e .
python -m alembic upgrade head
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Back up existing databases before migrating. Open
http://127.0.0.1:8000/dashboard, then choose **Research desk**.
The `/health` endpoint is process liveness; `/ready` checks required database
tables and columns, and returns 503 for an unavailable/outdated schema.

## Collect and review public sources

1. Check the publisher's allowed automated access, attribution, storage,
   permitted excerpt use and commercial rights. Register its final HTTPS RSS
   URL using `python -m app.cli add-source "Source name" "https://..."`.
2. In **Source health → Review a registered source**, record the publisher
   group (use the same name for sibling feeds), source type, permission page
   and your review notes. Mark approved only after checking the intended use.
   This is an operator attestation, not legal verification by the software.
3. Click **Collect [source]**. It performs one manual request, records safe
   failure types and refreshes the dashboard. No paid API is required.
4. Only approved enabled HTTPS sources with recorded permission can be collected
   via the dashboard or CLI. The compatibility flag `--approved-only` is accepted.
   Use the [built-in catalog](SOURCE_CATALOG.md) and Collect approved sources
   to avoid individually typing feed URLs.
5. Manual collection remains the default. For approved feeds only, the Phase 2 worker supports explicit opt-in scheduling, shared host cooldowns, and durable database leases. See PHASE2_COLLECTION.md. These controls are not a guarantee of compliance with each publisher's rate limit.

The web UI cannot register arbitrary fetch URLs; trusted CLI registration only.
Public-address validation now pins the checked numeric address for TCP and
keeps TLS verification against the hostname. Up to three revalidated public redirects; no proxy inheritance or HTTPS downgrade.
The collector requests uncompressed XML and rejects compressed responses,
limits bytes and attempts, and records HTTP failures. Feed availability and
coverage are not verified by a permission review. The total download deadline covers DNS, TLS, headers and body. Network ACLs, declared publisher limits and deployment hardening still need operational review. Actual publisher payloads cannot be tested in
this restricted environment.

## Analytics

- **Pooled matched-feed change** retains the previous descriptive method.
- **Equal-weight publisher/feed group change:** for each eligible group,
  calculate topic share in each period, subtract, then average the changes
  with equal group weights. Same named publisher groups are merged; unknown
  publisher groups remain unverified individual feeds. At least 3 articles
  per group per period, 2 groups, and 10 aggregate articles per period.
  These are product thresholds, not statistical confidence.
- **Coverage diagnostics:** publication days represented, concentration, missing
  publisher groups/excerpts, source review status. Missing days may be missing
  data, not evidence of inactivity.
- **Geographic/institutional mentions:** bounded dictionary of explicit terms
  across titles/excerpts; same-article co-mentions and topic intersections link
  to evidence. They indicate textual coverage, not event location, affiliation,
  relationships or attitude toward a place.
- **Keyword tone:** positive/negative/mixed matched language, or no signal.
  It is not public opinion, factual sentiment toward a target, or a forecast.

## Research lifecycle

1. Create a dossier with a research question, testable provisional hypothesis,
   coverage query and publication window.
2. Search the existing article library. Capture articles as supports,
   challenges, context or unclear **relative to your working hypothesis**.
   Provide notes explaining your judgment. The captured article/excerpt and its
   source/timestamps are preserved when you later edit the assessment.
3. Record a judgment, explicitly chosen confidence category (low/moderate/high),
   rationale and remaining gaps/alternative explanations. These are human
   judgments, not automated confidence scores. Changing a reviewed draft
   returns it to draft status.
4. Freeze a reviewed report. At least one captured article and all fields
   are required. Brief counts cover the entire matching stored corpus; linked record queries may change after freezing, while the captured evidence and computed report payload remain unchanged.
   The system records a warning when no challenging evidence is marked.
   Attached evidence may be outside the date-window scope, and is labeled
   separately from the computed coverage report.
5. View and export an immutable application snapshot (JSON) containing
   dossier, evidence, computed brief, review warnings and SHA-256 digest.
   The checksum detects changes to the payload relative to the stored digest;
   it is not a digital signature, independent audit or protection from someone
   with unrestricted database access. Earlier snapshots survive draft edits
   and evidence removal. Up to 200 captured articles per case and the latest
   100 snapshot metadata are displayed.

## Evaluate the engine

```bash
python -m app.evaluate evaluation/curated_topics.jsonl
```

JSONL accepts unique id, title, optional excerpt, and list of configured topic
labels. Outputs exact multi-label agreement, micro precision/recall/F1,
macro-F1 among supported labels, per-topic support and error IDs. The provided
30 examples are fictional development regression examples, used to tune the
rules; **not independent test data** or a field accuracy measurement. Use
independently labeled, representative held-out examples for genuine model
selection. No trained AI model or external API was added.

## Access and governance

Unauthenticated mode rejects non-loopback Host values. Keep it bound to
127.0.0.1. Authenticated deployment requires the existing strong token,
TLS and isolated network egress. Mutating requests require X-GC-Write: 1
and same-origin browser requests; no cross-origin write permission. Production
still requires a trusted reverse proxy, single process, external security
review, user/role management, retention and backups. Review snapshots are
not agency-certified reports. Verify published claims and independent sourcing
manually before external delivery.
