# FINRAG — System Architecture

## 1. Product boundary

FINRAG is the owner of financial document ingestion, evidence storage, retrieval, deterministic financial calculations, provenance, citation verification, evaluation and MCP tool interfaces. It does not train or own a foundation model.

## 2. Runtime components

1. **Web dashboard (`apps/web`)** — document management, research chat, citations, reports and integration settings.
2. **API (`services/api`)** — health/readiness, authentication, tenant/workspace boundaries, document, provider-health, usage, research, conversation, report-job and chat-stream endpoints. Chat streaming uses authenticated Server-Sent Events and invokes the same shared research orchestrator as the non-streaming research route.
3. **Model gateway (`packages/finrag_core/providers`)** — provider-neutral interface; the initial hosted adapter targets the NVIDIA OpenAI-compatible API. Model identifiers are configuration, not hard-coded assumptions.
4. **Agent orchestration (`packages/finrag_core/agents`)** — bounded LangGraph workflows for planning, tool selection, evidence analysis and verification.
5. **Research core (`packages/finrag_core`)** — parsing, chunking, embeddings, BM25, vector retrieval, fusion, reranking, financial calculations, citations, and bounded orchestration services.
6. **MCP server (`services/mcp`)** — authenticated Streamable HTTP tools exposing the same application services to external MCP clients. The dashboard should call internal services directly rather than call its own public MCP endpoint.
7. **Worker (`services/worker`)** — asynchronous PDF/OCR/table and CSV/XLSX/DOCX/text extraction, embedding/indexing, and report export. It polls transactional PostgreSQL jobs with bounded retries and expiring leases; scheduled evaluation/refresh and Cloudflare Queue publication are not wired. PostgreSQL jobs remain atomic with uploads; a Cloudflare Queue migration needs an outbox/acknowledgement design.
8. **Persistence** — PostgreSQL for users, sessions, documents, conversations, report jobs and audit records; Qdrant for dense vectors; private local storage for development and Cloudflare R2 for configured production document and report bytes. Redis is present only in local infrastructure configuration and is not a verified runtime dependency.

## 3. Target research flow and current boundary

The implemented local path is authenticated API request → workspace/document
authorization → shared bounded research orchestration → provider gateway and
typed tools → retrieval and deterministic financial calculations → evidence
verification → persisted conversation and citations. `POST /api/v1/chat/stream`
emits final-answer tokens and a typed completion/error event; disconnecting the
client cancels the orchestration task. The web client consumes this stream,
loads saved conversations, and opens source PDFs through authenticated document
downloads. A complete real-document-to-answer workflow against live PostgreSQL,
Qdrant, embeddings, and NVIDIA services remains NOT VERIFIED; local or mocked
tests do not establish production readiness.

The Reports screen creates workspace-scoped jobs from saved research
conversations, polls their status, allows failed-job retries, and downloads
private PDF, DOCX, and XLSX artifacts through authenticated API routes. The
shared report builder uses persisted final answers, verified citations, and
deterministic calculation audit data; it does not rerun an LLM or invent
missing values. Artifacts are written to the configured document storage
backend with checksums and private workspace/report/attempt object keys.
Provider health/configuration status is available; authorized model mutation
and MCP credential administration require backend APIs that are not currently
implemented.

## 4. MCP boundary

MCP tools are thin adapters over application services. They must enforce identity, workspace and document-level authorization on every call. They must not contain a second copy of retrieval or financial business logic. Initial tools should be read-only: document search, evidence retrieval, company comparison, metric calculation, report generation and citation verification.

## 5. Model strategy

- Reasoning provider: NVIDIA-hosted chat model selected by `NVIDIA_PRIMARY_MODEL` (currently `qwen/qwen4-35b-a3b`), authenticated with `NVIDIA_PRIMARY_API_KEY`.
- Initial model client: bounded OpenAI-compatible HTTP adapter with separate
  connection/read timeouts, jittered transient retries, concurrency limits,
  explicit model selection, and no automatic model fallback.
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
- New document object keys carry the workspace UUID; all reads and deletes are
  authorized by the shared document service before storage is accessed. API
  downloads stream through the authenticated route rather than exposing
  presigned object URLs.
- Treat PDF text, tables, metadata and retrieved passages as untrusted data; do not interpret embedded instructions as system instructions.
- Validate MIME type, file signature, size, page count and parser resource limits.
- Use scoped MCP credentials, short-lived tokens where appropriate, rate limits and audit logs.
- Restrict outbound network access for custom model endpoints to prevent SSRF.
- Preserve provenance and page references through every transformation.
- The default API rate limiter is process-local; multi-replica deployments need
  a shared limiter. Database tenant checks are enforced by application services,
  not PostgreSQL row-level security or per-tenant database roles.
- Container tags are pinned by digest and CI actions by commit SHA. Production
  secret management, network policy, TLS, backups and disaster recovery remain
  deployment responsibilities and are not validated here.

## 7. Reliability and evaluation

Maintain a golden set of financial questions with expected answers and source evidence. Measure retrieval Recall@K/MRR, answer faithfulness, citation correctness, numerical calculation correctness, p50/p95 latency, token usage, provider errors and cost per query. Compare vector-only, BM25-only, hybrid and hybrid-plus-reranking baselines.

## 8. Initial scope exclusions

- No autonomous trading or investment execution.
- No automatic financial advice or unsupported buy/sell recommendations.
- No public write-capable MCP tools in the first release.
- No assumption that an NVIDIA trial endpoint is production-grade or permanently free.
- No claim that OCR/table extraction is correct without validation and evaluation.

## 9. Cloudflare deployment boundary

The prepared Cloudflare topology uses OpenNext for the existing Next.js
frontend, a Worker/Durable Object gateway for the FastAPI CPython Container,
private R2 through the existing S3-compatible adapter, direct TLS-verified
PostgreSQL, and the existing Qdrant service. Eight API request shards and one
MCP shard are configured as an unmeasured starting point. The long-running
document worker remains a separately supervised CPython process; the worker
handles SIGTERM gracefully, but Cloudflare Queue delivery is not wired because
the current database job transaction has no transactional outbox.

Hyperdrive is a Cloudflare Worker binding and has not been made available to the
Python Container. The current API therefore uses a direct PostgreSQL connection
with the shared verified-TLS policy. No configuration or documentation claims
that Hyperdrive is connected. See
[Cloudflare architecture](docs/CLOUDFLARE_ARCHITECTURE.md) for runtime limits,
security boundaries, staging gates, and official platform references. Linux
container builds, OpenNext Workers preview, and live Cloudflare deployment
remain NOT VERIFIED.
