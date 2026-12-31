# FINRAG Phase 15 — Final Implementation Report

**Review date:** 2026-12-30  
**Overall release status:** **BLOCKED — NOT PRODUCTION-READY**

This report distinguishes code present in the repository from checks actually
executed. Local tests do not establish live-service behavior, deployment
success, or production readiness.

## Status summary

| Category                     | Status  | Evidence                                                                                                                                                                                         |
| ---------------------------- | ------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| Implemented                  | Partial | Immutable CI/container references, local container definitions, security/deployment documentation, and release-gate reporting were added. Existing phase work is summarized in `checkpoints.md`. |
| Tested locally               | Partial | Python suite, static checks, format, frontend lint/typecheck, frozen install, and JavaScript dependency audit passed.                                                                            |
| Tested against live services | No      | No production PostgreSQL, Qdrant, Redis, NVIDIA, SMTP, OCR/Docling, OTLP, or deployed MCP service was available.                                                                                 |
| Not tested                   | Yes     | Docker/Compose, PostgreSQL migration execution, external MCP client/OAuth, production research workflow, production recovery/load, and end-to-end UI flows.                                      |
| Blocked                      | Yes     | `uv audit --locked` reports a Pillow advisory with no fix version; Windows standalone build failed during symlink creation; required live/deployment integrations are absent.                    |
| Production-ready             | **No**  | The release gates and end-to-end production workflow are not verified.                                                                                                                           |
| Not production-ready         | **Yes** | Do not deploy or announce production readiness based on this repository state.                                                                                                                   |

## Implemented in Phase 15

- Pinned GitHub Actions to verified full commit SHAs and restricted workflow
  permissions to `contents: read`.
- Replaced mutable PostgreSQL, Qdrant, and Redis Compose tags with versioned
  OCI digests. Added local health checks, restart policies, loopback-only
  published ports, and `no-new-privileges`.
- Added non-root Python API/worker/MCP and Next.js standalone Docker build
  definitions, plus a `.dockerignore`.
- Upgraded Next.js and `eslint-config-next` to 15.5.29, pnpm to 12.10.0, and
  pinned PostCSS 8.5.35 and sharp 0.35.6 through workspace overrides.
- Reconciled README, architecture, database, MCP, provider, security, roadmap,
  infrastructure, and checkpoint documentation with verified behavior and
  unresolved limitations.
- Added CI dependency audit steps. The Python dependency audit currently
  fails closed on the unresolved advisory described below.

The Compose file starts local infrastructure only; it is not a complete
application deployment.

## Exact validation results

| Command/check                                      | Result                                                                                                                                                             |
| -------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| `uv run pytest`                                    | **136 passed, 1 skipped, 4 warnings in 26.72s**                                                                                                                    |
| `uv lock --check`                                  | Passed; 233 packages resolved                                                                                                                                      |
| `uv run ruff check .`                              | Passed                                                                                                                                                             |
| `uv run python -m compileall -q services packages` | Passed                                                                                                                                                             |
| `uv run mypy services packages`                    | Passed; no issues in 165 source files                                                                                                                              |
| `pnpm install --frozen-lockfile`                   | Passed with pnpm 12.10.0                                                                                                                                           |
| `pnpm format:check`                                | Passed; Prettier and Ruff formatting checks passed                                                                                                                 |
| `pnpm lint`                                        | Passed                                                                                                                                                             |
| `pnpm typecheck`                                   | Passed                                                                                                                                                             |
| `pnpm audit --audit-level moderate`                | Passed; no known vulnerabilities found                                                                                                                             |
| `uv audit --locked`                                | **Failed**; Pillow advisory has no fix version; archived `langchain-community` also flagged                                                                        |
| `pnpm build`                                       | **Failed on Windows** during Next.js standalone tracing: symlink creation returned `EPERM`; route generation completed, but standalone output finalization did not |
| Migration head                                     | `9a6d2c1f4b83`                                                                                                                                                     |
| `git diff --check`                                 | Passed                                                                                                                                                             |
| Docker/Compose validation                          | Not run; Docker CLI unavailable                                                                                                                                    |

The pytest skip is the opt-in live-provider test. The four warnings are
SQLite/Alembic expression-index reflection warnings. The Python tests include
the MCP test using the official Python SDK client in-process; they do not
validate an external deployment or OAuth.

## Security review and dependency findings

| #   | Severity  | Finding                                                | Status                                     |
| --- | --------- | ------------------------------------------------------ | ------------------------------------------ |
| 1   | 🟡 MEDIUM | PostgreSQL, Qdrant, and Redis used mutable image tags. | Remediated with verified OCI digests.      |
| 2   | 🟡 MEDIUM | GitHub Actions used mutable major-version tags.        | Remediated with verified full commit SHAs. |

The JavaScript audit is clean after dependency remediation. The Python audit
still identifies `Pillow 13.0.0`, advisory `GHSA-rr9w-vmjp-9cg9` /
`CVE-2026-137940`, for an `ImageMath` integer division/modulo hardware
exception. At audit time, no fixed version was available. The dependency is
present in the locked optional document/evaluation dependency graph; do not
silently ignore or claim this audit passed. The audit also identifies archived
`langchain-community` in the optional RAGAS evaluation graph; reassess that
dependency before enabling the evaluator in production.

The credential scan matched only synthetic strings in the log-redaction test.
No `.env` file was present. A `NotImplementedError` match is a deliberate test
stub, not an unfinished production implementation.

## Live-service and product limitations

- Authenticated research/chat and per-document research API routes now compose
  the existing core orchestrator, retrieval, evidence checks, financial tools,
  and conversation persistence. Local unit and route-registration tests pass;
  no full authenticated, service-backed upload-to-cited-answer workflow has
  been run. Ingestion does not yet populate normalized financial observations,
  `/chat` does not expose HTTP streaming, and production MCP research tools are
  still not composed.
- MCP is authenticated with FINRAG user-session credentials, not OAuth.
  External client registration, consent, and scoped OAuth credentials are not
  implemented.
- No live PostgreSQL, Qdrant, Redis, NVIDIA, SMTP, OCR/Docling, or OTLP
  integration was tested. PostgreSQL RLS/per-tenant database roles and
  production backups/restore were not validated.
- Dockerfiles and Compose were not built or run because Docker is unavailable.
  The Next.js standalone build could not finish on this Windows host because
  symlink creation was denied. Linux CI/container build remains unverified.
- There is no frontend interaction/E2E test suite. Live authenticated browser
  flows, production streaming interruption, service recovery, and load
  behavior remain unverified.
- API rate limiting is process-local; distributed multi-replica enforcement
  remains a deployment prerequisite.

## Phase status

The authoritative per-phase status and evidence are in `checkpoints.md`.
Phase 12 is **BLOCKED**; Phase 13 is **IMPLEMENTED** with its local standalone
build blocked on this Windows host; Phase 15 is **BLOCKED**. Earlier phase
statuses remain as recorded there. No phase status implies production
readiness or live-service validation unless explicitly stated.

## Required before release

1. Resolve or formally risk-accept the Pillow advisory with evidence, reassess
   the archived RAGAS dependency, and obtain a passing Python dependency audit.
2. Verify the Next standalone build on Linux and build/run every Docker target
   and Compose service.
3. Persist financial observations from ingested documents; add authenticated
   API integration tests and complete a real upload-to-cited-answer workflow,
   including deterministic calculations, streaming and tenant-isolation
   checks against configured services.
4. Implement and validate external MCP OAuth/client consent if external
   clients are in scope.
5. Validate live databases, vector store, providers, OCR, SMTP, telemetry,
   production rate limiting, backups/restoration, graceful shutdown, and
   recovery behavior.
6. Add and run frontend interaction/E2E tests, service-backed evaluation,
   and representative performance/load tests.

No deployment was performed. No live-service or production readiness claim is
made.
