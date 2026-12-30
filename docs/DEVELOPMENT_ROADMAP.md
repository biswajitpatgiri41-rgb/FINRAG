# Development Roadmap

## Phase 0 — Repository foundation

- [x] Monorepo scaffold and package boundaries.
- [x] Root configuration examples and architecture notes.
- [ ] CI, linting and complete test gates.

## Phase 1 — API and model gateway

- [ ] FastAPI application, health and readiness endpoints.
- [ ] Configuration validation and secret-safe logging.
- [ ] NVIDIA model adapter with model ID configured from environment.
- [ ] Provider contract tests using mocked HTTP responses.
- [ ] PostgreSQL session and conversation persistence.

## Phase 2 — Document ingestion

- [ ] Upload validation and private file storage.
- [ ] PDF text extraction with page provenance.
- [ ] Table extraction and OCR fallback.
- [ ] Normalized document, page, table and chunk schemas.

## Phase 3 — Hybrid retrieval

- [ ] Local embedding baseline.
- [ ] Qdrant indexing and metadata filters.
- [ ] BM25 index and hybrid rank fusion.
- [ ] Cross-encoder reranking.
- [ ] Retrieval evaluation set and baseline report.

## Phase 4 — Research orchestration

- [ ] LangGraph state and bounded workflow.
- [ ] Strictly typed research tools.
- [ ] Deterministic financial calculations.
- [ ] Citation and evidence verification.

## Phase 5 — MCP server

- [ ] Streamable HTTP MCP server.
- [ ] Authentication and per-workspace authorization.
- [ ] Read-only document and research tools.
- [ ] MCP protocol and authorization tests.

## Phase 6 — Dashboard

- [ ] Authentication and workspace shell.
- [ ] Document upload and processing status.
- [ ] Streaming research chat and history.
- [ ] Inline citations and source viewer.
- [ ] Reports and evaluation dashboard.

## Phase 7 — Hardening and deployment

- [ ] Prompt-injection and PII guardrails.
- [ ] Observability and usage accounting.
- [ ] Load, reliability and regression tests.
- [ ] Production infrastructure and deployment review.
