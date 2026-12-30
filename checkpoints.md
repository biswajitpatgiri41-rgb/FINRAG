# FINRAG Implementation Checkpoints

This file is the authoritative implementation progress record for FINRAG.

Status values: `NOT_STARTED`, `IN_PROGRESS`, `IMPLEMENTED`, `TESTED`, `BLOCKED`.

## Phase checklist

- [x] Phase 1 — Repository Audit and Engineering Foundation — TESTED
- [x] Phase 2 — Database and Persistence Foundation — IMPLEMENTED (PostgreSQL NOT VERIFIED)
- [x] Phase 3 — Authentication and Multi-Tenancy — TESTED (PostgreSQL/SMTP NOT VERIFIED)
- [x] Phase 4 — NVIDIA Model Provider and Provider Contracts — TESTED (live NVIDIA endpoint NOT VERIFIED)
- [x] Phase 5 — Document Upload and Secure Storage — TESTED (SQLite; PostgreSQL and worker execution NOT VERIFIED)
- [x] Phase 6 — PDF and Table Provenance Pipeline — TESTED (SQLite; live PostgreSQL, Docling, and Tesseract OCR NOT VERIFIED)
- [x] Phase 7 — Embeddings and Qdrant Indexing — TESTED (live PostgreSQL, Qdrant, NVIDIA embeddings, and local model execution NOT VERIFIED)
- [ ] Phase 8 — BM25 Hybrid Retrieval and Reranking — NOT_STARTED
- [ ] Phase 9 — LangGraph Research Orchestration — NOT_STARTED
- [ ] Phase 10 — Evidence, Citations and Verification — NOT_STARTED
- [ ] Phase 11 — Streamable HTTP and STDIO MCP Server — NOT_STARTED
- [ ] Phase 12 — Dashboard Workspace and Research UI — NOT_STARTED
- [ ] Phase 13 — Evaluation, Observability and Cost Tracking — NOT_STARTED
- [ ] Phase 14 — Security and Reliability Hardening — NOT_STARTED
- [ ] Phase 15 — Production Deployment and Operations — NOT_STARTED

## Phase 1 of 15 - Repository Audit and Engineering Foundation

- **Status:** TESTED
- **Scope:** Inspect the existing repository and establish repeatable, lockfile-validated development and CI foundations. No financial research features were implemented.
- **Features completed:**
  - Audited all 155 tracked files, root and nested configuration, workspace manifests, package entry points and architecture documents.
  - Confirmed toolchain compatibility: Python 3.13.7, Node.js 24.16.0, pnpm 12.6.0.
  - Confirmed the uv workspace has four Python members; pnpm uses the root package manager declaration and discovers the web application.
  - Added reproducible Prettier/Ruff format scripts and aligned line width, indentation, quotes and LF endings.
  - Normalized formatting in the existing scaffold; no feature behavior was changed.
  - Fixed GitHub Actions paths for this repository root, switched CI to frozen/locked installs, and added format, compile and Python type-check gates.
  - Fixed the README architecture link and documented validation and service commands.
  - Extended ignore coverage for temporary files/directories; verified environment, uploads, database and Next build artifacts are ignored.
  - Verified the frontend, API and MCP STDIO server can be started independently.
- **Important files created or modified:**
  - `.gitattributes`, `.gitignore`, `.prettierignore`, `.prettierrc.json`
  - `package.json`, `pnpm-lock.yaml`, `pyproject.toml`
  - `.github/workflows/ci.yml`
  - `README.md`
  - `checkpoints.md`
  - `data/` `.gitkeep` placeholders
  - Existing Python and frontend source files were mechanically formatted.
- **Architecture decisions taken:**
  - Preserve boundaries: Next.js web, FastAPI API, MCP adapter, worker and shared `finrag_core`.
  - Keep feature implementation and business logic out of Phase 1.
  - Keep model credentials server-side and local document/database artifacts out of Git.
- **Dependencies added or changed:**
  - Added root development dependency Prettier `^3.10.3`; refreshed `pnpm-lock.yaml`.
  - Existing MCP SDK constraint remains `mcp>=1.12,<2`; `uv.lock` resolves MCP 1.30.0 for the current `FastMCP` API.
- **Database migrations added:** None.
- **Project architecture and current implementation status:**
  - `apps/web`: Next.js 15.5.7 dashboard scaffold.
  - `services/api`: FastAPI health/readiness application; API feature modules are not implemented or mounted.
  - `services/mcp`: MCP 1.x STDIO scaffold exposing only `finrag_status`; Streamable HTTP and authorization are not implemented.
  - `services/worker`: entry point only; queue consumer is not configured.
  - `packages/finrag_core`: shared domain package with scaffolded module boundaries.
  - PostgreSQL, Redis and Qdrant are described in infrastructure configuration but no integration services are wired.
- **Development commands:**
  - Install: `uv sync --all-packages`; `pnpm install --frozen-lockfile`.
  - Web: `pnpm dev` (or `pnpm dev:web`).
  - API: `pnpm dev:api`.
  - MCP STDIO: `pnpm dev:mcp`.
  - Validate: `uv lock --check`, `uv run pytest`, `uv run ruff check .`, `python -m compileall -q services packages`, `pnpm lint`, `pnpm typecheck`, `pnpm build`, `pnpm format:check`.
- **Tests created and executed:**
  - `uv lock --check`: passed; 226 packages resolved.
  - `uv run pytest`: 1 passed, 1 Starlette deprecation warning.
  - `uv run ruff check .`: passed.
  - `uv run python -m compileall -q services packages`: passed.
  - `uv run mypy services packages`: passed; no issues in 88 source files.
  - `pnpm install --frozen-lockfile`: passed; pnpm 12.6.0 confirmed the lockfile is current.
  - `pnpm lint`: passed.
  - `pnpm typecheck`: passed.
  - `pnpm build`: passed; Next.js generated 12 routes.
  - `pnpm format:check`: passed; Prettier reports matched files formatted and Ruff reports 93 files formatted.
  - API smoke test: `/health` and `/ready` returned HTTP 200.
  - Web smoke test: `/` returned HTTP 200.
  - MCP STDIO smoke test: initialized and listed `finrag_status`.
  - CI workflow YAML parsed and repository-root paths/lockfile commands were verified.
- **Lint and type-check results:**
  - Ruff: passed.
  - Mypy: passed.
  - ESLint: passed.
  - TypeScript: passed.
- **Build results:**
  - Next.js production build passed.
- **Security issues discovered:**
  - No credential-pattern matches in source/docs; no local `.env` exists. `.env.example` contains blank credential placeholders.
  - Verified `.env`, uploaded data, database files, temporary files/directories, `.next` and TypeScript build metadata are ignored.
  - ESLint explicitly ignores `.next/**` and `next-env.d.ts`.
  - Compose retains its documented `finrag-local-only` PostgreSQL fallback for loopback development; it must not be used for a nonlocal deployment.
  - Tenant authorization, document isolation and secret-safe runtime configuration remain unimplemented in the scaffold.
- **Known limitations and unresolved bugs:**
  - Pytest emitted a Starlette deprecation warning recommending `httpx2`; tests still passed.
  - pnpm reported existing deprecation notices for Next.js 15.5.7 and ESLint 9.39.5; upgrades are outside Phase 1 scope.
  - Docker is unavailable, so Compose and live PostgreSQL/Redis/Qdrant integration checks were not run.
  - Only one automated API health test exists; runtime smoke checks do not substitute for integration tests.
  - At Phase 1 completion, `/ready` reported `not-configured`; Phase 2 now requires database configuration for readiness. API feature endpoints, MCP HTTP/auth/tools and worker queue remain unimplemented.
  - Existing Python files lacked final newlines; formatting normalized the source/docs as part of the requested engineering foundation.
- **Next phase and prerequisites:**
  - Phase 2 — Database and Persistence Foundation.
  - Phase 1 repository, lock, runtime, CI and format foundations are in place; Phase 2 began only after an explicit request.

## Phase 2 of 15 - Database and Persistence Foundation

- **Status:** IMPLEMENTED (SQLite tests and PostgreSQL DDL compilation passed; live PostgreSQL integration NOT VERIFIED/BLOCKED)
- **Scope:** Build the shared asynchronous persistence layer, domain schema, repositories/services, API database lifecycle, Alembic migration, and isolated persistence tests. No financial research workflow or frontend feature was implemented.
- **Features completed:**
  - Added 25 UUID-keyed SQLAlchemy entities covering identity/access, conversations, document provenance/jobs, financial data, integrations, and observability.
  - Added UTC-aware timestamp fields, selective soft deletion, explicit FK delete actions, workspace ownership, composite tenant-consistency constraints, indexes, and unique/check constraints.
  - Added PostgreSQL JSONB with portable SQLite test variants; integration settings reject common secret-bearing keys and credential-bearing URLs.
  - Added async engine/session lifecycle, bounded connection timeout, pool pre-ping, database health errors, and transaction-scoped sessions.
  - Added workspace-access and workspace-scoped document repositories and a reusable access service.
  - Added Pydantic read/create schemas that omit password hashes, secret references, and credential hashes.
  - Added one-way SHA-256 hashing and constant-time verification for high-entropy MCP credentials; the ORM rejects non-digest credential values and non-reference provider secret values.
  - Connected FastAPI lifespan/readiness to the shared database service; readiness returns HTTP 503 when no database is configured or available.
  - Added API-owned Alembic configuration and a reversible initial schema migration.
- **Important files created or modified:**
  - `packages/finrag_core/src/finrag_core/persistence/` (base, database, models, repositories, schemas, services)
  - `services/api/alembic.ini`, `services/api/migrations/env.py`, `services/api/migrations/script.py.mako`
  - `services/api/migrations/versions/037b28bd8f15_create_persistence_schema.py`
  - `services/api/finrag_api/core/config.py`, `core/dependencies.py`, `main.py`
  - `services/api/tests/test_persistence.py`, `services/api/tests/test_health.py`
  - `docs/DATABASE_DESIGN.md`, `services/api/migrations/README.md`
  - `pyproject.toml`, `packages/finrag_core/pyproject.toml`, `services/api/pyproject.toml`, `uv.lock`
- **Architecture decisions taken:**
  - Shared models, DB/session mechanics, repositories, and services belong in `finrag_core`; API owns lifecycle and Alembic.
  - Database URLs are held as Pydantic `SecretStr`; SQL health errors log only the exception class.
  - ORM/repository queries scope tenant-owned records with workspace IDs; composite FKs enforce workspace consistency for linked conversation, document, financial, and MCP records.
  - No app-level transaction retry is applied because automatically replaying writes can duplicate business operations; pool pre-ping and bounded connection timeout address connection reliability.
  - SQLite is used only for isolated automated tests. It is not evidence of live PostgreSQL compatibility.
- **Dependencies added or changed:**
  - Added `sqlalchemy[asyncio]>=2.0` to `finrag-core`.
  - Added `aiosqlite>=0.20` to the root development dependency group.
  - Refreshed `uv.lock`; existing API SQLAlchemy, asyncpg, and Alembic dependencies were reused.
- **Database migrations added:**
  - `037b28bd8f15_create_persistence_schema.py` creates the initial FINRAG persistence schema; downgrade removes only those newly introduced tables.
- **Tests created and executed:**
  - `uv run --all-packages pytest`: 10 passed, 1 existing Starlette/httpx deprecation warning.
  - Coverage includes async initialization and ORM relationships, FK/unique constraints, cross-workspace FK rejection, transaction rollback, workspace access/document isolation, credential hashing and redaction, Alembic upgrade/schema check/downgrade, PostgreSQL-dialect DDL compilation, and readiness without DB configuration.
  - `uv lock --check`: passed; 227 packages resolved.
- **Lint and type-check results:**
  - `uv run --all-packages ruff check .`: passed.
  - `uv run --all-packages python -m compileall -q services packages`: passed.
  - `uv run --all-packages mypy services packages`: passed; no issues in 106 source files.
  - `pnpm lint`: passed.
  - `pnpm typecheck`: passed.
  - `pnpm format:check`: passed; Prettier and Ruff report all checked files formatted.
- **Build results:**
  - No frontend files changed; `pnpm build` was not run.
- **Security issues discovered:**
  - No database credentials or provider/MCP secrets are stored as plaintext fields. Provider configurations use secret references; MCP credentials store hashes only.
  - Tenant-scoped repositories and composite FK constraints prevent unscoped document lookup and cross-workspace links in covered relationships.
  - Readiness intentionally reports 503 when `DATABASE_URL` is unset; `.env.example` remains a blank placeholder.
- **Known limitations and unresolved bugs:**
  - Docker and PostgreSQL tools/services are unavailable in this environment. Live PostgreSQL connectivity, JSONB behavior, and PostgreSQL migration upgrade/downgrade remain **NOT VERIFIED**.
  - SQLite migration and persistence tests passed using disposable temporary databases; no existing database or data was accessed.
  - Research and document business routes do not yet use these repositories; their later phases must call shared services and enforce caller authorization.
  - The targeted tests report one pre-existing Starlette warning recommending `httpx2`; tests pass.
- **Next phase and its prerequisites:**
  - Phase 3 — Authentication and Multi-Tenancy. The persistence models and repositories are ready; Phase 3 adds identity/session policy and tenant authorization.

## Phase 3 of 15 - Authentication and Multi-Tenancy

- **Status:** TESTED (SQLite; live PostgreSQL and SMTP NOT VERIFIED)
- **Scope:** Implement server-side identity, secure credential/session handling, password reset and invitations, workspace membership, RBAC, audit records, and tenant-scoped document/conversation access. No frontend sign-in UI or financial research functionality was added.
- **Features completed:**
  - Added Argon2id password hashing, generic login/registration responses, account-independent login errors, and persistent HMAC-keyed email/IP login throttling.
  - Added opaque access/refresh/CSRF credentials with peppered HMAC digests, short-lived access cookies, refresh rotation, replay detection across prior refresh generations, session listing/revocation, and password-reset revocation of active sessions.
  - Added same-origin and double-submit CSRF validation, credentialed CORS restricted to the configured web origin, HttpOnly access/refresh cookies, and validation-error sanitization so rejected credential inputs are not echoed.
  - Added configured SMTP STARTTLS delivery for password-reset and workspace-invitation email. Tokens are omitted from API responses and placed in URL fragments, not HTTP query strings.
  - Added owner/admin/researcher/viewer membership policy, system-role permission seed data, workspace creation/listing/member management, invitations/acceptance/revocation, and authentication/workspace audit events.
  - Added a workspace-authorized conversation repository; document and conversation reads both verify active user and workspace access server-side.
- **Important files created or modified:**
  - `packages/finrag_core/src/finrag_core/authentication/` (schemas, authentication service, workspace authorization service)
  - `packages/finrag_core/src/finrag_core/persistence/models/identity.py`, `models/__init__.py`, `persistence/repositories.py`
  - `services/api/finrag_api/api/v1/auth.py`, `core/config.py`, `core/dependencies.py`, `core/email.py`, `main.py`
  - `services/api/migrations/versions/cd4b6ca8f376_add_authentication_and_workspace_roles.py`
  - `services/api/tests/test_authentication.py`
  - `.env.example`, `docs/AUTHENTICATION.md`, `ARCHITECTURE.md`, `checkpoints.md`
- **Architecture decisions taken:**
  - Authentication and authorization policy reside in reusable `finrag_core` services; FastAPI routes provide typed HTTP adapters.
  - Passwords use Argon2id. Opaque auth/reset tokens and throttle identifiers are stored only as peppered HMAC digests. A pepper rotation intentionally invalidates active sessions and outstanding reset tokens.
  - Access tokens expire after 15 minutes; refresh tokens expire after 30 days and rotate on each use. Reuse of any consumed refresh token revokes its owning session.
  - API sessions explicitly commit through core services; the request dependency closes read sessions and rolls back on exceptions rather than wrapping commits in a conflicting `session.begin()` block.
  - Workspace IDs are selectors only; all protected operations re-check authenticated active user, workspace state, membership, and role in the backend.
  - SMTP credentials remain server-side; delivery errors are generic and do not include provider response details. The API never returns reset or invitation bearer tokens.
- **Dependencies added or changed:**
  - Added `argon2-cffi>=23.1` and `email-validator>=2.2` to the API service.
  - Updated `uv.lock`; `uv lock --check` passed and resolved 231 packages.
  - SMTP uses Python's standard library; no email-client package was added.
- **Database migrations added:**
  - `cd4b6ca8f376_add_authentication_and_workspace_roles.py` adds auth sessions, refresh-token history, password-reset tokens, workspace invitations, login throttles, authentication audit events, the unique case-insensitive user-email index, and built-in roles/permissions.
  - Upgrade and full downgrade were exercised against a disposable SQLite database. Downgrade preserves role/permission reference data so existing memberships are not deleted.
- **Tests created and executed:**
  - `uv run --all-packages pytest`: **16 passed, 3 warnings**.
  - New cases cover auth API registration/login/logout, secure cookie flags, CSRF rejection, uniform duplicate-registration response, validation error credential redaction, login throttling, refresh rotation/replay revocation, password-reset session revocation, email-bound invitation acceptance/revocation, workspace-isolated document/conversation access, viewer administrative denial, membership revocation, and role migration seeds.
  - Existing persistence tests exercised Alembic upgrade, schema check, and downgrade on temporary SQLite databases. Tests never connected to or modified an existing user database.
- **Lint and type-check results:**
  - `uv lock --check`: passed; 231 packages resolved.
  - `uv run --all-packages ruff check .`: passed.
  - `uv run --all-packages python -m compileall -q services packages`: passed.
  - `uv run --all-packages mypy services packages`: passed; no issues in 113 source files.
  - `pnpm lint`: passed.
  - `pnpm typecheck`: passed.
  - `pnpm format:check`: passed; Prettier and Ruff formatting checks passed.
- **Build results:**
  - No frontend files changed; `pnpm build` was not run.
- **Security issues discovered:**
  - The default FastAPI validation response included rejected inputs; a handler now strips input values, and a test confirms a rejected short password is absent from the response.
  - Duplicate registration and login errors are deliberately uniform. Password reset requests send only via configured SMTP; API response bodies never contain reset or invite tokens.
  - Cookies are secure by default; local `.env.example` explicitly uses HTTP-only-development settings and contains placeholders only.
- **Known limitations and unresolved bugs:**
  - No live PostgreSQL service was available. PostgreSQL row-locking, JSONB, production migration execution and multi-instance lockout behavior are **NOT VERIFIED**; SQLite does not prove those behaviors.
  - No SMTP server/credentials were available. STARTTLS configuration and actual delivery are **NOT VERIFIED**.
  - The frontend does not yet implement sign-in, session refresh, CSRF header handling, password-reset, invitation, or workspace UI; this remains a later UI phase.
  - Login throttling is persisted in PostgreSQL and uses a 15-minute window; reset/invitation email delivery has no dedicated outbound queue or delivery retry worker.
  - Pytest reports one existing Starlette `httpx` deprecation and SQLite/Alembic warnings because expression-index reflection is unsupported. Tests pass; the lowercased email index is created by the migration.
- **Next phase and prerequisites:**
  - Phase 4 — NVIDIA Model Provider and Provider Contracts. Persistence, API configuration, and authentication foundations are in place; provider interfaces and bounded NVIDIA adapter behavior remain to be implemented.

## Phase 4 of 15 - NVIDIA Model Provider and Provider Contracts

- **Status:** TESTED (mocked HTTP; live NVIDIA endpoint NOT VERIFIED)
- **Scope:** Implement provider-independent asynchronous chat contracts and the NVIDIA OpenAI-compatible adapter, including bounded network behavior, structured output, streaming, metadata, health reporting, and API lifecycle wiring. No financial research prompts or orchestration were implemented.
- **Features completed:**
  - Added typed provider-neutral chat messages, tool definitions/calls, request/completion/stream events, token usage, health results, and generic structured completion contracts.
  - Added provider-neutral normalized configuration, authentication, bad-request, rate-limit, availability, timeout, connection, response, incomplete-stream, and provider-selection errors.
  - Implemented the NVIDIA adapter using the existing `httpx` dependency, with server-side `SecretStr` credentials, configured model allow-listing, HTTPS base URL validation, bounded timeout/retry/backoff/`Retry-After`, and concurrency limits.
  - Implemented completion parsing, tool-call argument validation, Pydantic-validated JSON output, incremental SSE tool/content/usage events, and explicit rejection of streams missing a finish reason or `[DONE]`.
  - Added provider registry and gateway so future providers can implement the shared protocol without changing research logic.
  - Added an authenticated `/api/v1/providers/nvidia/health` endpoint; the response contains only safe status/model/latency/error metadata.
  - Added server-side settings for `NVIDIA_API_KEY`, `NVIDIA_BASE_URL`, `NVIDIA_MODEL`, optional `NVIDIA_SECONDARY_MODEL`, timeout, retries, and concurrency. The exact model IDs remain configuration-only; `.env.example` contains placeholders.
- **Important files created or modified:**
  - `packages/finrag_core/src/finrag_core/providers/base.py`, `errors.py`, `nvidia.py`, `registry.py`
  - `packages/finrag_core/tests/test_providers.py`
  - `services/api/finrag_api/core/config.py`, `core/dependencies.py`, `main.py`, `api/v1/providers.py`
  - `services/api/tests/test_provider_health.py`
  - `.env.example`, `docs/MODEL_PROVIDER_DESIGN.md`, `pyproject.toml`, `checkpoints.md`
- **Architecture decisions taken:**
  - The provider contract, registry, typed request/response data, error normalization, and structured validation live in reusable `finrag_core`; provider HTTP calls remain server-side.
  - NVIDIA is registered only when credentials and a primary model are configured. Partially configured NVIDIA settings fail startup rather than silently pretending the provider is available.
  - Model IDs are never hard-coded. The primary MiniMax M3.1 Flash and optional Nemotron 3.5 Bolt E4B are selected by operator-supplied catalog IDs.
  - Provider errors and health results omit response bodies, authorization values, and raw transport messages. Redirects are disabled.
  - The test discovery configuration now includes `packages/`, so core package tests are run by the normal root pytest command.
- **Dependencies added or changed:**
  - No runtime or development dependencies added; existing `httpx`, Pydantic, FastAPI, and pytest dependencies were reused.
  - Updated root `pyproject.toml` pytest discovery to include `packages/`; lockfiles were not changed.
- **Database migrations added:** None.
- **Tests created and executed:**
  - `uv run --all-packages pytest`: **36 passed, 1 skipped, 3 warnings**.
  - The skip is the opt-in live NVIDIA test; it requires `FINRAG_RUN_NVIDIA_LIVE=1`, `NVIDIA_API_KEY`, and `NVIDIA_MODEL`.
  - New mocked tests cover completion metadata and usage, request model/auth payload, HTTP 400/401/429/5xx mapping, bounded rate-limit retry, timeout and connection errors, malformed JSON/tool arguments, typed tool calls, structured output validation, SSE tool deltas and usage, incomplete streams, configured model health, unconfigured registry health, and credential-safe API health output.
- **Lint and type-check results:**
  - `uv lock --check`: passed; 231 packages resolved.
  - `uv run --all-packages ruff check .`: passed.
  - `uv run --all-packages python -m compileall -q services packages`: passed.
  - `uv run --all-packages mypy services packages`: passed; no issues in 116 source files.
  - `pnpm lint`: passed.
  - `pnpm typecheck`: passed.
  - `pnpm format:check`: passed; Prettier and Ruff formatting checks passed.
- **Build results:**
  - No frontend source changed; `pnpm build` was not run.
- **Security issues discovered:**
  - No real NVIDIA credentials were used, emitted, or logged. Tests verify the test credential is absent from completion, error, and health output.
  - The API health route requires the authenticated principal and exposes no secret configuration values.
  - API/provider error normalization intentionally excludes vendor response bodies and raw transport exception text.
  - No model identifier or credential was added to frontend code or tracked environment examples.
- **Known limitations and unresolved bugs:**
  - Live NVIDIA authentication, current model catalog IDs, inference behavior, provider-side tool/JSON-mode compatibility, quota behavior, and network latency are **NOT VERIFIED**; the live test was skipped because opt-in credentials were not provided.
  - Provider health currently uses the NVIDIA `/models` catalog endpoint; live catalog response shape/availability is therefore also unverified.
  - No chat/research API, LangGraph orchestration, MCP integration, token-cost persistence, or provider usage database writes were added; these belong to later phases.
  - Pytest retains one existing Starlette `httpx` deprecation warning and two existing SQLite/Alembic expression-index reflection warnings; the suite passes.
- **Next phase and prerequisites:**
  - Phase 5 — Document Upload and Secure Storage.
  - Phases 2-3 repositories and authenticated principal/workspace authorization services are available; upload and storage operations must remain scoped to backend-authorized workspaces.

## Phase 5 of 15 - Document Upload and Secure Storage

- **Status:** TESTED (SQLite; live PostgreSQL and worker execution NOT VERIFIED)
- **Scope:** Implement authenticated workspace-scoped upload, private storage, document metadata/version/job records, lifecycle APIs, retention, and retries. Parsing and indexing remain in later phases.
- **Features completed:**
  - Added content/MIME/size validation for PDF, CSV, XLSX, DOCX, TXT, and Markdown; filenames are reduced to safe basenames, OOXML packages are bounded and path-checked, and file contents are SHA-256 verified before and after storage.
  - Added a private local filesystem storage adapter that streams to exclusive temporary files and atomically publishes generated UUID keys; no user-controlled filesystem path is used.
  - Added an authenticated API for workspace-scoped upload, listing, details/status, version history, soft deletion, and retry. Mutating requests use same-origin and authenticated CSRF checks.
  - Added workspace quota checks serialized by a PostgreSQL workspace-row lock, checksum duplicate rejection, hashed idempotency keys, upload audit events, queued processing jobs, typed statuses/failure codes, retry transitions, and configurable retention purge.
  - Added an ASGI multipart request-body ceiling and safe HTTP error mapping. Uploaded files are not returned or served from arbitrary filesystem paths.
- **Important files created or modified:**
  - `packages/finrag_core/src/finrag_core/documents/` (validation, storage, statuses, service, job lifecycle, errors)
  - `packages/finrag_core/src/finrag_core/persistence/models/documents.py`
  - `packages/finrag_core/src/finrag_core/persistence/repositories.py`
  - `packages/finrag_core/src/finrag_core/schemas/documents.py`
  - `services/api/finrag_api/api/v1/documents.py`, `core/config.py`, `core/dependencies.py`, `core/middleware.py`, `main.py`
  - `services/api/migrations/versions/2c82f4479bd0_add_document_upload_idempotency.py`
  - `services/api/tests/test_documents.py`, `services/api/tests/test_persistence.py`
  - `.env.example`, `README.md`, `ARCHITECTURE.md`, `docs/DOCUMENT_UPLOAD.md`, `checkpoints.md`, `services/api/pyproject.toml`, `uv.lock`
- **Architecture decisions taken:**
  - The API delegates persistence, validation, authorization, idempotency, quota, storage orchestration, and processing state to reusable `finrag_core` services; routes remain thin typed adapters.
  - Storage keys derive from generated version UUIDs. The optional idempotency key is stored only as a SHA-256 digest; identical retries return the existing document, while conflicting content receives HTTP 409.
  - Database metadata/job/audit records commit only after the stored byte count and hash match the validated upload. Failed DB writes attempt to remove the staged object.
  - Delete is a soft-delete with a configured retention window; quota remains occupied until retention purge.
  - Job lifecycle support does not claim extraction success. The existing worker process is still a scaffold and queued jobs remain queued until worker implementation.
- **Dependencies added or changed:**
  - Added direct API dependency `python-multipart>=0.0.20`; refreshed `uv.lock`.
  - Added no other runtime or development dependencies.
- **Database migrations added:**
  - `2c82f4479bd0_add_document_upload_idempotency.py` normalizes existing document status values, adds the allowed-state check, persists hashed idempotency keys, and adds workspace-scoped idempotency/checksum indexes.
  - SQLite migration upgrade, Alembic schema check, and full downgrade were executed against a disposable test database. Live PostgreSQL migration execution is NOT VERIFIED.
- **Tests created and executed:**
  - Focused document/persistence command: `uv run --all-packages pytest services/api/tests/test_documents.py services/api/tests/test_persistence.py` — **20 passed, 4 warnings**.
  - Full Python suite: `uv run --all-packages pytest` — **48 passed, 1 skipped, 5 warnings**.
  - Covered each supported format, MIME spoofing, oversize files, path traversal sanitization, OOXML archive paths, storage key validation/checksum/deletion, staged-object cleanup on checksum mismatch, chunked request-size rejection, API authentication/CSRF/workspace isolation/viewer denial, idempotent replay/conflict, duplicate rejection, quota, failure/retry/success states, retention purge, migration upgrade/downgrade, and rollback.
  - The single skip is the opt-in live NVIDIA integration test. Warnings are the existing Starlette/httpx deprecation and SQLite/Alembic expression-index reflection warnings; tests pass.
- **Lint and type-check results:**
  - `uv lock --check`: passed; 231 packages resolved.
  - `uv run --all-packages ruff check .`: passed.
  - `uv run --all-packages python -m compileall -q services packages`: passed.
  - `uv run --all-packages mypy services packages`: passed; no issues in 126 source files.
  - `pnpm lint`: passed.
  - `pnpm typecheck`: passed.
  - `pnpm format:check`: passed; Prettier and Ruff formatting checks passed.
- **Build results:**
  - No frontend source changed; `pnpm build` is not required for this phase.
- **Security issues discovered:**
  - No plaintext credentials or user-controlled storage paths were added. Idempotency keys are hashed, upload content is not returned, and error responses omit raw provider/OS details.
  - Tenant access and role checks run in the core service on every operation; viewer upload is rejected. CSRF is enforced for upload/delete/retry.
  - ZIP entry paths, encrypted files, entry count, expansion size, content signatures, MIME, UTF-8, and configured size limits are validated before persistence.
- **Known limitations and unresolved bugs:**
  - PostgreSQL row-lock behavior and migration execution are NOT VERIFIED because no live PostgreSQL service was available.
  - The repository worker has no queue consumer or parser/indexer yet. Jobs are durably queued and can be retried, but remain queued until the later processing phase; uploads are never falsely marked READY.
  - No object-storage adapter implementation, malware scanner, OCR, document parsing, or frontend upload UI is included in this phase.
  - Local tests use disposable SQLite only and do not certify PostgreSQL concurrency behavior.
- **Next phase and prerequisites:**
  - Phase 6 — PDF and Table Provenance Pipeline.
  - Prerequisites: Phase 5 document/version/job records and private storage; implement parsing/indexing in the worker without moving large-document work into API requests.

## Phase 6 of 15 - PDF and Table Provenance Pipeline

- **Status:** TESTED
- **Prerequisites:** Phase 5 document records, queued jobs, and private storage.
- **Scope:** Deterministic PDF text/layout/table extraction, optional OCR and Docling enrichment, and worker-side persistence with original provenance.
- **Features completed:**
  - Added bounded PyMuPDF parsing with configurable page limits, scanned-page detection, table extraction, headings/sections, stable page/table IDs, and exact original page numbers.
  - Added table headers, row labels, raw cells, deterministic `Decimal` values, per-column units, currency, nearby captions/footnotes, page ranges, raw page rows, and conservative multi-page continuation linking.
  - Added explicit warnings for missing/inferred headers, inconsistent structure/units, locale-ambiguous numbers, unreadable pages, OCR absence/uncertainty, and table extraction failures. Extracted tables remain `unverified`.
  - Added an optional Tesseract adapter using argument-list subprocess invocation, bounded image size, pixel limits, and a per-page timeout; OCR confidence is preserved and low confidence is warned.
  - Added an optional lazy Docling layout/table adapter; it is disabled by default and fails explicitly if enabled without the optional dependency.
  - Added a ground-truth cell-accuracy metric. A generated financial table PDF achieved exact header/cell accuracy `1.0`.
  - Implemented shared core worker processing: verify stored size/checksum, extract off the API request path, replace version-scoped pages/tables transactionally, and persist parser/provenance metadata.
  - Added a separately invokable worker that claims queued PDF jobs using row locking. Extraction completion leaves documents `INDEXING`; it does not claim vector indexing or `READY`.
- **Important files created or modified:**
  - `packages/finrag_core/src/finrag_core/ingestion/{schemas.py,pdf.py,ocr.py,docling.py,metrics.py,__init__.py}`
  - `packages/finrag_core/src/finrag_core/documents/{ingestion.py,jobs.py}`
  - `packages/finrag_core/src/finrag_core/persistence/{models/documents.py,repositories.py}`
  - `services/api/migrations/versions/72d9c118b4a1_add_document_table_provenance.py`
  - `services/worker/finrag_worker/{main.py,jobs/document_ingestion.py}`
  - `packages/finrag_core/tests/test_ingestion.py`
  - `services/worker/tests/test_document_ingestion.py`
  - `packages/finrag_core/pyproject.toml`, `services/worker/pyproject.toml`, `uv.lock`
  - `README.md`, `docs/DOCUMENT_UPLOAD.md`, `checkpoints.md`
- **Architecture decisions taken:**
  - PyMuPDF is the deterministic baseline. Docling stays optional and lazily loaded; OCR is optional and never presented as certain without confidence.
  - Uploaded bytes are read only through the private storage abstraction; the worker re-verifies byte size and SHA-256 before parsing.
  - Page/table persistence is version- and workspace-scoped. Reprocessing replaces derived records and clears stale chunks in the same transaction.
  - Table continuation is merged only for adjacent pages with matching headers and edge-position evidence; raw rows and per-page provenance are retained.
  - No LLM is used to parse or calculate financial values. Vector indexing and chunk generation remain later-phase work.
- **Dependencies added or changed:**
  - Moved locked PyMuPDF into `finrag-core` runtime dependencies because the core PDF parser requires it.
  - Kept Docling in the optional `documents` extra; the worker exposes `uv sync --package finrag-worker --extra docling`.
  - Updated `uv.lock`; no Pandas, OCR Python package, or other extraction dependency was added.
- **Database migrations added:**
  - Added revision `72d9c118b4a1` to add JSON/JSONB `document_tables.metadata_json` with an empty-object default.
  - SQLite migration upgrade and downgrade passed; live PostgreSQL migration execution is NOT VERIFIED.
- **Tests created and executed:**
  - Synthetic PDFs: exact financial table values/headers, numeric parsing, units/currency/footnotes, cell accuracy, scanned pages, OCR confidence, unreadable scans, continuation provenance, malformed structure, ambiguous values, and extraction limits.
  - Worker integration: successful page/table persistence and checksum-failure state handling using isolated SQLite and private temporary storage.
  - Exact full-suite result: `uv run pytest` — **58 passed, 1 skipped, 5 warnings**.
  - `uv run pytest` includes the migration upgrade/downgrade test. The one skip is the existing opt-in live-provider test.
- **Lint and type-check results:**
  - `uv run ruff check .` — passed.
  - `uv run --all-packages mypy services packages` — passed; no issues in 134 source files.
  - `uv run ruff format --check` on all Phase 6 Python files — passed.
  - A whole-repository format check also reported the unchanged, pre-existing `scripts/benchmark_models.py`; it was left untouched as unrelated.
- **Build results:**
  - `uv run --all-packages python -m compileall -q services packages` — passed.
  - `uv lock --check` — passed; 231 packages resolved.
  - No frontend files changed; frontend lint, type-check, and build were not run.
- **Security issues discovered:**
  - No credentials or raw document contents are written to logs or API responses by the new worker path.
  - PDF size is bounded by the upload/worker cap; parsing enforces a page limit. OCR rendering enforces a pixel cap, and Tesseract is invoked without a shell with a timeout.
  - Documents remain untrusted. Docling is disabled by default and is not sandboxed or given a hard wall-clock limit; enable it only in a controlled worker environment.
- **Known limitations and unresolved bugs:**
  - Live PostgreSQL locking/migration, live Docling conversion, and live Tesseract OCR were NOT VERIFIED; extraction/OCR tests use generated PDFs and a mocked OCR backend.
  - Only PDF jobs are claimed. Other previously supported upload formats remain queued until their extraction adapters are implemented.
  - At Phase 6 completion, documents remained `INDEXING`; Phase 7 below now queues indexing and marks them `READY` only after successful vector writes.
  - Table/unit inference is heuristic and locale-sensitive. Ambiguous values are flagged; extracted numbers are not independently validated against financial statements.
  - A worker interrupted after claiming a job can leave it `running`; stuck-job recovery and broader worker reliability are deferred.
- **Next phase and prerequisites:**
  - Phase 7 — Embeddings and Qdrant Indexing (completed below).
  - Its prerequisites were the version-stable page/table provenance outputs, workspace-filtered indexing, and keeping documents unready until indexing succeeds.

## Phase 7 of 15 - Embeddings and Qdrant Indexing

- **Status:** TESTED (SQLite and mocked external services; live PostgreSQL, Qdrant, NVIDIA embeddings, and local model execution NOT VERIFIED)
- **Prerequisites:** Phase 6 chunk schemas and provenance.
- **Planned scope:** Structure-aware stable chunks; local and optional NVIDIA embeddings; dimension- and model-isolated Qdrant collections; persisted BM25 source; retryable indexing jobs; workspace-scoped deletion and recovery.
- **Features completed:**
  - Added deterministic, version-scoped text and table chunks that retain workspace/document/version IDs, page and table provenance, sections, headers, units, currency, footnotes, extraction warnings, quality signals, and stable chunk IDs.
  - Added local SentenceTransformer (BGE/E5) and optional NVIDIA OpenAI-compatible embedding providers, bounded batching, input/output validation, explicit provider errors, timeouts, retries, and embedding-space identity.
  - Added a Qdrant REST adapter using the existing HTTPX dependency. Collections are isolated by provider, exact model ID, and vector dimension; upserts and deletes are idempotent and workspace-scoped.
  - Added canonical PostgreSQL chunk persistence with BM25 tokens and a workspace-bound BM25 index foundation. Ranked and hybrid retrieval remain Phase 8.
  - Added shared indexing/re-index services, worker job claims, streamed embedding and vector upsert batches, retry recovery for partial vector writes, and deletion cleanup across managed collections.
  - Connected PDF extraction completion to a separate indexing job. Documents become `READY` only after all vectors are written.
- **Important files created or modified:**
  - `packages/finrag_core/src/finrag_core/ingestion/chunker.py`
  - `packages/finrag_core/src/finrag_core/providers/embeddings.py`
  - `packages/finrag_core/src/finrag_core/embeddings/service.py`
  - `packages/finrag_core/src/finrag_core/retrieval/vector_search.py`
  - `packages/finrag_core/src/finrag_core/retrieval/bm25.py`
  - `packages/finrag_core/src/finrag_core/persistence/indexing.py`
  - `packages/finrag_core/src/finrag_core/documents/indexing.py`
  - `services/worker/finrag_worker/jobs/document_indexing.py`
  - `services/worker/finrag_worker/main.py`
  - `packages/finrag_core/tests/test_indexing.py`
  - `services/worker/tests/test_document_ingestion.py`
  - `.env.example`, `README.md`, `docs/DOCUMENT_UPLOAD.md`, and new `docs/INDEXING_PIPELINE.md`
- **Architecture decisions taken:**
  - Keep extraction, chunking, embedding, indexing, retry, and cleanup logic in `finrag_core`; worker is an adapter and API does not directly write vectors.
  - Stream embedding and upsert batches to bound vector memory. If a later batch fails, the document stays unready; retry clears partial vectors for that version before writing again.
  - Use a separate Qdrant collection per embedding space; same dimensions do not make different models compatible. Re-index into a new collection, validate/cut over retrieval, then retire the old collection.
  - Persist BM25 tokenization alongside canonical chunks; implement retrieval ranking and hybrid fusion in Phase 8.
  - Do not pin an embedding profile on jobs yet; all workers processing a re-index operation must use the same configured embedding/indexing version.
- **Dependencies added or changed:**
  - Added optional `sentence-transformers` local-model support through the worker `indexing` extra.
  - Removed unused `qdrant-client`; Qdrant uses the existing HTTPX REST client. `uv.lock` updated and validated.
- **Database migrations added:** None. Existing workspace-scoped chunk JSON metadata and processing-job types support indexing.
- **Tests created and executed:**
  - Added mocked provider/Qdrant tests for stable chunks, page/table provenance, model/dimension isolation, response failures, retries, TLS enforcement, BM25 workspace isolation, and idempotent Qdrant operations.
  - Added SQLite worker tests for extraction-to-index job handoff, indexing idempotency, duplicate re-index enqueue, later-batch embedding failure, partial upsert failure/retry, document deletion cleanup, and retry behavior.
  - Exact full-suite result: `uv run pytest` — **76 passed, 1 skipped, 5 warnings**. The skip is the existing opt-in live-provider test. Warnings are the existing Starlette `httpx` deprecation and SQLite/Alembic expression-index reflection warnings.
- **Lint and type-check results:**
  - `uv run ruff check .` — passed.
  - `uv run mypy .` — passed; no issues in 140 source files.
  - `uv run ruff format --check` for all 15 changed Python files — passed.
  - `git diff --check` — passed.
- **Build results:**
  - `uv run python -m compileall -q services packages` — passed.
  - `uv lock --check` — passed; 225 packages resolved.
  - No frontend files changed; frontend lint, type-check, and build were not run.
- **Security issues discovered:**
  - No credentials or document text are logged by the indexing path; credential-pattern scan of the new provider/config/test files found no committed credential values.
  - NVIDIA and remote Qdrant use HTTPS; Qdrant plaintext HTTP is restricted to loopback.
  - Tenant scoping is enforced in indexing repositories, BM25 construction, and vector delete filters. Vector retrieval authorization remains for Phase 8.
- **Known limitations and unresolved bugs:**
  - Live PostgreSQL locking, live Qdrant behavior, NVIDIA embedding calls, local SentenceTransformer model downloads, and production worker deployment were NOT VERIFIED; tests use SQLite and mocked external services.
  - PDF is the only extraction job type currently implemented; other accepted upload formats remain queued.
  - Re-index jobs do not pin an embedding profile, so workers must be drained and configured consistently for a model cutover.
  - A worker terminated without graceful cancellation can leave a running job; stale-job lease recovery remains unimplemented.
  - BM25 ranking/fusion, vector search APIs, and cross-encoder reranking are deferred to Phase 8.
- **Next phase and prerequisites:**
  - Phase 8 — BM25 Hybrid Retrieval and Reranking.
  - Prerequisites: expose workspace-authorized retrieval over the new vector/BM25 indexes, add ranked retrieval and hybrid fusion, then apply cross-encoder reranking and retrieval metrics.

## Phase 8 of 15 - BM25 Hybrid Retrieval and Reranking

- **Status:** NOT_STARTED
- **Prerequisites:** Phase 7 vector indexing.
- **Planned scope:** BM25, rank fusion, cross-encoder reranking and retrieval metrics.

## Phase 9 of 15 - LangGraph Research Orchestration

- **Status:** NOT_STARTED
- **Prerequisites:** Phase 4 provider contracts and shared core services from Phases 6-8.
- **Planned scope:** Typed state, bounded workflows, strict tools and deterministic financial calculations.

## Phase 10 of 15 - Evidence, Citations and Verification

- **Status:** NOT_STARTED
- **Prerequisites:** Phase 9 orchestration and Phase 6 provenance pipeline.
- **Planned scope:** Citation correctness, evidence verification and source-grounded answer constraints.

## Phase 11 of 15 - Streamable HTTP and STDIO MCP Server

- **Status:** NOT_STARTED
- **Prerequisites:** Shared core services, Phase 3 authorization, and MCP 1.x compatibility.
- **Planned scope:** Authenticated remote HTTP transport, local STDIO testing and typed MCP tools.

## Phase 12 of 15 - Dashboard Workspace and Research UI

- **Status:** NOT_STARTED
- **Prerequisites:** Phases 3-11 and stable frontend API contracts.
- **Planned scope:** Login/workspace shell, upload/status UI, research chat, source viewer, history and inline citations.

## Phase 13 of 15 - Evaluation, Observability and Cost Tracking

- **Status:** NOT_STARTED
- **Prerequisites:** Retrieval and research implementations from Phases 6-10.
- **Planned scope:** RAGAS, Recall@K/MRR/faithfulness/citation metrics, latency percentiles, usage and cost reporting.

## Phase 14 of 15 - Security and Reliability Hardening

- **Status:** NOT_STARTED
- **Prerequisites:** Phases 2-13.
- **Planned scope:** Guardrails, load/reliability tests, security review, and production-readiness checks.

## Phase 15 of 15 - Production Deployment and Operations

- **Status:** NOT_STARTED
- **Prerequisites:** Phase 14 security/reliability gates.
- **Planned scope:** Deployment configuration, operational runbooks, service monitoring, backups, and release validation.
