# Phase 4 — review workflow (v0.6.0)

This is a public-source analyst pilot, not accreditation, independent factual
verification or a production security certification. All new write endpoints
require named accounts and server-side role checks. The old single-operator
mode remains available for compatibility; it cannot use the new write paths.

## Upgrade and start

Stop the app and worker, back up the actual database, migrate a separate copy
first, then migrate the working database only after verifying it.

```bash
python -m pip install -e ".[dev]"
python -m alembic upgrade head
python -m alembic check
python -m app.accounts add operator --role admin
python -m app.accounts add analyst1 --role analyst
python -m app.accounts add reviewer1 --role reviewer
python -m app.accounts add reader1 --role viewer
python -m app.accounts list
```

Each command prompts twice for a distinct strong password of at least 16
characters; never put passwords in commands, files or Git. Use 4 actual
accounts, not accounts shared by multiple analysts. In the local .env, set:

```dotenv
GC_AUTH_MODE=accounts
```

Run:

```bash
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Open http://127.0.0.1:8000/workflow and provide the named account username and
password in your browser's Basic-auth prompt. Use a different browser profile
or private browsing session for a different account; closing that profile
clears browser credentials. To revoke access, disable the account or rotate
its password. No paid APIs are needed. Existing dashboards remain usable.

For deployed PostgreSQL, use the environment variables in
[Phase 2 setup](PHASE2_COLLECTION.md), set GC_AUTH_MODE=accounts, and set
GC_PUBLIC_ORIGIN to the actual HTTPS origin behind a trusted proxy.
Keep the backend bind local and require TLS for remote access. The legacy
GC_ACCESS_TOKEN is not used in account mode, even if present.

```bash
docker compose -f compose.postgres.yaml up -d --build
docker compose -f compose.postgres.yaml exec app python -m app.accounts add operator --role admin
docker compose -f compose.postgres.yaml exec app python -m app.accounts add analyst1 --role analyst
docker compose -f compose.postgres.yaml exec app python -m app.accounts add reviewer1 --role reviewer
```

The app denies authenticated routes until a valid named account exists. Create
a viewer similarly if needed. For the SQLite Compose pilot omit the -f option.
Do not deploy several writers on SQLite.

## Roles

| Role | Permissions |
| --- | --- |
| admin | Source review and collection; dossier edits, grades, claims, notes, submission; approve/reject a different account's submission; audit/account read views |
| analyst | Dossier edits, evidence capture, grades, claims, notes, report submission; read decisions; no source-admin writes or approvals |
| reviewer | Read drafts and judgments; approve/reject another named account's frozen submission; no draft writes |
| viewer | Public-source coverage/monitoring and approved reports only; no draft dossiers or grading/claim histories |

Account management is trusted CLI only (this avoids a remote password
management write surface). Commands:

```bash
python -m app.accounts role analyst1 analyst
python -m app.accounts password analyst1
python -m app.accounts disable analyst1
python -m app.accounts enable analyst1
python -m app.accounts prune-throttles
```

Named account credentials use random per-account salts and a fixed scrypt
password derivation configuration. No password or password hash is returned
by the account API or logged in the audit details. The shared database
reserves credential-attempt slots before password hashing; 10 attempts per
five-minute fixed window per ASGI peer and known account. Correct credentials
refund their reservation; unsuccessful attempts remain counted until the window
expires. Four concurrent KDF slots per process limit concurrent memory use.
Over-limit requests receive 429, and an unavailable authentication database
fails closed. A trusted proxy may group peer addresses; do not trust arbitrary
forwarded headers. Configure proxy-level request/connection limits as a second
layer. Expired throttle rows can be pruned by the trusted CLI. These are
baseline limits, not a complete DoS defense or enterprise identity provider.
Basic credentials are browser-cached and revalidated per request; remote
deployment requires HTTPS. No SSO, MFA or central session logout is implemented.

Existing explicit same-origin CSRF guards apply to all writes, including
behind HTTPS reverse proxies: one X-GC-Write: 1 header, the configured exact
browser Origin when present, reject cross-site fetch metadata; no CORS.
Legacy Basic access stays single-operator and is not the new rate-limited
account mode; switch to named accounts before using Phase 4 workflow.

## Analyst method

Start with a dossier in /research and capture stored articles. In /workflow:

1. Rate source reliability **A–F**, separately from **1–6** information
   credibility. A reliable, B usually reliable, C fairly reliable, D not
   usually reliable, E unreliable, F cannot judge. 1 confirmed, 2 probably
   true, 3 possibly true, 4 doubtful, 5 improbable, 6 cannot judge. Every
   revision needs a reason and records the analyst, timestamp and frozen
   source/record details. These are human judgments, not computed scores;
   review evidence manually.
2. Create a claim within a case file. Assess it as unconfirmed, corroborated,
   disputed or false and assign low, medium or high confidence plus a reason.
   Cite captured article IDs for supporting and opposing records. Corroborated
   requires two supporting records with different reviewed publisher labels;
   labels do not prove editorial independence. Disputed needs evidence on both
   sides; false needs opposing evidence. None of these rules prove truth.
   All assessments are appended, not overwritten; original cited records
   are captured with their source attribution.
3. Append case notes. They remain staff-only, and aren't automatically copied
   into an approved report. Use the research desk for case creation and
   article capture. Draft edits are serialized by case row; the legacy
   dossier editor does not offer full optimistic revision conflict detection,
   so coordinate edits to the same case.
4. Submit an explicit three-section frozen brief: what we know, what we assess,
   what is missing. Known and assessed sections must cite captured article IDs,
   and missing may cite records too. Every cited ID must resolve to the attached
   source records. The brief freezes the text, all attached evidence, current
   grade judgments, claim assessments (up to 100 claims), confidence and a
   checksum. Narrative accuracy and completeness still require human review.
5. A different named reviewer/admin inspects the exact digest, verifies the
   evidence and confirms approval or rejection with rationale. Once decided,
   a submission cannot be decided again. A revision requires a new submission.
   The export endpoint releases only approved, checksum-matching snapshots.
   A viewer can only access approved reports. Prior single-operator review
   snapshots remain historical staff records; do not treat them as newly
   approved reports. Named accounts cannot use the old self-review write path.

The desk provides recorded article links, source and article grade history,
claim assessment history, report sections, decisions and audit/account history.

## Provenance and audit

Migration 0007 adds first_seen_at (backfilled from actual stored collection
time) and SHA-256 of stored title, excerpt, canonical URL, original URL, and
publication timestamp as serialized in the app. Unknown publication times
remain unknown; no dates are invented. Old historical capture snapshots are
not rewritten to pretend a hash was present when captured. For new and
edited article content, the digest is maintained by the ORM; first-seen and
collection timestamps cannot be edited through supported application writes.
A digest checks stored-content consistency, not publisher authenticity or the
full original page outside the feed.

Application mutations append audit records in the same database transaction:
named actor (or system/legacy/CLI), action, record type/ID, changed fields and
timestamp. Sensitive credentials and large frozen evidence bodies are omitted
from audit details; references retain access to the affected objects. Collection
runs separately retain acquisition status. Migration does not invent historical
actors or changes. Audit does not track direct SQL/database administrator
actions and is not an externally signed or tamper-proof ledger. Set access,
retention and secure backup policies before deployment. Offline transfer to
PostgreSQL requires both databases migrated to the current head (0008 for v0.7), target empty, and all
writers stopped, per Phase 2 instructions.

## API and verification

New routes use /api/v1/workflow. GET /me displays current role. Grades are at
/sources/{id}/grades and /articles/{id}/grades; case notes, claims, submissions
are at /cases/{id}/notes, /cases/{id}/claims, /cases/{id}/submissions. Claims
are assessed using /claims/{id}/assessments. /submissions and /submissions/{id}
read frozen drafts by role, /submissions/{id}/decision records one decision,
and /submissions/{id}/release exports approved reports. Staff grade/claim
history and admin audit/account lists support pagination. Consult the generated
API docs for payloads; never submit private-person tracking or private account
data.

```bash
python -m pytest -q
python -m ruff check app tests migrations
python -m alembic check
python -m pip install -e ".[dev,browser]"
python -m playwright install chromium
GC_BROWSER_TEST=1 python -m pytest -q tests/test_browser.py
GC_SCALE_TEST=1 python -m pytest -q -s tests/test_phase1_scale.py
```

Windows CMD: set environment variables using `set NAME=value`, then run the
Python command. The PostgreSQL CI integration uses a dedicated empty database
and GC_TEST_POSTGRES_URL. Do not point it at a working database.

Remaining limitations: no user's actual data or actual reverse proxy was
available for tests; local and CI tests use synthetic fixtures. Security review,
live-source validation, multi-tenant isolation, MFA, long-running capacity
tests, external immutable audit storage and true factual/independence
verification are not completed. No later phase is included.
