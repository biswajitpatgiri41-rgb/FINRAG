# FINRAG

FINRAG is a financial research intelligence platform. It combines document ingestion, hybrid retrieval, financial calculations, evidence verification, an NVIDIA-hosted reasoning model, and an MCP interface for external AI clients.

## Current status

The repository includes the persistence, authentication, and NVIDIA gateway
foundations plus authenticated document upload, private local storage, and
workspace-scoped document APIs. PDF extraction, structure-aware chunking,
embedding adapters, Qdrant indexing, and BM25 chunk preparation are implemented
in the shared core and worker. Hybrid retrieval, research workflows, MCP tools,
workspace authorization, citations, insufficient-evidence handling, and
optional cross-encoder reranking are implemented in the shared core. Research
workflows, MCP tools, and the dashboard are not yet implemented or
production-ready. Live PostgreSQL, Qdrant, NVIDIA embeddings, and local model
execution still require deployment validation.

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

The API and worker require PostgreSQL for persistent jobs. The worker also
requires Qdrant and a configured local or NVIDIA embedding provider. These
services can be started separately or with the local infrastructure files.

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

# PDF extraction and indexing worker (install the optional local model extra)
uv sync --package finrag-worker --extra indexing
uv run --package finrag-worker --extra indexing finrag-worker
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
Embedding configuration, collection isolation, retries, and re-indexing are
described in `docs/INDEXING_PIPELINE.md`.
Retrieval filters, relevance thresholds, citations, diagnostics, and benchmark
usage are described in `docs/RETRIEVAL.md`.
