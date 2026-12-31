# FINRAG Production Blockers

**As of:** 2026-12-31
**Release decision:** **BLOCKED — DO NOT DEPLOY AS A PRODUCTION FINANCIAL
RESEARCH PRODUCT**

| ID   | Priority | Status      | Blocker and evidence                                                                                                                                                                                                                                                                            | Exit condition                                                                                                                                                                                   |
| ---- | -------- | ----------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| B-01 | P0       | IN_PROGRESS | **Research API composition exists, but end-to-end research is not verified.** Authenticated research/chat, document-scoped research, conversation history, core orchestration, retrieval and evidence tools are mounted. Ingestion does not yet populate normalized financial observations, `/chat` is not HTTP-streaming, and no configured PostgreSQL/Qdrant/NVIDIA workflow has been exercised. | Persist provenance-bearing financial observations from ingested documents; add authenticated API integration coverage and verify upload-to-cited-answer, calculations, streaming and tenant isolation against configured services. |
| B-02 | P0       | BLOCKED     | **MCP research services are not composed.** API startup sets DB/auth/document services but not `MCPRuntime.tool_registry`; seven tools are discoverable, but research calls return an explicit service-unavailable error.                                                                       | Wire the same production core services used by the API and test the intended external client against staging.                                                                                    |
| B-03 | P0       | BLOCKED     | **Production document-ingestion acceptance remains unverified.** PDF, CSV, XLSX, DOCX, TXT and Markdown adapters are implemented; synthetic PDF/OCR/table tests and CSV/XLSX upload→extract→index→READY tests pass, but no real annual report or live PostgreSQL/R2/Qdrant workflow was tested. | Upload an authorized real annual report and verify checksum, extraction, page/table provenance, OCR where needed, indexing, tenant isolation and searchable READY status on staging.             |
| B-04 | P0       | NOT_STARTED | **No Cloudflare deployment configuration.** No Wrangler, OpenNext/vinext, R2/Queue/Hyperdrive binding or Cloudflare CI/deploy workflow exists. Local Compose is not a Cloudflare deployment.                                                                                                    | Approve a topology; configure and deploy Workers/Containers and required bindings to staging; pass preview and rollback gates.                                                                   |
| B-05 | P0       | BLOCKED     | **R2 adapter is implemented but not tested against a live bucket.** API and worker can share workspace-scoped R2 objects, and API downloads require workspace authorization; real credentials, permissions, retry behavior and deployment wiring remain unverified.                             | Provision a private R2 bucket/token and test upload, checksum, authorized download, cross-tenant denial, outage and retention purge in staging.                                                  |
| B-06 | P1       | BLOCKED     | **MCP OAuth/client onboarding absent.** Current Streamable HTTP authentication is FINRAG session bearer auth, not OAuth; no client registration, consent or tool-scoped OAuth credentials.                                                                                                      | Implement standards-compliant OAuth if third-party hosted clients are in scope, or explicitly restrict/document supported clients and deployment boundary.                                       |
| B-07 | P1       | BLOCKED     | **Worker crash recovery is incomplete.** Transient failures use bounded backoff and five-attempt dead-letter state, but DB-polled jobs can remain running after abrupt worker termination; automatic stale-job lease recovery is not implemented.                                               | Add leases/heartbeats/stale recovery and test crash/retry/DLQ. If adopting Cloudflare Queues, add an outbox/acknowledgement strategy and preserve long-running CPython processing in Containers. |
| B-08 | P1       | BLOCKED     | **Python dependency audit fails.** `uv audit --locked` reports Pillow 13.0.0 `GHSA-rr9w-vmjp-9cg9` / `CVE-2026-137940` with no fix and archived optional `langchain-community`. CI is fail-closed.                                                                                              | Upgrade/replace when possible or obtain explicit time-bounded risk acceptance; reassess archived dependency and achieve an approved CI gate.                                                     |
| B-09 | P1       | IMPLEMENTED | **Remote PostgreSQL TLS policy added.** Remote DSNs now use certificate/hostname-verified TLS; weaker modes and hostless DSNs are rejected. The actual production DSN and live staging handshake remain unverified.                                                                             | Run a staging PostgreSQL TLS handshake, confirm the expected CA/hostname, and verify an untrusted certificate is rejected.                                                                       |
| B-10 | P1       | BLOCKED     | **Distributed abuse controls absent.** API rate limiting is process-local, not a shared multi-replica policy.                                                                                                                                                                                   | Apply edge and application shared limits to auth, uploads, research and MCP; verify across replicas and proxy trust.                                                                             |
| B-11 | P1       | NOT_STARTED | **Cloudflare data/service fit is unproven.** No tested topology for PostgreSQL, Qdrant/Vectorize, R2, SMTP, telemetry, secrets or worker dispatch; Python Workers use Pyodide and ephemeral storage and are not assumed compatible with the full CPython stack.                                 | Prove paid Container/runtime/package compatibility, private connectivity, resource sizing, limits, lifecycle, cost and data residency.                                                           |
| B-12 | P1       | BLOCKED     | **Live Qwen inference is inconsistent.** One completion succeeded, a later completion timed out, and SSE probes timed out before headers with/without optional usage metadata. Tool-call behavior and API chat routing remain unverified.                                                       | Diagnose endpoint availability/streaming with NVIDIA, then repeat completion/SSE/tool/usage probes successfully against the configured model; retain a hard failure if unavailable.              |
| B-13 | P1       | BLOCKED     | **Chat and embedding secret names diverge.** Chat config now uses `NVIDIA_PRIMARY_API_KEY`; worker NVIDIA embeddings still require `NVIDIA_API_KEY`, absent from the changed `.env.example`.                                                                                                    | Reconcile names without accidentally reusing chat credentials; add typed startup validation and provider-specific tests/documentation.                                                           |
| B-14 | P1       | BLOCKED     | **Production quality evidence is inadequate.** Synthetic BM25 run has three labeled queries and three chunks; dense, hybrid, reranking, verification, agentic and answer-quality arms are not run.                                                                                              | Build representative licensed/authorized corpus, run all arms against live staging services, establish target thresholds and answer/citation evaluation.                                         |
| B-15 | P1       | BLOCKED     | **No live PostgreSQL, Qdrant, SMTP, OCR/Docling, OTLP, or deployment validation.** SQLite/mocks do not establish production driver, locking, provider, parser, telemetry or recovery behavior.                                                                                                  | Run integration and recovery suite in staging and record exact service versions/results.                                                                                                         |
| B-16 | P2       | BLOCKED     | **Frontend release gate is incomplete.** No frontend interaction/E2E suite; local Windows Next standalone tracing fails at symlink creation (`EPERM`).                                                                                                                                          | Add Playwright tests and verify production build/preview on Linux and the selected Workers adapter.                                                                                              |
| B-17 | P2       | IMPLEMENTED | **Python format check was failing in the modified API startup condition.** The relevant provider startup condition was formatted and the full repository check now passes.                                                                                                                      | Retain `ruff check .` and `ruff format --check services packages` as CI gates.                                                                                                                   |
| B-18 | P2       | BLOCKED     | **Operational recovery and deletion scope unverified.** The worker now runs the configured document-retention purge and queues vector cleanup, but no Cloudflare backup/restore, failover, retention propagation across originals/vectors/logs/backups, or rollback drill exists.               | Define and pass RPO/RTO, restore, purge, incident and rollback exercises.                                                                                                                        |

## Secret handling note

The ignored local `.env` is not tracked and contains a configured NVIDIA primary
credential. Its value was not opened, copied, logged, or included in the audit.
Cloudflare deployment must use Cloudflare secret bindings (or an approved
Secrets Store integration), not Git, Worker `vars`, frontend build arguments,
logs, traces, or MCP outputs. Rotate the key if it was exposed outside the
trusted local environment.

## Initial audit validation snapshot

- Python: **137 passed, 1 skipped, 4 warnings**; the live NVIDIA test was
  skipped.
- Python Ruff lint, mypy, and compileall: passed. Ruff formatting: failed for
  two uncommitted files.
- Frontend ESLint, TypeScript, and Prettier: passed.
- JavaScript audit and `uv lock --check`: passed.
- Python `uv audit --locked`: failed on the reported Pillow advisory and
  archived `langchain-community`.
- `pnpm build`: failed in Windows standalone tracing with `EPERM` symlink
  creation after compile/static generation.
- Docker, Cloudflare, PostgreSQL, Qdrant, SMTP, OCR, telemetry, live NVIDIA,
  deployed MCP, and end-to-end research workflow: not tested.

### TLS security follow-up

User-authorized fix applied to `packages/finrag_core/src/finrag_core/persistence/database.py`:
remote PostgreSQL uses asyncpg `verify-full`; explicit weaker modes and
hostless PostgreSQL URLs fail closed. Loopback local development and SQLite
remain supported. Unit tests cover URL classification and rejection behavior.
No live database certificate handshake was performed.

Post-fix local validation: `uv run pytest` — 147 passed, 1 skipped, 4 warnings;
Ruff lint, mypy, and compileall passed. Full Ruff formatting remains blocked
only by one pre-existing working-tree file (`services/api/finrag_api/main.py`);
targeted formatting for the
changed Python files passed. Live PostgreSQL TLS validation remains required.

### NVIDIA inference follow-up

Phase 1 local validation: `uv run pytest` — 163 passed, 2 skipped, 4 warnings
(165 collected); Ruff lint, full Ruff formatting, mypy and compileall passed.

The opt-in live Qwen run returned one successful normal completion, then hit a
stream read timeout; a later normal request also timed out before response
headers. Direct streaming probes with and without `stream_options.include_usage`
timed out before headers. Live inference is inconsistent, so B-12 remains
BLOCKED and the provider is not operational for release.

See [`PRODUCTION_READINESS_AUDIT.md`](./PRODUCTION_READINESS_AUDIT.md) for
evidence and [`PRODUCTION_IMPLEMENTATION_ROADMAP.md`](./PRODUCTION_IMPLEMENTATION_ROADMAP.md)
for sequenced acceptance gates.
