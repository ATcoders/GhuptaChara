# Security baseline

Set GC_PRODUCTION=true and GC_ACCESS_TOKEN to a random secret of at least 32 characters. Use HTTPS at a trusted reverse proxy; never expose Basic authentication over plaintext HTTP. The username is analyst. This is the legacy single-operator mode. For Phase 4 named accounts use GC_AUTH_MODE=accounts and [the workflow setup](PHASE4_WORKFLOW.md).

Only trusted operators may configure RSS sources using the CLI. DNS checks alone do not eliminate DNS rebinding; enforce network egress restrictions in production. Environment proxies are disabled. Feed requests follow at most three HTTP redirects manually; relative Location values are resolved against the current URL. Every hop is publicly validated and pinned to a checked numeric address, with TLS hostname verification. Loops, missing Location, private destinations and HTTPS downgrade are rejected. No cookies or credentials are forwarded. A 30-second total deadline covers DNS, connection, TLS, headers, redirects and body; the per-operation timeout is at most 10 seconds. A bounded eight-slot download pool prevents unbounded resolver threads. On deadline, the caller returns and active connected sockets are shut down; the OS resolver may finish later. No public ingestion endpoint exists. Do not collect restricted or private content.

Remaining requirements before commercial deployment: independent penetration testing, rate limiting, secret rotation, identity management, source licensing review, backup/restore verification and network-level egress controls.

Phase 2 retains all fetch safeguards and scopes validators to the exact URL; durable source leases and shared host cooldowns apply to both scheduled and manual collectors. Scheduling requires explicitly reviewed, enabled HTTPS sources. Deploy multiple writers only with PostgreSQL. No new public write endpoints were introduced; source scheduling is trusted CLI only.

## HTTPS reverse proxy and CSRF

If TLS terminates upstream and the app receives HTTP, set the **exact single**
browser-facing HTTPS origin using the trusted environment configuration, e.g.:

```dotenv
GC_PUBLIC_ORIGIN=https://intelligence.example
```

Use the actual host and optional nondefault HTTPS port, no application path,
query, credentials or wildcard. Restart/recreate the app after changing it.
In legacy mode the setting requires a GC_ACCESS_TOKEN at least 32 characters; account mode requires valid named-account credentials. Both Compose
files pass it from .env when set. If unset, the existing ASGI-request origin
comparison applies; unauthenticated use remains loopback-only.

The configured origin takes precedence over the backend HTTP scheme and
internal host. Non-read requests still require one X-GC-Write: 1 header and,
when provided by the browser, exactly one matching Origin. Cross-site
Sec-Fetch-Site, missing write header, unrelated origins, wrong schemes/ports
and malformed/duplicate Origins are rejected. Non-browser clients may omit
Origin but still need authentication and the explicit write header. The app
does not enable CORS or use untrusted Forwarded/X-Forwarded-* values to expand
the allowed origin. Keep the backend inaccessible from the public network;
configure the proxy to terminate TLS and forward the intended host, and
restrict Uvicorn's forwarded-header trust to the actual proxy IPs if used.
Do not use a wildcard allowed origin or wildcard forwarded proxy trust.

The test simulates an HTTPS browser Origin with an HTTP internal backend and
verifies real authenticated dossier creation, plus malicious-origin failure
cases. The operator's actual reverse proxy/TLS certificate configuration
was not available for verification.

Phase 3 adds read-only monitoring endpoints and a CSP-protected monitoring desk. Watchlist changes and alert acknowledgement use a trusted local operator CLI; no new browser write endpoints or outbound webhook requests are enabled. Collected text is rendered as text, and source links are restricted to HTTP(S) without credentials in the monitoring desk.

Phase 4 account mode adds shared database credential-attempt reservations, scrypt hashes, distinct admin/analyst/reviewer/viewer roles, transactional audit and two-person report approval. See [Phase 4 workflow](PHASE4_WORKFLOW.md) for exact controls and limitations. Legacy mode remains for compatibility and cannot invoke the new writes.
