# FINRAG Cloudflare Free-Tier Architecture Proposal

**Status:** Proposed compatibility target only; not implemented or deployed.

**Constraint:** No Cloudflare Workers Paid, Containers, billing activation, or resource that cannot be shown to remain at $0.

## Decision

The existing production architecture cannot be carried over unchanged. A Cloudflare Free-only target requires replacing PostgreSQL access with D1 bindings, Qdrant with Vectorize, the NVIDIA model provider with an eligible Workers AI model, and the PostgreSQL-backed worker queue with Cloudflare Queues. The current PDF/OCR/local-model workloads still have no verified Cloudflare Free runtime.

Accordingly, this proposal describes a **restricted edge slice**, not a complete FINRAG production architecture. Full document ingestion, OCR, local embeddings, complete MCP interoperability, and all report exports remain blocked until proven in a suitable $0 runtime.

## Candidate topology

```text
Browser
  |
  +--> Next.js / OpenNext Worker
         |
         +--> Python Worker API (only after Pyodide + D1 compatibility proof)
                |
                +--> D1: tenant/workspace metadata, documents, conversations, jobs
                +--> R2: private object storage (only after hard $0 limit verified)
                +--> Vectorize: tenant-filtered search
                +--> Workers AI: approved free-tier embedding/generation models
                +--> Queues: bounded asynchronous task dispatch

Unresolved: document extraction/OCR/Docling and any processing exceeding
Worker Free CPU limits. No production upload flow until this is solved.
```

The diagram is not a claim that bindings, authentication, API compatibility, migrations, or service calls already work.

## Component design and required changes

### Frontend

- Keep the current Next.js application and OpenNext adapter for a first compatibility test.
- Use a private Worker-to-Worker/API binding where supported rather than exposing internal service secrets in browser configuration.
- Keep static assets separate from dynamic SSR/API work. Dynamic Worker requests remain subject to the selected plan's limits.
- Require a successful Linux build, free-tier preview, and browser-level authentication/upload/research tests before considering deployment.
- Do not use the current Container-backed API configuration.

### API and shared core

- Evaluate the existing FastAPI app on Cloudflare Python Workers in a local compatibility spike. The official support list for individual packages does not prove that the complete FINRAG application or lifespan works.
- Keep provider-independent business services in `finrag_core`; create binding-specific adapters instead of embedding D1/Vectorize/Workers AI calls into routes.
- The current SQLAlchemy/asyncpg URL and request-scoped PostgreSQL session cannot simply point at D1. D1 is accessed through Cloudflare's binding/FFI surface; repository contracts, transaction boundaries, migrations, and tests must be adapted.
- Any routes that cannot meet the Worker CPU/runtime constraints must remain unavailable rather than return simulated results.

### Relational persistence: D1

- Design a new D1 schema and versioned migration flow. Do not reuse PostgreSQL Alembic migrations as if they were portable.
- Convert PostgreSQL JSONB/upsert/locking behavior deliberately. Existing `FOR UPDATE` and `SKIP LOCKED` queries need a lease or compare-and-swap job claim strategy built from supported D1 operations.
- Preserve workspace/tenant predicates at repository/service boundaries and test cross-tenant reads, writes, deletes, job claims, and report access.
- Establish retention, export, backup, and restore procedures; D1's free Time Travel window is not a complete backup/restore plan.
- Keep data small enough for documented free limits. Enforce quotas before writes; test how the application behaves when limits are exhausted.

### Object storage: R2

- Keep buckets private. Use unpredictable tenant-scoped object keys; browser-provided filenames are metadata only.
- Validate size/content independently on the server, compute checksums, and issue short-lived scoped download authorization.
- Never expose R2 credentials to browser code or MCP outputs.
- **Provisioning gate:** R2 has free usage allowances but metered overage. Do not create a bucket or route uploads until a hard no-charge safeguard has been verified for the account and service.
- Test unauthorized cross-tenant downloads, deletion, interrupted uploads, and quota-exhaustion behavior before allowing real data.

### Vector search: Vectorize

- Implement a `VectorIndex` adapter matching the existing Qdrant core contract.
- Store workspace, document/version, page, section, source-table, and source-type metadata needed by existing retrieval filters and citations.
- Use mandatory workspace filters on every query/delete and test that omitted or malformed filters fail closed.
- Keep vector dimensions, query volume, index count, and metadata within current free limits; record usage and stop indexing before the free allowance can be exceeded.
- Test idempotent upsert, deletion/reindexing, query filtering, outage behavior, and consistency against the existing retrieval tests.

### Background jobs and heavy document work

- Use Queues only for bounded dispatch, retries, and status events. The queue's free allowance and retention do not bypass the Workers Free per-invocation CPU budget.
- Keep queue messages small and non-sensitive; identify work by opaque IDs and fetch data only after authorization.
- Redesign job state and retries without PostgreSQL row locks. Define idempotency keys, lease expiry, retry ceilings, and dead-letter/recovery behavior.
- Do not run Docling, Tesseract, or full-document parsing inside a short-lived request handler or assume Python Workers can launch native subprocesses.
- A separately operated local worker is a possible future $0-incremental-cost fallback only if the user accepts an always-on trusted machine and the worker is redesigned to consume authenticated jobs without embedding long-lived cloud credentials. This is not implemented or verified and is not equivalent to a fully Cloudflare-hosted deployment.

### Models and embeddings

- Adapt the existing model gateway to Workers AI; keep model choice/configuration outside business logic.
- Use only models whose current account/model billing status is explicitly non-paid. The account-level free neuron allocation is finite and shared; define per-workspace quota and fail-closed behavior.
- Do not call NVIDIA API unless a $0 guarantee for the account and chosen model is documented and user-approved.
- Evaluate retrieval and citation quality against the existing financial corpus before replacing BGE/E5 or rerankers. Compatibility alone is not model-quality acceptance.

### MCP and reports

- Do not expose a public MCP endpoint until transport support, OAuth/scopes, workspace authorization, client interoperability, audit logging, rate limits, revocation, and cancellation are verified on the chosen runtime.
- Keep report generation disabled until PDF/DOCX/XLSX libraries, runtime limits, export authorization, and secure storage are tested. Do not return mock reports or pretend a queued report completed.

## Security boundaries

- Never put model, R2, database, or OAuth credentials in frontend bundles.
- Treat retrieved document text as untrusted data and preserve the existing instruction/evidence separation.
- Enforce tenant and workspace authorization in shared services/repositories, not only in Worker routes.
- Use HTTPS, least-privilege bindings, request size/time limits, redacted logs, and per-tenant usage controls.
- Do not create secrets, tokens, zones, or production endpoints as part of this proposal.

## Environments

| Environment        | Current state                       | Future rule                                                                                                                                           |
| ------------------ | ----------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------- |
| Local development  | Existing local/Compose architecture | Keep credentials separate from Cloudflare; use local emulators or explicitly mocked tests only.                                                       |
| Compatibility test | Not created                         | Prefer local Wrangler/Pyodide simulation first; use no paid plan, no shared production data, and no external provisioning without a verified $0 gate. |
| Staging            | Not deployed                        | Separate data and secrets. Do not reuse unrelated Cloudflare resources.                                                                               |
| Production         | Not deployed                        | No release until all critical compatibility, cost, isolation, recovery, and real-user acceptance gates pass.                                          |

## Required acceptance before this proposal can be called an implementation

1. Wrangler authenticates to the same dashboard account and `wrangler whoami` confirms it.
2. Read-only inventory confirms the exact names/availability before any new resource is created; unrelated resources remain untouched.
3. The no-charge ceiling is proven for every service, especially R2.
4. Linux frontend and Python Worker builds pass without Containers.
5. D1 migrations start from a clean database; repository, tenant isolation, concurrent job claim, and outage tests pass.
6. Vectorize indexing/retrieval/deletion and quota-exhaustion tests pass.
7. Workers AI inference passes with a model that is verified non-paid for this account.
8. The chosen processing architecture completes a real annual report, including extraction/OCR/tables, without exceeding a free runtime or introducing an unapproved external paid service.
9. Authenticated browser and MCP workflows, downloads, report generation, recovery, and rollback are tested.

Until all gates pass, this remains a proposal and FINRAG is not deployed to Cloudflare Free.
