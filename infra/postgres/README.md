# PostgreSQL

Local development uses the digest-pinned PostgreSQL 17 image in the root
Compose file, SCRAM host authentication, a loopback-only published port, a
healthcheck, and a named data volume. Its fallback password is explicitly
local-only.

Schema changes remain Alembic-managed. Run `uv run --package finrag-api alembic
-c services/api/alembic.ini upgrade head` with a configured async PostgreSQL
`DATABASE_URL`. SQLite migration tests do not establish PostgreSQL behavior.
Production needs separate least-privilege service credentials, TLS, backup and
restore drills, retention, monitoring and migration rehearsals; these are not
configured or verified here.
