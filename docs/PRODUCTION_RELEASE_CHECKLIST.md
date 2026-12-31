# FINRAG Production Release Checklist — Phase 10

**As of:** 2026-12-31

**Candidate commit:** `78faa58`

**Final assessment:** **NOT READY**

This checklist is a fail-closed gate. `PASS` means evidence was actually
executed for the required environment. A mocked/local test is not a pass for
live infrastructure. Do not promote while any required item is `BLOCKED`,
`FAIL`, or `NOT RUN`.

## Evidence-backed local gates

| Gate                               | Status                                    | Evidence                                                                                                                       |
| ---------------------------------- | ----------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------ |
| Python unit/in-process suite       | **PASS — local only**                     | `uv run --all-packages pytest`: 216 passed, 2 skipped, 4 warnings; 218 collected.                                              |
| Ruff, format, mypy, compile        | **PASS — local only**                     | Ruff lint/format passed; mypy 187 files; compileall passed.                                                                    |
| Frontend ESLint/TypeScript         | **PASS — local only**                     | Both commands passed.                                                                                                          |
| Wrangler/API Worker typecheck      | **PASS — local only**                     | `pnpm cloudflare:typecheck` passed.                                                                                            |
| Node dependency audit              | **PASS — lockfile only**                  | `pnpm audit --audit-level low`: no known vulnerabilities.                                                                      |
| Python dependency audit            | **FAIL**                                  | `uv audit --locked` reports Pillow 13.0.0 GHSA-rr9w-vmjp-9cg9 with no fix version and archived optional `langchain-community`. |
| Synthetic retrieval benchmark      | **MEASURED — not a release-quality pass** | 3 synthetic queries/4 cases; Recall@1 0.667, Recall@10 1.000, MRR 0.833; generated-answer quality not run.                     |
| Local API/database/vector services | **BLOCKED**                               | API, PostgreSQL, Qdrant, Redis ports unavailable; Docker not installed.                                                        |
| Playwright E2E harness             | **BLOCKED**                               | Python Playwright module missing; no project E2E test ran.                                                                     |

## Mandatory production gates

| Required gate                                         | Status                              | Evidence required to close                                                                                                                                                  |
| ----------------------------------------------------- | ----------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Critical/high source and dependency vulnerabilities   | **NOT VERIFIED**                    | Complete release source/image security scans and triage. No exhaustive critical/high vulnerability scan was available for this release.                                     |
| All dependency advisories approved                    | **BLOCKED**                         | Resolve/approve Pillow advisory; repeat Python and Node scans on release locks and images.                                                                                  |
| Clean PostgreSQL migrations, concurrency, rollback    | **NOT RUN**                         | Staging PostgreSQL migration from clean state, upgrade/rollback safety, TLS verification, and concurrent-write tests.                                                       |
| R2 upload/download, authorization, deletion           | **NOT RUN**                         | Live private-bucket round trip, checksum, cross-tenant denial, retention, and outage tests.                                                                                 |
| Qdrant indexing, retrieval, isolation, outage         | **NOT RUN**                         | Live workspace-filtered indexing/search/deletion and recovery tests.                                                                                                        |
| Real annual-report processing                         | **NOT RUN**                         | Authorized report through upload, extraction/tables/OCR, provenance, embedding, indexing, readiness, and search.                                                            |
| Real NVIDIA completion and streaming                  | **NOT RUN**                         | Successful live inference using isolated staging credentials; verified model, stream completion, error handling, and usage.                                                 |
| Evidence-backed research and conversation persistence | **NOT RUN**                         | Real question, evidence verification, correct citations, saved history, and insufficient-evidence behavior.                                                                 |
| PDF research report/export/download                   | **NOT RUN**                         | Real generated report, source-checked figures/citations, authorized export/download, and tenant denial.                                                                     |
| External MCP authentication/tool use                  | **NOT RUN**                         | Live OAuth issuer and two independent MCP clients; discovery, scope, workspace authorization, expiry, revocation, and outage behavior.                                      |
| Security/tenant/upload/SSRF tests                     | **PARTIAL — local unit tests only** | Deployed two-tenant denial, hostile files, SSRF/egress policy, secret leak scan, and authenticated MCP authorization tests.                                                 |
| AI quality evaluation                                 | **NOT RUN**                         | Representative licensed corpus with retrieval precision/recall, citation/numerical accuracy, unsupported claims, hallucinations, long documents, and contradictory sources. |
| Performance and capacity                              | **NOT RUN**                         | Concurrent users/uploads, large PDFs, streaming latency, DB pool saturation, queue backlog, p50/p95/p99, and cost measurements.                                             |
| Reliability/outage recovery                           | **PARTIAL — mocks/unit only**       | Live dependency outages, worker crash/restart, interrupted upload, duplicate delivery, retry/DLQ, and stale-job recovery.                                                   |
| Linux production builds                               | **NOT RUN**                         | Reproducible Linux API Container and OpenNext build plus Worker runtime preview. Windows build previously failed with `EPERM` symlink creation.                             |
| Staging deployment and smoke                          | **NOT RUN**                         | Successful isolated staging deployment, health/readiness, auth, storage, queue/worker, research, report, and MCP checks.                                                    |
| Monitoring, alerting, backups, restore                | **NOT VERIFIED**                    | Production-like dashboards/alerts, encrypted backup, restore/RPO/RTO, retention and deletion test.                                                                          |
| Rollback drill                                        | **NOT RUN**                         | Staging rollback of frontend/API with schema and Container-image compatibility verified.                                                                                    |

## Go/no-go

**NO-GO — NOT READY.** The required end-to-end journey, live infrastructure
integrations, Linux builds, staging deployment, security acceptance, and
operational recovery are not verified. Do not route production traffic or
accept production financial documents.

## Release sign-off

| Role                | Name | Decision | Date |
| ------------------- | ---- | -------- | ---- |
| Engineering owner   | —    | Pending  | —    |
| Security owner      | —    | Pending  | —    |
| SRE/release owner   | —    | Pending  | —    |
| Business/data owner | —    | Pending  | —    |
