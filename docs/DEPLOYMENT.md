# Deployment

Install Docker with Compose. Generate a random secret using python -c "import secrets; print(secrets.token_urlsafe(32))" and set GC_ACCESS_TOKEN in your environment or local .env (never commit it).

Run docker compose up --build -d. Open http://localhost:8000/dashboard using username analyst and your secret. The default port is bound to loopback only. For remote access use a trusted HTTPS reverse proxy; do not expose plaintext Basic authentication.

Run docker compose exec app python -m app.cli add-source NAME URL for a permitted RSS feed, then docker compose exec app python -m app.cli collect.

The data volume persists SQLite. Back up using SQLite's online backup mechanism; test restoration before production. Single instance only. Network egress controls and independent security review are required for commercial hosting.

No live hosting provider is configured by this change.

For named-account mode and second-person approval, follow [Phase 4 PostgreSQL/Compose setup](PHASE4_WORKFLOW.md). GC_AUTH_MODE=accounts disables the legacy shared token.
