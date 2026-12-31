# FINRAG Production Implementation Roadmap — Cloudflare

This roadmap is based on the 2026-12-31 repository audit. It does not claim
that the listed work is complete or that deployment is approved.

Allowed task statuses: `NOT_STARTED`, `IN_PROGRESS`, `IMPLEMENTED`, `TESTED`,
`BLOCKED`. “Implemented” is not equivalent to live-tested or production-ready.

## Phase 0 — Establish the audited baseline

### 0.1 Record repository state and local evidence — `TESTED`

- **Task:** Inventory the current repository, verify relevant paths and tests,
  and create the audit and blocker record.
- **Relevant files:** `README.md`, `ARCHITECTURE.md`, `checkpoints.md`,
  `FINAL_IMPLEMENTATION_REPORT.md`, Python/Node manifests, `services/`,
  `packages/`, `apps/web/`, `services/api/migrations/`, `.github/workflows/`,
  Dockerfiles and Compose.
- **Dependencies:** Existing workspace and local toolchain.
- **Expected output:** Dated and reproducible baseline, current status and
  unresolved gates.
- **Acceptance criteria:** Every result distinguishes local, mocked, vendor-
  documented, live-tested, and unverified evidence; no secret values appear.
- **Required tests:** Full available Python suite, lint/type/format, lock and
  dependency audits, frontend checks/build, Alembic head/history and synthetic
  benchmark.
- **Deployment implications:** No deployment. Cloudflare is not configured.
- **Evidence:** See `PRODUCTION_READINESS_AUDIT.md`; `uv audit`, Python format,
  and Windows standalone build remain failed gates.

## Phase 1 — Select the Cloudflare topology

### 1.1 Decide web runtime and compatibility path — `NOT_STARTED`

- **Task:** Compare OpenNext and Cloudflare's recommended vinext path against
  this Next.js 15 App Router app. Treat vinext's documented beta status as a
  production risk; select only after compatibility and preview evidence.
- **Relevant files:** `apps/web/package.json`, `apps/web/next.config.*`,
  `apps/web/src/app/`, `apps/web/src/lib/api.ts`, new Wrangler/OpenNext config.
- **Dependencies:** Cloudflare account/domain, target Next.js behavior,
  supported runtime and deployment policy.
- **Expected output:** Approved adapter, routing/data-cache design, environment
  map and explicit rollback plan.
- **Acceptance criteria:** Compatibility check has no unresolved critical
  items; production preview covers auth cookies, all routes, streaming,
  caching/isolation, error handling, uploads and asset delivery.
- **Required tests:** Adapter compatibility check, `wrangler dev`/preview,
  frontend unit/E2E tests, build and smoke tests.
- **Deployment implications:** Defines Worker entrypoint, bindings, assets,
  compatibility date, route/domain and build/deploy pipeline.

### 1.2 Select backend and data-service placement — `NOT_STARTED`

- **Task:** Decide which components run in Workers versus paid Containers and
  how API, MCP, document worker, PostgreSQL, storage, vector search, queues,
  SMTP and telemetry communicate.
- **Relevant files:** `infra/docker/python.Dockerfile`, `apps/web/Dockerfile`,
  `docker-compose.yml`, service entrypoints, core adapters and new Cloudflare
  deployment configuration.
- **Dependencies:** Container pricing/regions, package compatibility, expected
  uploads, indexing duration, concurrency, data residency and RPO/RTO.
- **Expected output:** Deployment topology and sequence/data-flow diagram in
  deployment documentation, with resource and cost estimates.
- **Acceptance criteria:** No durable state depends on Worker/container local
  disk; every binding/service has an explicit auth, TLS, timeout, retry,
  capacity and failure-mode design.
- **Required tests:** Network/connectivity spike, cold/warm startup and
  resource benchmarks, stream proxy test, cost estimate reviewed by operator.
- **Deployment implications:** Containers require Workers Paid; worker
  scheduling, regional placement and external service access must be proven.

## Phase 2 — Close product composition gaps

### 2.1 Mount an authorized research API and conversation workflow — `NOT_STARTED`

- **Task:** Implement and register typed conversation, research, streaming,
  persistence, interruption/resume, citation and report endpoints over the
  existing core services.
- **Relevant files:** `services/api/finrag_api/api/v1/chat.py`,
  `research.py`, `reports.py`, `main.py`, `core/dependencies.py`,
  `packages/finrag_core/src/finrag_core/agents/`,
  `retrieval/`, `evidence/`, `persistence/`.
- **Dependencies:** Phase 1 topology; session/conversation schemas; real
  retrieval and financial-observation loaders; provider policy.
- **Expected output:** Shared service composition used directly by the
  dashboard and through MCP, with no duplicate business logic.
- **Acceptance criteria:** Authenticated requests enforce workspace access at
  service/repository level; typed streaming completes/cancels safely; stored
  answers preserve evidence; insufficient evidence is explicit; usage and
  correlation are persisted.
- **Required tests:** API integration tests, multi-turn restoration,
  cross-workspace denial, stream disconnect/retry, provider errors/timeouts,
  citation checks and full document-to-answer workflow.
- **Deployment implications:** This is the core user-facing production path;
  without it FINRAG is not a financial research application.

### 2.2 Supply MCP with the shared production service registry — `BLOCKED`

- **Task:** Compose existing retrieval/financial/report/citation services into
  `MCPRuntime.tool_registry` and keep MCP as a thin adapter.
- **Relevant files:** `services/api/finrag_api/main.py`,
  `services/mcp/finrag_mcp/server.py`, core tool/authorization services.
- **Dependencies:** Phase 2.1 service composition and workspace-scoped
  observation repositories.
- **Expected output:** All seven MCP tools return real authorized outputs or
  explicit typed errors.
- **Acceptance criteria:** API dashboard calls core directly; MCP invokes the
  same service instances/contracts; output size and audit events are bounded.
- **Required tests:** Official SDK client against deployed preview, discovery,
  tool calls, user/workspace/document denial, failures, disconnects and
  repeated calls.
- **Deployment implications:** Streamable HTTP path, edge proxy, session
  affinity/state behavior, deadlines and OAuth decision must be validated.

### 2.3 Implement and validate external MCP authorization — `BLOCKED`

- **Task:** If third-party hosted clients are in scope, implement standards-
  compliant OAuth authorization/resource metadata, client onboarding/consent,
  short-lived scoped credentials, revocation and tool-specific authorization.
- **Relevant files:** `services/mcp/finrag_mcp/server.py`,
  `services/api/finrag_api/api/v1/auth.py`, auth schemas/services, new
  OAuth-specific modules and tests.
- **Dependencies:** Identity provider/client registration choice and
  authorization scope policy.
- **Expected output:** Documented, standards-aligned client onboarding and
  credential lifecycle.
- **Acceptance criteria:** No shared permanent tokens; revocation and workspace
  membership are checked on each call; bearer tokens and secrets never enter
  tool results or logs.
- **Required tests:** OAuth discovery/authorization/token/revocation and
  unauthorized-client tests with intended client(s).
- **Deployment implications:** Public MCP must remain disabled until auth and
  rate-limit policy pass staging tests. If external clients are out of scope,
  document that boundary instead.

## Phase 3 — Make data durable and tenancy-safe

### 3.1 Enforce PostgreSQL TLS and prove migration/tenant behavior — `BLOCKED`

- **Task:** Require certificate-verified TLS for remote database connections
  and define separate least-privilege roles and migration credentials.
- **Relevant files:** `services/api/finrag_api/core/config.py`,
  `packages/finrag_core/src/finrag_core/persistence/database.py`,
  `services/api/migrations/`, Docker/Cloudflare deployment config.
- **Dependencies:** Managed PostgreSQL choice, certificates, network model.
- **Expected output:** Explicit fail-closed TLS policy and tested connection
  profiles for API/worker/migration jobs.
- **Acceptance criteria:** Invalid/untrusted certificates fail; production
  cannot start with insecure remote DSN; migrations and app credentials are
  least-privilege; workspace boundary is tested on PostgreSQL.
- **Required tests:** Unit config validation, live staging TLS and migration
  suite, concurrent quota/job and cross-tenant integration tests, backup
  restore rehearsal.
- **Deployment implications:** A confirmed medium conditional security finding
  is open until validated.

### 3.2 Add private durable document storage — `BLOCKED`

- **Task:** Complete live validation and deployment wiring for the implemented
  Cloudflare R2 adapter behind the existing storage abstraction; retain private
  object access and transactional metadata/checksum semantics.
- **Relevant files:** `packages/finrag_core/src/finrag_core/documents/storage.py`,
  document service/repositories, API upload/download routes and new adapter.
- **Dependencies:** R2 bucket, credentials/binding, access and retention policy.
- **Expected output:** Adapter and local contract tests are implemented; live
  R2 configuration and deployment evidence remain blocked on provisioned
  bucket-scoped credentials and a staging topology.
- **Acceptance criteria:** No public bucket; authorized retrieval only;
  idempotent upload/checksum; staging cleanup; delete/retention removes object,
  vector, DB and backup data per policy.
- **Required tests:** Adapter contract, R2 integration, permission denial,
  multipart/retry/partial-write, checksum and purge tests.
- **Deployment implications:** Upload limit must be checked across browser,
  Worker, Container and R2 request paths; large files should use an explicitly
  authorized multipart/resumable flow where necessary.
- **Current implementation evidence:** `R2DocumentStorage` uses the S3 SDK,
  verifies uploaded object size and SHA-256 metadata, and streams downloads.
  New object keys include the workspace UUID; API downloads are authorized and
  proxy-streamed without presigned URLs. Mocked contract tests pass, but R2
  upload/download, permission denial, outage and retention tests against a
  real bucket have not run.

### 3.3 Choose Qdrant versus Vectorize and preserve BM25 — `NOT_STARTED`

- **Task:** Retain hosted Qdrant or implement a Vectorize adapter; compare
  filter, dimensions, deletion, consistency, tenancy and benchmark behavior.
- **Relevant files:** `packages/finrag_core/src/finrag_core/retrieval/vector_search.py`,
  embedding/index services, worker setup, indexing tests.
- **Dependencies:** Cloudflare service or Qdrant Cloud account, model choice,
  corpus scale and data-region requirements.
- **Expected output:** Supported vector adapter and rollback/reindex strategy;
  BM25 remains available and semantically equivalent.
- **Acceptance criteria:** No mixed embedding spaces; workspace/document/version
  filters are applied and canonically re-authorized; delete and retry are
  idempotent.
- **Required tests:** Live staging index/search/delete, cross-tenant tests,
  migration/reindex and retrieval benchmark against the same labels.
- **Deployment implications:** No assumption that Vectorize is a
  drop-in replacement for Qdrant or BM25.

### 3.4 Replace process-local abuse/queue coordination — `NOT_STARTED`

- **Task:** Define shared rate limiting and job dispatch/retry strategy using
  Cloudflare controls, Queues/Workflows, or an explicitly supported managed
  service. Do not retain local process memory as global state.
- **Relevant files:** `services/api/finrag_api/core/middleware.py`,
  `services/worker/finrag_worker/main.py`,
  `services/worker/finrag_worker/jobs/`, job persistence models.
- **Dependencies:** Cloudflare bindings/plan and job-duration distribution.
- **Expected output:** Distributed request protection and durable job lifecycle
  with poison-message/DLQ/operator recovery.
- **Acceptance criteria:** Rate enforcement holds across replicas; jobs are
  idempotent, observable, retry-bounded, lease/heartbeat-backed and reclaimable
  after crash; no duplicate READY transition or lost job.
- **Required tests:** Multi-instance abuse test, queue duplicate/retry/DLQ,
  worker crash/stale lease and long-task tests.
- **Deployment implications:** Cloudflare Queue message/CPU/wall-time limits
  must be matched to the actual processing design; heavy parsing can use
  Container compute.

## Phase 4 — Finish supported ingestion and research features

### 4.1 Verify complete document ingestion on licensed real reports — `BLOCKED`

- **Task:** Run the implemented PDF/OCR/table and CSV/XLSX/DOCX/text extraction
  adapters against representative, licensed real financial documents and close
  live service validation.
- **Relevant files:** `packages/finrag_core/src/finrag_core/ingestion/`,
  document schemas/services, worker job handlers, upload docs and tests.
- **Dependencies:** Format-specific parser policy and Cloudflare Container
  image/dependency choices.
- **Expected output:** Reproducible real-report ingestion evidence with
  provenance/quality warnings and a searchable index only after successful
  vector upserts.
- **Acceptance criteria:** A real annual report and representative scanned,
  table-heavy and tabular files reach READY or typed FAILED states, preserve
  source/version/page/table/unit/period provenance, pass tenant-isolation checks,
  and are searchable only after successful indexing. Cloud storage/database/
  vector outage and recovery behavior is recorded, not inferred from mocks.
- **Required tests:** Valid/invalid/oversize and adversarial files per type,
  table/header/unit expectations, parser timeout/resource tests and retry.
- **Deployment implications:** Budget Container CPU/RAM/temp disk, OCR binaries,
  archive expansion and upload body bounds.

### 4.2 Complete frontend integrations and automated E2E — `NOT_STARTED`

- **Task:** Connect chat, history, reports, source previews and settings to
  stable backend contracts; replace unavailable placeholders only when APIs
  exist.
- **Relevant files:** `apps/web/src/app/`, `apps/web/src/components/`,
  `apps/web/src/lib/api.ts`, API OpenAPI contracts.
- **Dependencies:** Phase 2.1 and OAuth/settings API decisions.
- **Expected output:** Real typed research experience with truthful loading,
  errors, cancellation, citations, accessible responsive interactions.
- **Acceptance criteria:** No production mock data; API error/permission/
  interruption paths are actionable; citations resolve to authorized
  document/version/page; no credentials appear in browser bundles.
- **Required tests:** Frontend unit/component and Playwright E2E against a
  real staging API, mobile/desktop overflow and keyboard tests.
- **Deployment implications:** Verify Worker streaming/caching and browser-to-
  API origin/cookie policy.

## Phase 5 — Security, observability and release controls

### 5.1 Close security and dependency gates — `BLOCKED`

- **Task:** Resolve or formally accept Pillow advisory, reassess archived
  `langchain-community`, reconcile provider secret configuration, and complete
  security settings for Cloudflare.
- **Relevant files:** `uv.lock`, `pyproject.toml`, `packages/*/pyproject.toml`,
  `.env.example`, worker/provider settings, Cloudflare secrets and networking.
- **Dependencies:** Upstream fix or dependency replacement; approved risk owner.
- **Expected output:** Passing Python audit or time-bounded documented
  exception, secret inventory and rotation procedure.
- **Acceptance criteria:** CI audit passes or a signed exception includes
  scope/mitigation/expiry; no local `.env` committed; production secrets use
  Cloudflare secret bindings; embedding secret names are consistent.
- **Required tests:** CI audit, secret scanning, dependency provenance,
  redaction, egress and deployment-secret tests.
- **Deployment implications:** Do not publish production traffic while the
  unaccepted advisory gate is failing.

### 5.2 Distributed telemetry and operations readiness — `NOT_STARTED`

- **Task:** Provision external OTLP and alerting, set retention, define SLOs,
  and exercise failure/recovery, shutdown, backup and rollback.
- **Relevant files:** `packages/finrag_core/src/finrag_core/observability/`,
  API/worker/MCP entrypoints, `docs/EVALUATION_OBSERVABILITY.md`,
  deployment configuration.
- **Dependencies:** Collector/vendor, data classification and operator SLOs.
- **Expected output:** Redacted traces/metrics/logs, runbooks and tested
  recovery evidence.
- **Acceptance criteria:** Correlation IDs persist across Worker/container/
  queue/provider calls; no source text or secret in telemetry; alerts cover
  failures/lag/quota; restore meets agreed RPO/RTO.
- **Required tests:** Collector integration, outage and redaction tests,
  shutdown/restart, backup restore, load and failover.
- **Deployment implications:** Define regional placement, telemetry egress,
  retention, costs and incident ownership.

## Phase 6 — Staging validation and controlled release

### 6.1 Validate Cloudflare staging end to end — `NOT_STARTED`

- **Task:** Deploy a non-production environment with representative services
  and execute the complete FINRAG workflow and release gates.
- **Relevant files:** all service adapters, deployment configs, CI, E2E and
  evaluation suites, audit/blocker docs.
- **Dependencies:** Phases 1–5, Cloudflare account, managed services, test
  corpus, synthetic/authorized documents and operator signoff.
- **Expected output:** Reproducible deployment, actual MCP client test,
  service-backed quality/performance report and rollback evidence.
- **Acceptance criteria:** Authenticated upload → supported extraction →
  indexing → authorized hybrid retrieval → deterministic calculation →
  verified cited answer/report, with workspace isolation and deletion tested;
  all release gates pass or are explicitly risk-accepted.
- **Required tests:** Database migration, R2, vector, queue, provider (including
  live Qwen normal and stream calls), MCP intended client, tenant isolation,
  frontend E2E, load/failure and security checks.
- **Deployment implications:** Production rollout remains blocked until
  reviewed evidence, ownership, budget, retention, support and rollback are
  approved.

## Status interpretation

The repository's historical Phases 1–15 remain as recorded in `checkpoints.md`.
This roadmap is a Cloudflare-targeted follow-on, not an assertion that prior
phase labels prove deployable product behavior. Detailed current blockers:
[`PRODUCTION_BLOCKERS.md`](./PRODUCTION_BLOCKERS.md).
