# Security baseline

Set GC_PRODUCTION=true and GC_ACCESS_TOKEN to a random secret of at least 32 characters. Use HTTPS at a trusted reverse proxy; never expose Basic authentication over plaintext HTTP. The username is analyst. This is single-operator access control, not enterprise identity or role management.

Only trusted operators may configure RSS sources using the CLI. DNS checks alone do not eliminate DNS rebinding; enforce network egress restrictions in production. Feed redirects and environment proxies are disabled. No public ingestion endpoint exists. Do not collect restricted or private content.

Remaining requirements before commercial deployment: independent penetration testing, rate limiting, secret rotation, identity management, source licensing review, backup/restore verification and network-level egress controls.
