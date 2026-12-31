# FINRAG Database Design

PostgreSQL is the authoritative store for identity, workspace authorization,
documents and provenance, conversations, financial observations, integrations,
and audit/evaluation records. SQLAlchemy models, repositories, and reusable
services live in `packages/finrag_core`; FastAPI owns connection lifecycle and
Alembic migrations.

## Persistence model

All entity IDs are UUIDs. Creation/update timestamps are timezone-aware UTC;
entities that are retained after removal use a nullable `deleted_at` field.
Foreign keys specify deletion behavior, and named indexes and unique/check
constraints support tenant-scoped access and valid records.

- **Identity:** `users`, `workspaces`, `workspace_memberships`, `roles`,
  `permissions`, and the `role_permissions` association.
- **Conversations:** `conversation_sessions`, `chat_messages`,
  `tool_executions`, and `research_artifacts`.
- **Report generation:** `research_reports` stores workspace/conversation-scoped
  jobs, bounded retry state, expiring worker leases, and checksummed private
  export metadata; report bytes remain in local development storage or R2.
- **Documents:** `documents`, `document_versions`, `document_pages`,
  `document_tables`, `document_chunks`, and `document_processing_jobs`.
- **Financial data:** `companies`, `financial_periods`,
  `financial_observations`, and `financial_metrics`.
- **Integrations:** `model_provider_configurations`, `mcp_connections`, and
  `mcp_access_credentials`.
- **Observability:** `audit_events`, `model_usage`, and `evaluation_runs`.

Workspace-owned data is queried with an explicit workspace ID. Composite
foreign keys additionally prevent cross-workspace links in conversation,
document-provenance, financial-observation, and MCP-credential relationships.
Workspace-access checks include the owner and explicit memberships.

Structured fields use JSON with a PostgreSQL JSONB type variant. Credentials
are never stored as plaintext: provider settings carry a secret-store
reference (`env://`, `secret://`, or `vault://`), MCP access credentials are
stored as SHA-256 hashes of high-entropy tokens (minimum 32 characters), and
integration JSON and URLs reject common credential-bearing fields. Public
Pydantic read schemas omit password hashes, credential hashes, and secret
references.

Document versions preserve page numbers, table numbers, chunk indices, and
source links. PostgreSQL remains the canonical source for authorization and
provenance; vector results must be re-authorized against canonical records
before content is returned.

## Runtime and migrations

The API reads `DATABASE_URL` from the server environment or `.env` as a
Pydantic `SecretStr`. PostgreSQL URLs use the asyncpg driver. The API lifespan
creates and disposes the shared async engine; readiness executes a database
health check and reports HTTP 503 when the database is missing or unavailable.
Repositories and service functions own application queries; API routes must
not issue SQL directly.

The async PostgreSQL pool is configured with `DATABASE_POOL_SIZE` (default 5),
`DATABASE_MAX_OVERFLOW` (10), `DATABASE_POOL_TIMEOUT_SECONDS` (30), and
`DATABASE_POOL_RECYCLE_SECONDS` (1800). These values bound per-process
connections and must be sized against the database connection budget and
replica count. `pool_pre_ping` remains enabled. SQLite test engines do not
receive PostgreSQL pool options.

Remote PostgreSQL connections require certificate- and hostname-verified TLS
(`sslmode=verify-full` through asyncpg). The engine applies that mode when the
URL does not already specify it and rejects weaker remote `sslmode` settings.
Explicit loopback hosts (`localhost`, loopback IPs, and `*.localhost`) remain
available for local development. PostgreSQL URLs must specify a host so an
implicit environment-selected remote host cannot bypass the TLS policy. The
system trust store is used unless the database URL supplies an appropriate
verified root certificate configuration. A live staging handshake still must
be tested.

For a Cloudflare deployment, Hyperdrive can sit between the API and the
selected PostgreSQL provider. Set `DATABASE_URL` to the Hyperdrive-provided
connection string only after confirming the deployed Python runtime supports
the asyncpg connection path and verified TLS policy. Hyperdrive does not change
PostgreSQL's role as the relational source of truth. No Hyperdrive binding,
live connection, failover behavior, or migration execution has been verified
in this repository.

The migration entry point is `services/api/alembic.ini`:

```powershell
$env:DATABASE_URL = "postgresql+asyncpg://user:password@localhost:5432/finrag"
uv run --package finrag-api alembic -c services/api/alembic.ini upgrade head
```

The first migration creates only FINRAG tables and its downgrade removes only
those tables. Tests run against isolated, disposable SQLite databases; that
does not verify PostgreSQL-only behavior or substitute for a live PostgreSQL
integration test.

`model_usage` stores provider/model identifiers, token counts, nullable cost,
price currency and source/effective timestamp, latency, request/correlation
IDs, workspace, and optional conversation linkage. Migration
`9a6d2c1f4b83` adds pricing-provenance checks and a workspace-consistent
conversation foreign key.

Workspace usage aggregates are authorized by the application for OWNER/ADMIN
roles. PostgreSQL row-level security and per-workspace database roles are not
configured. Production role separation, TLS requirements, backup/restore
drills, replication/failover, and migration execution against live PostgreSQL
remain untested deployment work.

## Backup and recovery operations

Back up PostgreSQL with the selected provider's managed, point-in-time recovery
and snapshot features. Store backups in a separate account/project with
encryption and restricted restore permissions. Before release, document the
retention window and RPO/RTO, test restoring a backup into an isolated database,
run `alembic upgrade head` on that restored copy, and verify tenant-scoped
document metadata and audit history. A successful SQLite migration test is not
a PostgreSQL backup or recovery drill.
