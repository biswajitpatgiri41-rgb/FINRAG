# Cloudflare Free-Tier Limits and Cost Gates for FINRAG

**Checked:** 2026-12-31 against the official Cloudflare documentation linked below. Recheck before provisioning; Cloudflare may change limits and pricing.

## Current account facts

- The currently open dashboard displays **Workers Free — $0**.
- The Containers page says enabling Containers requires Workers Paid. Do not enable or deploy a Container.
- `pnpm exec wrangler whoami` is authenticated and reports the active account.
- Read-only `wrangler d1 list`, `wrangler vectorize list`, and `wrangler queues list` found no databases, indexes, or queues.
- R2 was not queried or enabled; no Cloudflare resource was created or modified.
- A Free plan display is not proof that all metered products have a hard $0 ceiling. Billing settings and product-specific overage controls were not verified.

## Relevant free allowances

| Service    | Officially documented free allowance checked                                                                                      | FINRAG impact / gate                                                                                                                                    |
| ---------- | --------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Workers    | 100,000 requests/day; 10 ms CPU per invocation; 128 MB memory; 50 subrequests per invocation.                                     | Useful for lightweight routing/API work. Do not assume it can run full document parsing, OCR, embeddings, or reports.                                   |
| D1         | 5 million rows read/day; 100,000 rows written/day; 5 GB/account; 500 MB/database; free-plan query limits can fail when exhausted. | Requires a new D1 repository/migration implementation; does not accept the existing PostgreSQL asyncpg connection. Keep a quota margin and fail safely. |
| R2         | 10 GB-month storage; 1 million Class A operations/month; 10 million Class B operations/month; free egress.                        | Overage is metered. No hard no-charge stop verified. **Do not provision/use under strict $0 until this is resolved.**                                   |
| Vectorize  | 5 million stored vector dimensions; 30 million queried dimensions/month; up to 100 indexes.                                       | Potential replacement for Qdrant after adapter and tenant-filter tests. Must monitor and stop before quota overrun.                                     |
| Queues     | 10,000 operations/day; 24-hour free retention.                                                                                    | Suitable for bounded dispatch only. A queue does not bypass the Worker CPU budget; existing DB-locking worker must be redesigned.                       |
| Workers AI | 10,000 neurons/day free allocation. Some models require paid billing.                                                             | Verify model eligibility and account-level allowance immediately before use; model throughput/quality and quota exhaustion are untested.                |

These are account/service allowances, not a guarantee of application capacity or quality. Quotas may be shared across the account. Do not use estimated average usage as a safety control.

## FINRAG workloads that do not fit unchanged

### Heavy document processing

The current ingestion path delegates work to a long-running Python worker and includes PyMuPDF, optional Docling, Tesseract subprocess OCR, database job locks, local model inference, and `asyncio.to_thread` usage. A 10 ms CPU invocation is not a suitable runtime for this workflow. Python Workers run Pyodide in V8 isolates; listed package support for FastAPI/Pydantic/SQLAlchemy does not demonstrate support for the complete dependency graph or native subprocesses. Python threading/multiprocessing limitations also make existing thread-based paths unsafe to assume.

**Gate:** No production upload/indexing claims until a real annual report, including scanned-page OCR where applicable, completes within a verified $0 architecture.

### Relational database

FINRAG uses PostgreSQL/asyncpg, Alembic, PostgreSQL-oriented JSON/upsert behavior, and `SELECT ... FOR UPDATE` patterns including `SKIP LOCKED`. D1 uses a different Worker binding API and SQL/runtime model.

**Gate:** No D1 migration claim until fresh-schema migration, query behavior, concurrent job claims, tenant isolation, rollback, and outage tests pass.

### External integrations

No $0 guarantee was verified for NVIDIA inference, hosted PostgreSQL, hosted Qdrant, SMTP, external OAuth, monitoring, or backup providers. Do not enable any of them under the strict-$0 constraint without reviewing current provider terms and account limits.

## Cost-control rules

1. Never select Workers Paid, Containers, paid model variants, or billing activation.
2. Do not provision R2 until an account/service hard stop or equivalent enforceable zero-charge control is proven. A free allowance alone is not a hard cap.
3. Before any future resource creation, confirm the active account with `wrangler whoami` and inspect the target product inventory read-only.
4. Set application-level size, operation, daily-use, and per-tenant limits below provider free quotas; reserve headroom for retries and cleanup.
5. Log aggregate usage without secrets or document contents. Alert/disable the feature before the conservative application limit is reached.
6. Test quota exhaustion and billing-disabled behavior in an isolated environment before accepting user data.
7. Stop immediately if a deployment prompt requests an upgrade, payment method, paid plan, or charge-capable feature.

## Official references

- [Workers pricing and limits](https://developers.cloudflare.com/workers/platform/pricing/)
- [D1 pricing](https://developers.cloudflare.com/d1/platform/pricing/)
- [D1 limits](https://developers.cloudflare.com/d1/platform/limits/)
- [R2 pricing](https://developers.cloudflare.com/r2/pricing/)
- [Vectorize pricing](https://developers.cloudflare.com/vectorize/platform/pricing/)
- [Queues pricing and limits](https://developers.cloudflare.com/queues/platform/pricing/)
- [Workers AI pricing](https://developers.cloudflare.com/workers-ai/platform/pricing/)
- [Python Workers and Pyodide](https://developers.cloudflare.com/workers/languages/python/)
- [Python Workers package list](https://developers.cloudflare.com/workers/languages/python/packages/)
