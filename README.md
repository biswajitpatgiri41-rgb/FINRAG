# FINRAG

FINRAG is a financial research intelligence platform. It combines document ingestion, hybrid retrieval, financial calculations, evidence verification, an NVIDIA-hosted reasoning model, and an MCP interface for external AI clients.

## Release status: not production-ready

The repository contains locally tested authentication, workspace authorization,
document APIs and worker processing, shared-core retrieval and financial
services, evidence verification, a provider gateway, MCP adapters, and a
dashboard. These components do **not** yet form a complete production research
product:

See [FINAL_IMPLEMENTATION_REPORT.md](FINAL_IMPLEMENTATION_REPORT.md) for the
Phase 15 findings and exact validation results.

- Authenticated local research and report-job routes exist, but the complete
  document-to-answer-to-export workflow has not been verified against live
  PostgreSQL, Qdrant, NVIDIA, or R2 services. Reports are compiled from saved
  conversation evidence and deterministic calculation audits; they do not
  trigger a new model run. See [report generation](docs/REPORT_GENERATION.md).
- MCP transport and tool discovery were tested with the official Python SDK
  client, but OAuth client registration/consent and production research-service
  composition are not implemented.
- Automated tests use SQLite and mocks. PostgreSQL, Qdrant, Redis, NVIDIA,
  SMTP, OCR/Docling and OTLP integrations have not been verified live.
- The full Python dependency audit currently reports an unresolved Pillow
  advisory in optional document/evaluation dependencies; see
  [SECURITY.md](docs/SECURITY.md) and
  [FINAL_IMPLEMENTATION_REPORT.md](FINAL_IMPLEMENTATION_REPORT.md).

Do not treat a successful local test/build as a deployment or production
readiness claim.

## Repository layout

- `apps/web` — Next.js dashboard.
- `services/api` — FastAPI application and session/API layer.
- `services/mcp` — authenticated FINRAG MCP server.
- `services/worker` — asynchronous ingestion, indexing, and report-export jobs.
- `packages/finrag_core` — reusable research, retrieval, financial and evidence services.
- `packages/contracts` — shared API and MCP contract documentation.
- `evals` — golden questions and evaluation results.
- `infra` — local infrastructure definitions.
- `docs` — architecture, security and implementation decisions.
- `evaluation_reports` — measured synthetic-only evaluation output.

## Prerequisites

- Python 3.13
- `uv`
- Node.js 24
- `pnpm`
- NVIDIA API key for hosted model inference

The API and worker require PostgreSQL for persistent jobs. The worker also
requires Qdrant and a configured local or NVIDIA embedding provider. These
services can be started separately or with the local-only Compose file.

## Initial setup

```powershell
Copy-Item .env.example .env
uv sync --all-packages
pnpm install --frozen-lockfile
```

Configure `NVIDIA_PRIMARY_API_KEY` and `NVIDIA_PRIMARY_MODEL` in `.env` before making live chat-model calls. The current default model is `qwen/qwen4-35b-a3b`; the NVIDIA endpoint is `https://integrate.api.nvidia.com/v1`. Never commit `.env` or expose API keys in browser code.

## Local infrastructure and container images

The Compose file starts **only local infrastructure**; it is not a complete
application deployment. Image references are versioned and digest-pinned, and
published ports bind to loopback. The fallback PostgreSQL password is for local
development only.

```powershell
docker compose up -d
docker compose ps
uv run --package finrag-api alembic -c services/api/alembic.ini upgrade head
```

Build service images from the repository root:

```powershell
docker build -f infra/docker/python.Dockerfile --target api -t finrag-api:local .
docker build -f infra/docker/python.Dockerfile --target worker --build-arg FINRAG_PACKAGE=finrag-worker --build-arg FINRAG_EXTRA=indexing -t finrag-worker:local .
docker build -f infra/docker/python.Dockerfile --target mcp --build-arg FINRAG_PACKAGE=finrag-mcp -t finrag-mcp:local .
docker build -f apps/web/Dockerfile --build-arg NEXT_PUBLIC_FINRAG_API_URL=http://localhost:8000 -t finrag-web:local .
```

These Docker builds and the Compose file have not been executed in this
environment because Docker is unavailable. Separate operators must supply
production secrets, private networking, persistent storage, TLS termination,
backup/restore, monitoring, database least-privilege roles and real service
configuration before deployment.

## Development

```powershell
# Dashboard
pnpm dev

# API (separate terminal)
uv run --package finrag-api uvicorn finrag_api.main:app --reload --host 127.0.0.1 --port 8000

# MCP server (separate terminal; transport settings are configured in .env)
uv run --package finrag-mcp python -m finrag_mcp

# PDF extraction and indexing worker (install the optional local model extra)
uv sync --package finrag-worker --extra indexing
uv run --package finrag-worker --extra indexing finrag-worker
```

## Validation

```powershell
uv lock --check
uv run pytest
uv run ruff check .
uv run python -m compileall -q services packages
uv run mypy services packages
pnpm lint
pnpm typecheck
pnpm build
pnpm audit --audit-level moderate
uv audit --locked
```

`uv audit` currently exits nonzero for the unpatched Pillow advisory described
in [SECURITY.md](docs/SECURITY.md); this is a release gate, not a passing
security result. On the Windows validation host, `pnpm build` compiled and
generated routes but failed during Next.js standalone output tracing because
the host denied symlink creation (`EPERM`). A successful Linux container build
has not yet been verified. The API's current migrations and verified test boundaries are
recorded in [checkpoints.md](checkpoints.md). See
[ARCHITECTURE.md](ARCHITECTURE.md) and
[DEVELOPMENT_ROADMAP.md](docs/DEVELOPMENT_ROADMAP.md) before adding features.
Cloudflare deployment status, environment separation, deployment steps, and
rollback procedures are documented in
[Cloudflare architecture](docs/CLOUDFLARE_ARCHITECTURE.md),
[environment configuration](docs/CLOUDFLARE_ENVIRONMENTS.md),
[staging deployment](docs/CLOUDFLARE_DEPLOYMENT.md), and
[rollback guide](docs/CLOUDFLARE_ROLLBACK.md). No Cloudflare staging deployment
is currently verified.
Document upload routes, limits, retention, and the current worker boundary are
described in `docs/DOCUMENT_UPLOAD.md`.
Embedding configuration, collection isolation, retries, and re-indexing are
described in `docs/INDEXING_PIPELINE.md`.
Retrieval filters, relevance thresholds, citations, diagnostics, and benchmark
usage are described in `docs/RETRIEVAL.md`.
