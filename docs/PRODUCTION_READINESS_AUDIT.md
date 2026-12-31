# FINRAG Production Readiness Audit

**Audit date:** 2026-12-31

**Repository commit at audit start:** `bdf40eb1442954128b860f996724b6a892eb52ae`

**Target:** Cloudflare-hosted production deployment
**Decision:** **NOT PRODUCTION-READY**

> **Historical snapshot:** This audit was captured at commit
> `bdf40eb1442954128b860f996724b6a892eb52ae` and predates the subsequent phase
> implementations. Some capability descriptions below (including API routes,
> MCP composition, and Cloudflare setup) are historical and are not the current
> source-of-truth status. See [the Phase 10 production test report](./PRODUCTION_TEST_REPORT.md),
> [final security audit](./SECURITY_AUDIT_FINAL.md), and
> [release checklist](./PRODUCTION_RELEASE_CHECKLIST.md) for current evidence.

This is a repository and local-validation audit, not a penetration test or
deployment certification. Findings distinguish checked source behavior from
mocked tests, vendor-documented capability, and unverified live behavior.

## Executive assessment

FINRAG has useful, tested building blocks: cookie/session authentication,
workspace checks in application services, upload APIs, a PDF extraction and
indexing worker, a typed NVIDIA provider adapter, deterministic financial
functions, evidence checks, and MCP protocol adapters. These parts do not
currently compose into a deployable financial research product.

The central product path is incomplete: the API mounts auth, documents,
provider health, and usage routers, but not research, chat, or reports. Those
route modules are placeholders. The API's MCP runtime receives database,
authentication, and document services but no research tool registry, so
research MCP tools return service-unavailable errors. The worker claims PDFs;
other accepted file types can be uploaded but are not extracted. Local
filesystem storage is not a suitable cross-instance durable Cloudflare store.

There is no Cloudflare configuration, adapter, environment binding, or
deployment workflow. Existing Docker/Compose definitions are for local
infrastructure and conventional containers, not a Cloudflare deployment.

## Audit scope and working-tree condition

Reviewed repository documentation, Python and frontend manifests, service and
core entry points, API route registration, worker setup, MCP registration,
migrations, CI, Dockerfiles, Compose, model/provider code, available tests,
evaluation output, and Cloudflare/NVIDIA vendor documentation. `.env` values
were not opened or reproduced. The local `.env` is ignored by Git and has a
non-empty NVIDIA primary key configured; use Cloudflare Secrets for deployment
and never copy that value into source, logs, build output, or these reports.

At audit start, the working tree already contained uncommitted changes to
`.env.example`, `ARCHITECTURE.md`, `README.md`,
`docs/MODEL_PROVIDER_DESIGN.md`, the NVIDIA provider and its tests, API
settings/startup, and provider-health tests. They were treated as part of the
audited tree and were not edited by this audit. The provider rename is not
fully reconciled with the embedding worker; see the blocker list.

## Capability assessment

| Area                       | Repository evidence                                                                                                                      | Assessment                                                                                                                                                                                                                                               |
| -------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Authentication             | Argon2id, opaque session digests, refresh rotation, CSRF/origin checks, password reset and invitation services; SQLite/ASGI tests        | Implemented and locally tested. PostgreSQL concurrency, SMTP, proxy behavior, and production cookie configuration are not live-tested.                                                                                                                   |
| Workspace authorization    | Shared service/repository checks, role permissions, composite foreign keys, tenant-focused tests                                         | Application-layer foundation implemented. No PostgreSQL RLS or per-tenant DB identities; a full production tenant-isolation workflow has not been exercised.                                                                                             |
| Document upload            | Authenticated routes, validation, size/quota, checksum, idempotency, private local storage, version/status/delete/retry                  | API behavior is locally tested. Cloudflare R2 adapter, live PostgreSQL contention, malware scanning, and durable deployed storage are absent.                                                                                                            |
| Extraction                 | PyMuPDF page/table extraction, provenance, warnings, optional OCR/Docling adapters                                                       | PDF-only execution path. OCR and Docling are optional and were not run live. Accepted CSV/XLSX/DOCX/TXT/Markdown files do not yet have worker extraction adapters.                                                                                       |
| Indexing                   | Structure-aware chunks, BM25 metadata, embedding abstraction, Qdrant adapter, idempotent/version-scoped operations                       | Core and mocked/SQLite tests exist. No live Qdrant or embedding model run; worker recovery does not reclaim stale running jobs automatically.                                                                                                            |
| Retrieval                  | BM25, dense/hybrid, filters, RRF, optional reranker, evidence thresholds and citations in core                                           | Authenticated API research/chat routes now compose retrieval with the bounded orchestrator. Local component tests pass; no configured PostgreSQL/Qdrant/NVIDIA workflow or full API integration test was run. The offline benchmark exercises BM25 only. |
| Financial analysis         | Typed provenance-bearing observations, deterministic Decimal calculations and comparisons                                                | Core calculations and a workspace-scoped observation discovery tool are composed into research. Ingestion does not yet populate normalized financial observations, so report-to-ratio/comparison remains incomplete.                                     |
| Agent orchestration        | Typed bounded workflow and local tests                                                                                                   | Authenticated research/chat and per-document research routes now invoke the existing orchestrator and persist conversations. HTTP chat streaming, full API end-to-end testing, and live service behavior remain unverified.                              |
| Evidence/security controls | Citation validation, prompt-injection/PII heuristics, output guards and adversarial unit tests                                           | Useful defense-in-depth, not comprehensive detection or a penetration test. Live sources and full answer-generation flow are absent.                                                                                                                     |
| MCP                        | FastMCP, Streamable HTTP, STDIO, seven typed tools, session/workspace checks, in-process official SDK test                               | Protocol adapter exists. Research tool registry is not provided by API startup; OAuth/client consent and independently scoped third-party onboarding are absent.                                                                                         |
| Frontend                   | Next.js routes and typed API client for implemented auth/document/provider/usage/MCP health endpoints                                    | Static quality checks pass. Chat/history/report views explicitly show unavailable states. No frontend automated interaction/E2E test suite.                                                                                                              |
| Evaluation/telemetry       | Synthetic golden set, BM25 runner, cost/provenance model, OTel instrumentation                                                           | One tiny synthetic BM25 arm measured. No representative corpus, generated-answer quality run, live OTLP, or service-backed experiment.                                                                                                                   |
| Cloudflare                 | No `wrangler.*`, `cloudflare.config.ts`, `open-next.config.ts`, Cloudflare adapter, R2 binding, Queue consumer, or deploy workflow found | No Cloudflare deployment is prepared or tested.                                                                                                                                                                                                          |

### Public API and frontend integration

`services/api/finrag_api/main.py` registers auth, documents, providers, and
usage. `api/v1/chat.py`, `research.py`, and `reports.py` contain placeholder
module docstrings and are not mounted. The frontend correctly describes these
features as unavailable rather than fabricating a production flow.

The dashboard and document UI call existing API routes. Chat streaming,
conversation persistence/search, reports/export, citations opening a source
page, model configuration, and MCP credential administration lack complete
backend contracts and are not production features.

### MCP integration

The official Python SDK test covers in-process initialization, discovery,
selected calls, and denied workspace membership. It is not a deployed-client
test. API startup wires `database`, `authentication`, and `document_service`
into `MCPRuntime`, but does not set `tool_registry`; calls requiring research
services consequently fail explicitly. MCP uses a FINRAG session bearer token,
not OAuth. No claim of arbitrary-client compatibility is supported.

## NVIDIA Qwen provider assessment

The current working-tree configuration selects `qwen/qwen4-35b-a3b` at
`https://integrate.api.nvidia.com/v1`. The NVIDIA model page and endpoint
reference document `POST /v1/chat/completions`, streaming SSE ending in
`[DONE]`, tool definitions/calls, and structured response formats. This
establishes vendor-documented API support, not successful live FINRAG behavior.

| Capability                           | Code / vendor evidence                                                                                                                                                                                       | Audit result                                                                                                     |
| ------------------------------------ | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ | ---------------------------------------------------------------------------------------------------------------- |
| Normal chat completion               | Provider implements `complete()` and POSTs OpenAI-compatible chat-completions payloads. NVIDIA Qwen endpoint reference documents the endpoint and response schema.                                           | One live Qwen completion succeeded; a later request timed out before headers. Live availability is inconsistent. |
| Streaming                            | Provider sends `stream=true`, parses SSE data/error events, requires finish reason and `[DONE]`, and marks interrupted streams incomplete. NVIDIA Qwen reference documents `text/event-stream` and `[DONE]`. | Mock-tested. Live SSE probes timed out before headers with and without `stream_options.include_usage`.           |
| Tool calling / structured output     | Provider serializes typed tool definitions/calls and `response_format`; Qwen API reference exposes `tools`, `tool_choice`, `json_object`, and `json_schema`.                                                 | Adapter-supported; model-specific live behavior remains unverified.                                              |
| Errors and timeouts                  | Separate bounded connection/read timeouts, normalized response/network errors, no raw provider body in public normalized errors.                                                                             | Implemented and mock-tested; live endpoint timed out before response headers.                                    |
| Retries                              | Bounded jittered retry for transient network/timeouts and 408/429/5xx, respecting capped `Retry-After`; does not retry general client errors.                                                                | Implemented and mock-tested.                                                                                     |
| Model selection                      | Configured primary/optional secondary model selection with separate keys; secondary is selected explicitly and never used as automatic fallback.                                                             | Implemented; one live completion authenticated with the configured model. Availability remains inconsistent.     |
| Usage reporting                      | Parses provider `usage` on completion and streaming; requests `stream_options.include_usage`. The vendor response schema makes `usage` optional.                                                             | Supported when returned; token counts may be absent. Cost remains unknown without timestamped pricing.           |
| Production SLA, quotas, live latency | NVIDIA page describes a hosted endpoint, but this repository has no production entitlement or stable live test evidence.                                                                                     | Not verified. The model endpoint's hosted terms and quotas must be reviewed separately.                          |

The NVIDIA model card identifies the exact Qwen model as released in December
2026 and lists agent/tool-use as an intended use. The API schema is sufficient
to say that the endpoint documents chat, streaming, tools, and structured
responses. It is not sufficient to claim FINRAG's prompts, schema constraints,
tool-call quality, stream usage reporting, quotas, or reliability work
correctly against the live model. The Phase 1 opt-in checks observed one
successful completion, a later completion timeout, and SSE timeouts before
response headers. Stable live inference has not been established.

**Configuration mismatch:** the uncommitted chat-provider change renames the
chat secret to `NVIDIA_PRIMARY_API_KEY`, while the indexing worker still reads
`NVIDIA_API_KEY` for NVIDIA embeddings and `.env.example` no longer defines
that old variable. The embedding-provider setup is therefore not configured by
the current example. Keep chat and embedding credentials explicitly separate
or update the worker's typed configuration and documentation before enabling
hosted embeddings.

## Cloudflare deployment requirements

Cloudflare documentation currently recommends vinext for Next.js Workers, but
labels it beta and advises compatibility checks before production migration.
The documented OpenNext adapter supports App Router, SSR, route handlers, and
response streaming, while documenting a Node.js middleware limitation. The
existing app has neither adapter configured. Choose only after running the
compatibility check and production-preview tests; do not silently replace
Next.js behavior.

Cloudflare Python Workers run on Pyodide and support pure/PyEmscripten wheels;
their filesystem is ephemeral and threading/multiprocessing are unavailable.
That is not a safe assumption for this repository's CPython container,
PyMuPDF/Docling/Tesseract, SQLAlchemy/asyncpg, Qdrant, or SentenceTransformer
stack. Cloudflare Containers (Workers Paid) are the more direct candidate for
the existing API/MCP/worker images, but need Worker/Durable Object routing,
container lifecycle/readiness handling, sizing, cost and cold-start validation.
Current documented default instance limits are finite (up to 24 GiB memory,
8 vCPU, and 40 GB disk per instance under default account limits); local disk
must not be treated as durable document storage.

Expected platform decisions and requirements:

- **Web:** evaluate OpenNext against the current app and separately run the
  Cloudflare-recommended vinext compatibility check. Configure Worker bindings,
  assets, routes, environment-specific config, generated types, preview and
  deployment workflows. Verify auth cookie domain/Secure/SameSite, API origin,
  streaming, cache isolation, and no secret in `NEXT_PUBLIC_*`.
- **API and MCP:** run supported Python/Node workloads in Cloudflare Containers
  behind Workers or adopt an explicitly validated Python Worker compatibility
  path. A Worker binding is not automatically available inside a container;
  document an explicit API/DB/R2/Queue connectivity model. Preserve MCP
  Streamable HTTP sessions, backpressure, authentication and disconnect
  semantics at the edge proxy.
- **Database:** use a managed PostgreSQL deployment reachable with certificate-
  verified TLS. Hyperdrive supports existing Postgres from Workers; validate
  the chosen binding/connectivity approach with the current SQLAlchemy asyncpg
  app and migration process rather than assuming a Worker binding is available
  in the Python container. Use least-privilege roles, migration rehearsal,
  backup/restore and failover tests.
- **Original documents:** implement a private R2 object-storage adapter (R2
  provides S3-compatible APIs and presigned URL support) or a documented
  Worker-to-R2 path. Keep application authorization before object access and
  make downloads private; never publish an R2 public bucket for originals.
- **Vectors and search:** choose managed Qdrant reachable over TLS or implement
  and benchmark a separate Vectorize adapter. Vectorize is not a drop-in
  Qdrant/BM25 replacement; preserve embedding-space and tenant filters and
  retain BM25 semantics.
- **Background work:** replace assumptions of a continuously running
  database-polling process with a Cloudflare-supported job lifecycle. Queues
  offer retry/DLQ, but have documented message, consumer, CPU, and wall-time
  limits; long Docling/OCR/indexing work needs a tested Container/Workflow
  design, durable idempotency, heartbeats/leases and stale-job recovery.
- **Secrets and abuse controls:** store provider, database, SMTP, MCP, and
  storage credentials as Worker/Secrets Store secrets or container secrets;
  use environment-specific bindings. Add edge WAF/rate limits and a shared
  application limiter for multi-replica backend/API paths.
- **Observability and operations:** configure request/correlation propagation,
  OTLP export to a reachable collector, redaction, alerting, service health,
  rollbacks, retention/deletion across R2/DB/vector/log/backup stores, and
  tested recovery and SLOs.
- **Account/environment:** confirm Workers Paid plan for Containers, supported
  regions/placement, application size and disk, outbound-egress rules,
  upload limits, custom-domain maximum upload behavior, quotas, and actual
  Cloudflare costs. No account, domain, plan, or deployment credentials were
  available for this audit.

### Vendor references

- [Cloudflare Next.js guide](https://developers.cloudflare.com/workers/framework-guides/web-apps/nextjs/) — vinext recommendation and beta status.
- [Cloudflare OpenNext adapter](https://developers.cloudflare.com/workers/framework-guides/web-apps/opennext/) — supported features and configuration.
- [Cloudflare Python Workers](https://developers.cloudflare.com/workers/languages/python/) and [Python standard library](https://developers.cloudflare.com/workers/languages/python/stdlib/) — Pyodide model and runtime limitations.
- [Cloudflare Containers](https://developers.cloudflare.com/containers/) and [limits/instance types](https://developers.cloudflare.com/containers/platform/limits/) — paid plan, lifecycle and instance bounds.
- [Cloudflare Queues](https://developers.cloudflare.com/queues/) and [limits](https://developers.cloudflare.com/queues/platform/limits/) — delivery/retry and consumer bounds.
- [Cloudflare Hyperdrive](https://developers.cloudflare.com/hyperdrive/) — Postgres connectivity from Workers.
- [Cloudflare R2 S3 API](https://developers.cloudflare.com/r2/api/s3/) and [presigned URLs](https://developers.cloudflare.com/r2/api/s3/presigned-urls/).
- [Cloudflare Vectorize](https://developers.cloudflare.com/vectorize/).
- [Cloudflare Worker secrets](https://developers.cloudflare.com/workers/configuration/secrets/).
- [NVIDIA Qwen4-35B-A3B model card](https://build.nvidia.com/qwen/qwen4-35b-a3b) and [API reference](https://build.nvidia.com/qwen/qwen4-35b-a3b/apireference).

## Security findings

| #   | Severity                    | Evidence                                                       | Finding                                                                                                                                                                                                                                | Confidence |
| --- | --------------------------- | -------------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ---------- |
| 1   | MEDIUM (remediated in code) | `packages/finrag_core/src/finrag_core/persistence/database.py` | Remote PostgreSQL connections now require `sslmode=verify-full`; weaker modes and hostless DSNs are rejected. Loopback-only development remains allowed. The actual deployment DSN and a live certificate handshake remain unverified. | 8/10       |

The finding was conditional: no production DSN was inspected, so it was not
evidence that a production connection was actually unencrypted. The code fix
and configuration tests close the unsafe-DSN path; the staging certificate
handshake remains a release gate.

Other important controls and gaps: application-layer workspace authorization
exists, but database RLS is absent; the default rate limiter is process-local;
prompt-injection and PII controls are heuristic; parser isolation and
antivirus are not validated; OAuth scopes/client consent are absent. These are
release controls or unverified deployment properties, not additional confirmed
exploitable vulnerabilities from this review.

## Exact local validation

| Check                                              | Result on 2026-12-31                                                                                                                                                                                                                                                                                            |
| -------------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `uv run pytest`                                    | **137 passed, 1 skipped, 4 warnings** in 20.86s (138 collected). The opt-in live NVIDIA test was skipped. SQLite/Alembic expression-index reflection warnings remain.                                                                                                                                           |
| `uv run ruff check .`                              | Passed.                                                                                                                                                                                                                                                                                                         |
| `uv run ruff format --check services packages`     | **Failed**: two pre-existing uncommitted files need formatting: `packages/finrag_core/tests/test_providers.py:499` and `services/api/finrag_api/main.py:68`. No source was changed to conceal this result.                                                                                                      |
| `uv run mypy services packages`                    | Passed; no issues in 165 source files.                                                                                                                                                                                                                                                                          |
| `uv run python -m compileall -q services packages` | Passed (included in the successful type-check command sequence).                                                                                                                                                                                                                                                |
| Focused database TLS policy tests                  | Added after the initial audit; results are recorded in the follow-up validation below.                                                                                                                                                                                                                          |
| `pnpm lint`                                        | Passed.                                                                                                                                                                                                                                                                                                         |
| `pnpm typecheck`                                   | Passed.                                                                                                                                                                                                                                                                                                         |
| `pnpm exec prettier --check .`                     | Passed.                                                                                                                                                                                                                                                                                                         |
| `uv lock --check`                                  | Passed; 233 packages resolved.                                                                                                                                                                                                                                                                                  |
| `pnpm audit --audit-level moderate`                | Passed; no known vulnerabilities reported.                                                                                                                                                                                                                                                                      |
| `uv audit --locked`                                | **Failed**: Pillow 13.0.0 advisory `GHSA-rr9w-vmjp-9cg9` / `CVE-2026-137940`, with no fixed version available; `langchain-community` is archived. This is in the optional dependency graph.                                                                                                                     |
| `pnpm build`                                       | **Failed** during Next standalone tracing on Windows with `EPERM` creating symlinks. Compilation and all 14 static pages completed; standalone build did not. Linux/Cloudflare build is unverified.                                                                                                             |
| Alembic graph                                      | One head: `9a6d2c1f4b83`; five linear revisions. Migration execution was SQLite test coverage, not live PostgreSQL.                                                                                                                                                                                             |
| Synthetic BM25 runner                              | Measured: 3 labeled queries / 4 evaluated cases, 3 chunks; Recall@1 0.667, Recall@3/5/10 1.000, MRR 0.833, evidence-sufficiency accuracy 1.000. Local p50/p95/p99 ≈ 0.075/0.225/0.225 ms. Other experiment arms and answer quality were not run; these small synthetic timings are not production SLO evidence. |
| Docker / Cloudflare deployment                     | Not run. Docker CLI and Cloudflare deployment configuration/account were unavailable.                                                                                                                                                                                                                           |

`evaluation_reports/synthetic_golden_bm25.json` was refreshed by the benchmark
run; it remains a synthetic, local BM25 result. The earlier
`FINAL_IMPLEMENTATION_REPORT.md` records a 2026-12-30 test count; the current
audit's 2026-12-31 full-suite count is authoritative for this run.

### Security follow-up

After the user selected “Fix all issues,” `Database` now applies asyncpg
`ssl="verify-full"` to remote PostgreSQL URLs, accepts only the equivalent
explicit `sslmode=verify-full`, rejects weaker remote modes and hostless
PostgreSQL URLs, and preserves explicit loopback development connections.
Focused tests cover SQLite, hostname, IPv4/IPv6 loopback, remote DNS, explicit
verified mode, weaker TLS modes and missing host. No source was changed before
this separate follow-up authorization; the rest of the pre-existing working
tree remains untouched. Remote certificate/trust-store behavior still needs a
live staging connection.

### NVIDIA gateway follow-up

Phase 1 added separate connection/read timeout settings, bounded jittered
retries, SSE error/empty-event handling, explicit model/key pairing, concurrent
request limits, and provider-status telemetry. The full Python suite passes;
Ruff lint, full formatting, mypy, and compileall pass. The actual live Qwen
endpoint was inconsistent: one completion succeeded, later completion and SSE
requests timed out before response headers. FINRAG's NVIDIA provider must remain
blocked from an operational/production-ready claim until live inference is
repeatable.

Post-fix validation:

- `uv run pytest` — **147 passed, 1 skipped, 4 warnings** (148 collected).
- `uv run ruff check .` — passed.
- `uv run mypy services packages` — passed; no issues in 165 source files.
- `uv run python -m compileall -q services packages` — passed.
- The repository format check still fails only on the two pre-existing files
  listed above; both changed Python files pass targeted Ruff format checks.
- Prettier checks for the updated Markdown and `git diff --check` — passed.

## Remaining work estimate

This is not a near-release deployment task. At least one complete engineering
cycle remains for product-path composition, non-PDF processing, storage/queue
and Cloudflare adapters, security closure, service-backed tests, and deployment
operations. A credible production release also needs an accountable operator
to select the Cloudflare architecture/plan, provision managed services and
secrets, establish SLOs/data retention, run load and tenant-isolation tests,
and rehearse recovery. Calendar duration and cost are not estimable until those
choices and capacity targets are supplied.

The detailed phased tasks and acceptance gates are in
[`PRODUCTION_IMPLEMENTATION_ROADMAP.md`](./PRODUCTION_IMPLEMENTATION_ROADMAP.md);
release-blocking items are in [`PRODUCTION_BLOCKERS.md`](./PRODUCTION_BLOCKERS.md).

## Phase 2 infrastructure follow-up

The repository now has a shared local/R2 storage adapter, workspace-scoped
object keys for new uploads, an authenticated streaming download route, a
retention purge in the worker loop, configurable PostgreSQL pool bounds, and
bounded/retried Qdrant operations with a worker startup health check. These
changes have local tests and mocks only. No live PostgreSQL, R2, Hyperdrive, or
Qdrant service was available for acceptance testing, so the Cloudflare
infrastructure blocker remains open and FINRAG is still not production-ready.
