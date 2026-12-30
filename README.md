# FINRAG

FINRAG is a financial research intelligence platform. It combines document ingestion, hybrid retrieval, financial calculations, evidence verification, an NVIDIA-hosted reasoning model, and an MCP interface for external AI clients.

## Current status

The repository includes the persistence, authentication, and NVIDIA gateway
foundations plus authenticated document upload, private local storage, and
workspace-scoped document APIs. Document parsing/indexing workers, research
workflows, MCP tools, and the dashboard are not yet implemented or
production-ready.

## Repository layout

- `apps/web` — Next.js dashboard.
- `services/api` — FastAPI application and session/API layer.
- `services/mcp` — authenticated FINRAG MCP server.
- `services/worker` — asynchronous ingestion and indexing jobs.
- `packages/finrag_core` — reusable research, retrieval, financial and evidence services.
- `packages/contracts` — shared API and MCP contract documentation.
- `evals` — golden questions and evaluation results.
- `infra` — local infrastructure definitions.
- `docs` — architecture, security and implementation decisions.

## Prerequisites

- Python 3.13
- `uv`
- Node.js 24
- `pnpm`
- NVIDIA API key for hosted model inference

Docker is optional for the initial local development phase. Local PostgreSQL, Qdrant and Redis can be started separately or replaced with supported development alternatives while the foundations are being implemented.

## Initial setup

```powershell
Copy-Item .env.example .env
uv sync --all-packages
pnpm install --frozen-lockfile
```

Configure `NVIDIA_API_KEY` and `NVIDIA_MODEL` in `.env` before making live model calls. Never commit `.env` or expose the key in browser code.

## Development

```powershell
# Dashboard
pnpm dev

# API (separate terminal)
uv run --package finrag-api uvicorn finrag_api.main:app --reload --host 127.0.0.1 --port 8000

# MCP server (separate terminal; transport settings are configured in .env)
uv run --package finrag-mcp python -m finrag_mcp

# PDF ingestion worker (same DATABASE_URL and FINRAG_DATA_DIR as the API)
uv run --package finrag-worker finrag-worker
```

## Validation

```powershell
uv lock --check
uv run pytest
uv run ruff check .
python -m compileall -q services packages
pnpm lint
pnpm typecheck
pnpm build
pnpm format:check
```

See `ARCHITECTURE.md` and `docs/DEVELOPMENT_ROADMAP.md` before adding application features.
Document upload routes, limits, retention, and the current worker boundary are
described in `docs/DOCUMENT_UPLOAD.md`.
