# FINRAG Phase 10 Production Test Report

**Test date:** 2026-12-31

**Repository commit:** `78faa58` (`Prepare FINRAG Cloudflare deployment`)

**Release assessment:** **NOT READY**

## Executive result

The local Python unit and in-process test suite passes. Static checks and the
Node dependency audit pass. These results do not establish that FINRAG works
against production infrastructure.

The complete user journey was **not run**. At verification time, the API,
PostgreSQL, Qdrant, Redis, and frontend listener ports were unavailable; Docker
was not installed; no authorized staging deployment or real annual report was
available. The shared browser snapshot showed the sign-in page reporting that
the API could not be reached. The two opt-in live NVIDIA tests were skipped.
The Cloudflare build previously failed on this Windows host while creating
standalone-tracing symlinks. No Linux build or staging deployment succeeded.

No evidence supports a production-ready claim. See the [release checklist](./PRODUCTION_RELEASE_CHECKLIST.md)
and [deployment runbook](./DEPLOYMENT_RUNBOOK.md).

## Environment and observed availability

| Check                       | Result                                                                                                                                                                                         |
| --------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Python                      | Python 3.13.7                                                                                                                                                                                  |
| Browser                     | Shared login-page snapshot rendered the sign-in form and reported API unavailable; a recent console event showed connection refused. This was observation only, not an automated browser test. |
| `127.0.0.1:8000` API        | `/health` and `/ready` unavailable; TCP listener absent                                                                                                                                        |
| `127.0.0.1:5432` PostgreSQL | TCP listener absent                                                                                                                                                                            |
| `127.0.0.1:6333` Qdrant     | TCP listener absent                                                                                                                                                                            |
| `127.0.0.1:6379` Redis      | TCP listener absent                                                                                                                                                                            |
| `127.0.0.1:3001` frontend   | TCP listener absent at the final socket check                                                                                                                                                  |
| Docker                      | CLI unavailable                                                                                                                                                                                |
| Cloudflare staging          | No deployment or staging acceptance evidence                                                                                                                                                   |
| Python Playwright           | The required module was unavailable; the helper started and stopped the frontend, but the automated UI assertion did not execute                                                               |
| Real annual report          | Not supplied for this test                                                                                                                                                                     |

No environment secret values were read. No live model, database, storage, OAuth
issuer, or MCP client request was made in this phase.

## Commands executed and results

| Command/check                                                     | Result                                                                                                                         | Scope and limitation                                                                                                                                                                        |
| ----------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------ | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `uv run --all-packages pytest`                                    | **216 passed, 2 skipped, 4 warnings; 218 collected**                                                                           | Unit and in-process tests. Two skips are opt-in live NVIDIA tests. SQLite/Alembic expression-index reflection warnings remain.                                                              |
| `uv run --all-packages ruff check .`                              | Passed                                                                                                                         | Python lint                                                                                                                                                                                 |
| `uv run --all-packages ruff format --check services packages`     | Passed; 192 files formatted                                                                                                    | Python formatting                                                                                                                                                                           |
| `uv run --all-packages mypy services packages`                    | Passed; 187 source files                                                                                                       | Python typing                                                                                                                                                                               |
| `uv run --all-packages python -m compileall -q services packages` | Passed                                                                                                                         | Python compilation                                                                                                                                                                          |
| `uv lock --check`                                                 | Passed; 239 packages resolved                                                                                                  | Python lock consistency                                                                                                                                                                     |
| `uv audit --locked`                                               | **Failed**; one Pillow advisory and one archived-project status                                                                | Pillow 13.0.0 / GHSA-rr9w-vmjp-9cg9; no fix version listed. `langchain-community` is archived.                                                                                              |
| Frontend ESLint and TypeScript                                    | Passed                                                                                                                         | Static checks only                                                                                                                                                                          |
| `pnpm cloudflare:typecheck`                                       | Passed                                                                                                                         | Wrangler-generated API Worker types and API Worker TypeScript                                                                                                                               |
| `pnpm audit --audit-level low`                                    | Passed; no known Node vulnerabilities                                                                                          | Node dependency audit                                                                                                                                                                       |
| Node SBOM validation                                              | **675 components, 1,610 dependency edges, 0 unresolved references**                                                            | Lockfile-derived inventory; not an independent CycloneDX certification                                                                                                                      |
| Synthetic BM25 benchmark                                          | **3 queries, 4 cases; Recall@1 0.667, Recall@3/5/10 1.000, MRR 0.833, evidence-sufficiency 1.000; p50 0.073 ms, p95 0.202 ms** | Executed against the explicitly synthetic local dataset. Not production latency or representative retrieval-quality evidence. Answer-quality status: `not_run_no_generated_system_answers`. |
| Cloudflare OpenNext build                                         | **Failed previously on Windows** after Next.js compilation and 14 static pages; `EPERM` creating standalone output symlinks    | Linux/Workers build remains unverified.                                                                                                                                                     |
| Playwright UI automation attempt                                  | **Blocked** by missing Python `playwright` module                                                                              | No browser assertion was counted as passed.                                                                                                                                                 |

The existing unit tests exercise SQLite fixtures, mocked HTTP transports, and
synthetic documents. They are useful component evidence, not live integration
tests for PostgreSQL, Qdrant, R2, NVIDIA, or an external OAuth issuer.

## Requested 20-step journey

|   # | Journey step                                  | Status      | Evidence                                                                                       |
| --: | --------------------------------------------- | ----------- | ---------------------------------------------------------------------------------------------- |
|   1 | User registers                                | **BLOCKED** | API was unreachable; no registration request was completed.                                    |
|   2 | User signs in                                 | **BLOCKED** | API was unreachable; no authentication request was completed.                                  |
|   3 | Workspace is created                          | **BLOCKED** | No authenticated API or live database.                                                         |
|   4 | Annual report is uploaded                     | **BLOCKED** | No authenticated API and no real report supplied.                                              |
|   5 | File is stored securely                       | **NOT RUN** | Local/R2 storage unit tests are not a live authorized R2 round trip.                           |
|   6 | Background job processes it                   | **NOT RUN** | No worker connected to a live PostgreSQL job queue.                                            |
|   7 | PDF text and financial tables are extracted   | **NOT RUN** | Synthetic extraction tests do not establish extraction of a real annual report.                |
|   8 | Document is chunked and embedded              | **NOT RUN** | No live embedding-provider or real-document run.                                               |
|   9 | Vectors are indexed                           | **NOT RUN** | Qdrant adapter tests use mocked transport; no Qdrant service was reachable.                    |
|  10 | Document becomes searchable                   | **NOT RUN** | No real upload-to-indexing workflow.                                                           |
|  11 | User asks a financial research question       | **NOT RUN** | API unavailable; no authenticated research request.                                            |
|  12 | Relevant evidence is retrieved                | **NOT RUN** | Retrieval component tests pass, but no live indexed document/query.                            |
|  13 | NVIDIA generates an answer                    | **NOT RUN** | Two opt-in live provider tests were skipped; no live inference was attempted.                  |
|  14 | Evidence verification checks the answer       | **NOT RUN** | Unit tests cover verifier behavior, not a generated answer from this journey.                  |
|  15 | Citations are returned                        | **NOT RUN** | No live answer/evidence response to inspect.                                                   |
|  16 | Answer is saved in conversation history       | **NOT RUN** | No API/database conversation was created.                                                      |
|  17 | User generates a financial research report    | **NOT RUN** | No completed live conversation or report job.                                                  |
|  18 | Report is exported to PDF                     | **NOT RUN** | Export unit coverage does not establish a report from this real workflow.                      |
|  19 | User downloads the report                     | **NOT RUN** | No report object or authorized download was created.                                           |
|  20 | Authorized external MCP client accesses tools | **NOT RUN** | MCP tests use in-process clients and mocked OAuth; no external client or live issuer was used. |

## Test category assessment

| Category                                      | Result                                                                                                                                                                     |
| --------------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Unit/business logic                           | **PASS locally** for the 216 executed tests; see limitations above.                                                                                                        |
| PostgreSQL integration/migrations/concurrency | **NOT RUN** against PostgreSQL. SQLite migration/rollback tests are not PostgreSQL acceptance.                                                                             |
| Qdrant/R2/Queues integration                  | **NOT RUN** against live services. Qdrant/R2 tests use mocks. Queue integration is intentionally not implemented pending an outbox/acknowledgement protocol.               |
| NVIDIA inference                              | **NOT RUN**; live tests skipped. Earlier Phase 1 probes were inconsistent and do not satisfy this release gate.                                                            |
| Authentication and tenant isolation           | **PARTIAL** local unit coverage; no deployed cross-tenant test.                                                                                                            |
| Full end-to-end                               | **BLOCKED** at API availability; none of steps 1–20 completed end to end.                                                                                                  |
| AI answer evaluation                          | **NOT RUN** for generated answers. Synthetic retrieval metrics alone do not measure citation accuracy, hallucinations, long-document answering, or contradiction handling. |
| Performance/load                              | **NOT RUN**; no concurrent-user, upload, streaming, connection-pool, or queue-backlog test. Synthetic BM25 timing is not an SLO measurement.                               |
| Reliability/outage recovery                   | **PARTIAL** mocked/provider and worker lifecycle unit coverage; no service outage, real worker restart, interrupted upload, or duplicate delivery test.                    |
| Security                                      | **PARTIAL** unit and dependency checks; no penetration test, deployed SSRF/upload attack suite, secret-history scan, or production tenant-isolation test.                  |
| Linux build/deployment/rollback               | **NOT RUN / BLOCKED**; Docker unavailable, Windows symlink failure, and no Cloudflare staging deployment.                                                                  |
| Monitoring/backups                            | **NOT VERIFIED**; no staging telemetry, alert, backup, restore, or rollback drill.                                                                                         |

## Release decision

**NOT READY.** The passing local tests are not a substitute for the live
integration, security, model, Linux build, staging, backup, monitoring, and
rollback gates. Do not accept production financial documents or route
production users to this release.
