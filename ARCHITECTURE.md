# FINRAG — System Architecture

## 1. Product boundary

FINRAG is the owner of financial document ingestion, evidence storage, retrieval, deterministic financial calculations, provenance, citation verification, evaluation and MCP tool interfaces. It does not train or own a foundation model.

## 2. Runtime components

1. **Web dashboard (`apps/web`)** — document management, research chat, citations, reports and integration settings.
2. **API (`services/api`)** — authentication, tenant/workspace boundaries, sessions, chat orchestration endpoints and application APIs.
3. **Model gateway (`packages/finrag_core/providers`)** — provider-neutral interface; the initial hosted adapter targets the NVIDIA OpenAI-compatible API. Model identifiers are configuration, not hard-coded assumptions.
4. **Agent orchestration (`packages/finrag_core/agents`)** — bounded LangGraph workflows for planning, tool selection, evidence analysis and verification.
5. **Research core (`packages/finrag_core`)** — parsing, chunking, embeddings, BM25, vector retrieval, fusion, reranking, financial calculations and citations.
6. **MCP server (`services/mcp`)** — authenticated Streamable HTTP tools exposing the same application services to external MCP clients. The dashboard should call internal services directly rather than call its own public MCP endpoint.
7. **Worker (`services/worker`)** — asynchronous document parsing, embedding, indexing, evaluation and scheduled refresh jobs.
8. **Persistence** — PostgreSQL for users, sessions, document metadata, jobs and audit records; Qdrant for dense vectors; Redis for cache and queue coordination; private object/file storage for originals and derived artifacts.

## 3. Request flow

1. The authenticated dashboard sends a user message to the API.
2. The API loads the authorized session context and calls the model gateway.
3. The model may request an allow-listed research tool. The orchestration layer validates and executes that tool.
4. Retrieval combines BM25 and dense vector candidates, fuses rankings and optionally reranks them.
5. Financial calculations are performed by deterministic Python functions, not mental arithmetic by the LLM.
6. Evidence objects retain document ID, version, page, section, chunk ID and extraction provenance.
7. Verification checks citation references and evidence support before the response is returned.
8. Messages, tool calls, usage metadata and artifacts are persisted against the session.

## 4. MCP boundary

MCP tools are thin adapters over application services. They must enforce identity, workspace and document-level authorization on every call. They must not contain a second copy of retrieval or financial business logic. Initial tools should be read-only: document search, evidence retrieval, company comparison, metric calculation, report generation and citation verification.

## 5. Model strategy

- Initial reasoning provider: NVIDIA-hosted model selected by `NVIDIA_MODEL`.
- Initial model client: bounded OpenAI-compatible HTTP adapter.
- Embeddings: local BGE/E5 baseline first; evaluate NVIDIA Nemotron Embed separately.
- Reranking: local cross-encoder baseline first; evaluate hosted Nemotron Rerank separately.
- Parsing: PyMuPDF/Docling baseline; add OCR for scanned documents and evaluate advanced parsers on financial tables.
- Keep provider interfaces replaceable. NVIDIA trial/free endpoints are development dependencies, not production availability guarantees.

## 6. Security requirements

- Keep provider API keys server-side in environment secrets or a secret manager.
- Never return credentials in API responses, logs, traces or MCP tool outputs.
- Authentication uses Argon2id passwords, server-stored opaque session digests,
  rotated refresh tokens, HttpOnly cookies, CSRF/origin validation and a
  pepper-backed login throttle; see [authentication operations](docs/AUTHENTICATION.md).
- Enforce tenant isolation at repository/service boundaries, not only in the UI.
- Document originals remain private in a storage abstraction; API uploads are
  size/signature/MIME validated, workspace-quota checked, checksummed, and
  queued as durable processing jobs. See [document upload operations](docs/DOCUMENT_UPLOAD.md).
- Treat PDF text, tables, metadata and retrieved passages as untrusted data; do not interpret embedded instructions as system instructions.
- Validate MIME type, file signature, size, page count and parser resource limits.
- Use scoped MCP credentials, short-lived tokens where appropriate, rate limits and audit logs.
- Restrict outbound network access for custom model endpoints to prevent SSRF.
- Preserve provenance and page references through every transformation.

## 7. Reliability and evaluation

Maintain a golden set of financial questions with expected answers and source evidence. Measure retrieval Recall@K/MRR, answer faithfulness, citation correctness, numerical calculation correctness, p50/p95 latency, token usage, provider errors and cost per query. Compare vector-only, BM25-only, hybrid and hybrid-plus-reranking baselines.

## 8. Initial scope exclusions

- No autonomous trading or investment execution.
- No automatic financial advice or unsupported buy/sell recommendations.
- No public write-capable MCP tools in the first release.
- No assumption that an NVIDIA trial endpoint is production-grade or permanently free.
- No claim that OCR/table extraction is correct without validation and evaluation.
