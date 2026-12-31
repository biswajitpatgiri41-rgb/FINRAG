# FINRAG Cloudflare Free-Tier Compatibility Audit

**Audit date:** 2026-12-31

**Scope:** Repository/runtime compatibility and eligibility of the currently open Cloudflare account for a strictly $0 deployment.

**Result:** **BLOCKED — a complete FINRAG deployment is not currently proven feasible at $0.**

## Executive summary

The Cloudflare dashboard shows the currently open account on the **Workers Free plan at $0**. The Containers page states that Containers require Workers Paid. Wrangler authentication has now succeeded, and `wrangler whoami` reports the same account ID shown in the dashboard URL. Its OAuth token has broad write scopes, including billing and Containers; the token was not used to create, enable, or modify any Cloudflare resources.

The current application is not a drop-in fit for Workers Free. Its deployment configuration uses a Cloudflare Container for the FastAPI service, while its long-running Python worker relies on PostgreSQL job locking, PDF/OCR parsers, local embedding models, and subprocess/thread behavior. Workers Free has a 10 ms CPU budget per invocation. Moving those workloads unchanged to a Worker is not a viable compatibility assumption.

D1, Vectorize, Queues, Workers AI, and R2 have free allowances, but replacing the existing PostgreSQL/Qdrant/provider design requires code and migration work. R2 usage above its free allowance is metered; a verified hard no-charge ceiling has not been established. Consequently, R2 must not be provisioned for this strict-$0 task yet.

This is a repository and account-eligibility audit, not a deployment. Read-only checks now confirm no D1 databases, no Vectorize indexes, and no Queues. R2 was not queried or enabled. Workers AI catalogue data was retrieved, but catalogue visibility is not live-inference proof. Do not reuse or alter any unrelated resource.

## Scope and evidence

Reviewed the existing FINRAG documentation, worker and ingestion paths, SQLAlchemy persistence, Alembic migrations, Qdrant adapter, dependency manifests, Wrangler configurations, and the prior production test report/checkpoint. The dashboard was inspected without reading mailbox content, credentials, cookies, or local `.env` files.

| Evidence                           | Observed result                                                                                                                                                                                                                                                                                              |
| ---------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| Cloudflare Workers Plans dashboard | Current plan is **Free, $0**. This verifies the displayed plan, not billing settings, hard spend controls, or the CLI account association.                                                                                                                                                                   |
| Cloudflare Containers dashboard    | UI states that enabling Containers requires **Workers Paid**. Do not enable it.                                                                                                                                                                                                                              |
| Wrangler CLI                       | After user-approved official OAuth login, Wrangler 4.177.0 `whoami` succeeded and reported the active account. The token includes broad write scopes, including billing and Containers. Account identity is verified; this does not authorize paid usage or resource creation.                               |
| D1 / Vectorize / Queues inventory  | Read-only `d1 list`, `vectorize list`, and `queues list` returned no databases, indexes, or queues. R2 was deliberately not queried or enabled.                                                                                                                                                              |
| Frontend build                     | `pnpm --filter @finrag/web run cf:build` compiled Next.js, linted/type-checked it, and generated 14 static pages. OpenNext standalone finalization then failed on Windows with `EPERM` during symlink creation. Direct WSL verification is blocked because the configured Ubuntu 24.04 VHDX path is missing. |
| Workers & Pages inventory          | Previously displayed “No projects found.” This does not establish the inventory state of other Cloudflare products.                                                                                                                                                                                          |
| Resource creation                  | None. No deployment, binding, secret, domain, database, bucket, queue, index, billing activation, or plan change was performed.                                                                                                                                                                              |
| Application validation             | No application tests or builds were run for this documentation-only audit. Prior results are recorded in [checkpoints.md](../checkpoints.md) and [FINAL_IMPLEMENTATION_REPORT.md](../FINAL_IMPLEMENTATION_REPORT.md); they are not new validation of Cloudflare compatibility.                               |

## Compatibility matrix

Status meanings: **COMPATIBLE** means the existing implementation fits the selected free service; **COMPATIBLE AFTER MODIFICATION** means material code/configuration changes and verification are required; **INCOMPATIBLE** means the existing implementation cannot be deployed unchanged under the strict-$0 constraint; **NOT YET VERIFIED** means evidence is insufficient to establish either compatibility or a no-cost guarantee.

| Component                               | Status                                     | Evidence and consequence                                                                                                                                                                                                                                                                                                                 |
| --------------------------------------- | ------------------------------------------ | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Current account plan                    | **COMPATIBLE**                             | Dashboard shows Workers Free, $0. Billing settings and an account-level hard spend cap were not verified.                                                                                                                                                                                                                                |
| Existing FastAPI Container deployment   | **INCOMPATIBLE**                           | The current root Wrangler configuration declares a Container. Dashboard says Containers require Workers Paid. Do not deploy this configuration or enable Containers.                                                                                                                                                                     |
| FastAPI on Python Workers               | **COMPATIBLE AFTER MODIFICATION**          | Cloudflare documents FastAPI and several FINRAG dependencies in Pyodide, but this is not proof the full service works. D1 binding access, ASGI startup, dependencies, CPU behavior, and tests need a separate compatibility spike.                                                                                                       |
| Next.js frontend on Workers             | **COMPATIBLE AFTER MODIFICATION**          | The repository uses Next.js with OpenNext. Dynamic rendering and API calls consume Worker limits; the existing Windows build previously failed during symlink finalization. A Linux build and deployed/free-runtime test are still required. Keep the existing adapter for the spike; do not migrate to a beta adapter without evidence. |
| PostgreSQL / asyncpg                    | **NOT YET VERIFIED**                       | Existing production persistence and migrations target PostgreSQL. No free managed PostgreSQL provider with a suitable no-overage guarantee was verified. Keeping PostgreSQL requires an independently verified free provider; replacing it with D1 is a substantial rewrite.                                                             |
| D1                                      | **COMPATIBLE AFTER MODIFICATION**          | Free allowance is 5 million rows read/day, 100,000 rows written/day, 5 GB account storage, and 500 MB/database. D1 is not an asyncpg URL target or drop-in SQLAlchemy/PostgreSQL substitute. Existing JSONB variants, PostgreSQL upserts, and row-locking queries need redesign and migration tests.                                     |
| R2 object storage                       | **NOT YET VERIFIED**                       | Free allowance is 10 GB-month, 1 million Class A operations/month, and 10 million Class B operations/month. R2 is metered beyond free allowances; no account-level hard stop that guarantees $0 was verified. Do not create a bucket until this is resolved.                                                                             |
| Existing Qdrant provider                | **NOT YET VERIFIED**                       | No independently verified free managed Qdrant deployment was established. The current adapter is not a Vectorize adapter.                                                                                                                                                                                                                |
| Vectorize replacement                   | **COMPATIBLE AFTER MODIFICATION**          | Free allowance is 5 million stored vector dimensions and 30 million queried dimensions/month, with up to 100 indexes. Replace the adapter and validate filters, batch behavior, deletion, consistency, and exhaustion behavior.                                                                                                          |
| Cloudflare Queues                       | **COMPATIBLE AFTER MODIFICATION**          | Free allowance is 10,000 operations/day; free retention is 24 hours. Queue delivery can trigger work but does not remove Workers Free CPU limits. Existing PostgreSQL-locked job processing is not a Queue consumer.                                                                                                                     |
| Workers AI                              | **COMPATIBLE AFTER MODIFICATION**          | Free allocation is 10,000 neurons/day. Model availability and billing must be checked for the chosen model; some models require paid billing. Adapt the existing provider gateway and test inference, quota exhaustion, and failure handling.                                                                                            |
| NVIDIA API                              | **NOT YET VERIFIED**                       | No $0 NVIDIA API allowance or live inference was established. Do not rely on it for this strict-$0 deployment.                                                                                                                                                                                                                           |
| PDF parsing / Docling / OCR             | **INCOMPATIBLE unchanged on Workers Free** | Current ingestion includes PyMuPDF/optional Docling and invokes Tesseract via subprocess. Pyodide package listings do not establish support for this stack, and a 10 ms CPU budget is unsuitable for full-document parsing/OCR. Use a separately verified runtime or redesign; do not claim OCR support on Workers.                      |
| Local sentence-transformers / reranking | **INCOMPATIBLE unchanged on Workers Free** | Existing local embedding/reranking uses model runtime and CPU work not validated for Pyodide/Workers. A Workers AI-based alternative is a separate implementation and quality evaluation.                                                                                                                                                |
| MCP remote server                       | **NOT YET VERIFIED**                       | The Python MCP SDK, transport, external client interoperability, scoped auth, and revocation have not been tested on this runtime. OAuth/client registration may also introduce unverified external dependencies.                                                                                                                        |
| Reports and exports                     | **NOT YET VERIFIED**                       | PDF/DOCX/XLSX generation, memory, CPU, and library compatibility have not been tested in Workers Free.                                                                                                                                                                                                                                   |
| SMTP/email delivery                     | **NOT YET VERIFIED**                       | No free SMTP service with a verified zero-cost guarantee was selected. Do not add or enable one for this audit.                                                                                                                                                                                                                          |

## Repository findings relevant to the $0 constraint

- The root [wrangler.jsonc](../wrangler.jsonc) configures a Container for the API, which is outside the verified Free plan.
- SQLAlchemy persistence is PostgreSQL-oriented. The repository has seven Alembic revisions; migrations use PostgreSQL-specific behavior, and persistence/worker code uses row locks including `skip_locked`. D1 requires a different repository/job-claim design and schema migration path.
- Tenant/workspace isolation is represented in core services and query filters. A D1/Vectorize rewrite must preserve those predicates and be tested for cross-tenant access; changing databases does not itself preserve isolation.
- The Qdrant adapter filters vectors by workspace and document metadata. Vectorize needs an explicit adapter with equivalent filter and deletion tests.
- Document ingestion is asynchronous in the existing Python worker, but the worker's database/job model is not a Cloudflare Queue consumer. Queue wiring, retry/dead-letter behavior, idempotency, and authenticated access to stored objects remain unimplemented for this target.
- The current source supports real document parsing and research integrations only in the existing server-side architecture. Do not expose production upload or research controls if their backing services are not configured and tested.

## Recommended decision

Do **not** deploy the complete FINRAG application or claim production readiness on the basis of the Free plan. A Cloudflare-only free design is plausible for a restricted edge/API slice using D1, Vectorize, Queues, and a non-paid Workers AI model, but it does not currently satisfy FINRAG's full document-processing workflow.

Before any resource creation:

1. Account identity is now verified with `wrangler whoami`. Keep the account on Free and do not use the token's billing/Containers capabilities.
2. Read-only inspect the exact account's relevant resource inventories; do not reuse, change, or delete unrelated resources.
3. Establish that each service cannot incur charges beyond its free allowance, especially R2. If no hard no-charge safeguard can be demonstrated, do not use that service.
4. Run local compatibility spikes and tests before deploying: Python Worker health route, Next.js build/runtime, D1 schema/repository prototype, Vectorize adapter, Queue consumer, Workers AI inference, and authorization/isolation.
5. Decide how heavyweight parsing/OCR will run without paid Cloudflare Containers. Until that is solved, full ingestion is blocked.

## Prior release evidence (not rerun)

The latest recorded full Python suite in [checkpoints.md](../checkpoints.md) is **216 passed, 2 skipped, 4 warnings; 218 collected**. Two opt-in NVIDIA tests were skipped. The prior release gate also records a failed Python dependency audit, a Windows OpenNext build failure during symlink finalization, and no Linux build, staging deployment, or complete live integration. These results are historical; no tests/builds were run in this audit.

## Official Cloudflare references

Limits below are based on the official documentation checked on 2026-12-31. Limits and pricing can change; recheck them before provisioning.

- [Workers pricing and limits](https://developers.cloudflare.com/workers/platform/pricing/)
- [D1 pricing](https://developers.cloudflare.com/d1/platform/pricing/)
- [D1 limits](https://developers.cloudflare.com/d1/platform/limits/)
- [R2 pricing](https://developers.cloudflare.com/r2/pricing/)
- [Vectorize pricing](https://developers.cloudflare.com/vectorize/platform/pricing/)
- [Queues pricing and limits](https://developers.cloudflare.com/queues/platform/pricing/)
- [Workers AI pricing](https://developers.cloudflare.com/workers-ai/platform/pricing/)
- [Python Workers overview](https://developers.cloudflare.com/workers/languages/python/)
- [Python Workers packages](https://developers.cloudflare.com/workers/languages/python/packages/)
- [Python Workers FFI](https://developers.cloudflare.com/workers/languages/python/python-workers-ffi/)
- [OpenNext for Cloudflare](https://opennext.js.org/cloudflare)
- [Cloudflare's Next.js guidance](https://developers.cloudflare.com/workers/framework-guides/web-apps/nextjs/)
