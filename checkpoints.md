# FINRAG Implementation Checkpoints

This file is the authoritative implementation progress record for FINRAG.

Status values: `NOT_STARTED`, `IN_PROGRESS`, `IMPLEMENTED`, `TESTED`, `BLOCKED`.

## Phase checklist

- [x] Phase 1 — Repository Audit and Engineering Foundation — TESTED
- [ ] Phase 2 — API and Model Gateway — NOT_STARTED
- [ ] Phase 3 — NVIDIA Model Provider and Provider Contracts — NOT_STARTED
- [ ] Phase 4 — PostgreSQL Persistence and Tenant Authorization — NOT_STARTED
- [ ] Phase 5 — Document Upload and Secure Storage — NOT_STARTED
- [ ] Phase 6 — PDF and Table Provenance Pipeline — NOT_STARTED
- [ ] Phase 7 — Embeddings and Qdrant Indexing — NOT_STARTED
- [ ] Phase 8 — BM25 Hybrid Retrieval and Reranking — NOT_STARTED
- [ ] Phase 9 — LangGraph Research Orchestration — NOT_STARTED
- [ ] Phase 10 — Evidence, Citations and Verification — NOT_STARTED
- [ ] Phase 11 — Streamable HTTP and STDIO MCP Server — NOT_STARTED
- [ ] Phase 12 — Authentication and Dashboard Workspace Shell — NOT_STARTED
- [ ] Phase 13 — Document and Research Dashboard — NOT_STARTED
- [ ] Phase 14 — Evaluation, Observability and Cost Tracking — NOT_STARTED
- [ ] Phase 15 — Hardening and Production Deployment — NOT_STARTED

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
  - `/ready` intentionally reports `not-configured`; API feature endpoints, MCP HTTP/auth/tools and worker queue remain unimplemented.
  - Existing Python files lacked final newlines; formatting normalized the source/docs as part of the requested engineering foundation.
- **Next phase and prerequisites:**
  - Phase 2 — API and Model Gateway.
  - Phase 1 repository, lock, runtime, CI and format foundations are in place; begin Phase 2 only when explicitly requested.

## Phase 2 of 15 - FastAPI Gateway and Configuration Foundation

- **Status:** NOT_STARTED
- **Prerequisites:** Phase 1 repository and engineering foundation.
- **Planned scope:** Validated settings, secret-safe logging, health/readiness contracts, typed API structure and provider-neutral gateway boundaries.

## Phase 3 of 15 - NVIDIA Model Provider and Provider Contracts

- **Status:** NOT_STARTED
- **Prerequisites:** Phase 2 configuration and provider interfaces.
- **Planned scope:** NVIDIA OpenAI-compatible adapter, bounded retries/timeouts/concurrency and mocked provider contract tests.

## Phase 4 of 15 - PostgreSQL Persistence and Tenant Authorization

- **Status:** NOT_STARTED
- **Prerequisites:** Phase 2 settings and database design.
- **Planned scope:** Alembic migrations, SQLAlchemy repositories, tenant/workspace isolation and conversation/session persistence.

## Phase 5 of 15 - Document Upload and Secure Storage

- **Status:** NOT_STARTED
- **Prerequisites:** Phase 4 tenant ownership and persistence.
- **Planned scope:** Upload validation, private storage, document/version records and untrusted-file handling.

## Phase 6 of 15 - PDF and Table Provenance Pipeline

- **Status:** NOT_STARTED
- **Prerequisites:** Phase 5 document records and private storage.
- **Planned scope:** PyMuPDF/Docling extraction, OCR fallback, page/table provenance and normalized chunks.

## Phase 7 of 15 - Embeddings and Qdrant Indexing

- **Status:** NOT_STARTED
- **Prerequisites:** Phase 6 chunk schemas and provenance.
- **Planned scope:** Embedding providers, stable chunk IDs, Qdrant indexing and workspace/document metadata filters.

## Phase 8 of 15 - BM25 Hybrid Retrieval and Reranking

- **Status:** NOT_STARTED
- **Prerequisites:** Phase 7 vector indexing.
- **Planned scope:** BM25, rank fusion, cross-encoder reranking and retrieval metrics.

## Phase 9 of 15 - LangGraph Research Orchestration

- **Status:** NOT_STARTED
- **Prerequisites:** Shared core services from Phases 6-8.
- **Planned scope:** Typed state, bounded workflows, strict tools and deterministic financial calculations.

## Phase 10 of 15 - Evidence, Citations and Verification

- **Status:** NOT_STARTED
- **Prerequisites:** Phase 9 orchestration and provenance pipeline.
- **Planned scope:** Citation correctness, evidence verification and source-grounded answer constraints.

## Phase 11 of 15 - Streamable HTTP and STDIO MCP Server

- **Status:** NOT_STARTED
- **Prerequisites:** Shared core service implementation and MCP 1.x compatibility.
- **Planned scope:** Authenticated remote HTTP transport, local STDIO testing and typed MCP tools.

## Phase 12 of 15 - Authentication and Dashboard Workspace Shell

- **Status:** NOT_STARTED
- **Prerequisites:** API authentication, tenant authorization and stable frontend contracts.
- **Planned scope:** Login/register flows, workspace shell and frontend session handling.

## Phase 13 of 15 - Document and Research Dashboard

- **Status:** NOT_STARTED
- **Prerequisites:** Phases 5-12.
- **Planned scope:** Upload/status UI, streaming research chat, source viewer, history and inline citations.

## Phase 14 of 15 - Evaluation, Observability and Cost Tracking

- **Status:** NOT_STARTED
- **Prerequisites:** Retrieval and research implementations.
- **Planned scope:** RAGAS, Recall@K/MRR/faithfulness/citation metrics, latency percentiles, usage and cost reporting.

## Phase 15 of 15 - Hardening and Production Deployment

- **Status:** NOT_STARTED
- **Prerequisites:** Phases 2-14.
- **Planned scope:** Guardrails, load/reliability tests, security review, deployment configuration and production readiness.
