# FINRAG Cloudflare Deployment Plan

**Created:** 2026-12-31
**Status:** Proposed; no Cloudflare resources or deployments are authorized by
this plan.
**Release gate:** Keep the final state `BLOCKED` until staging acceptance and
operational/security gates pass.

This plan follows the existing FINRAG architecture. It does not recreate
services, migrate the relational database, replace Qdrant, or remove product
features to obtain a successful build.

## Provisional architecture

| Service                 | Candidate                                                                                                                     | Decision needed before deployment                                                                                                                                                                                                                                            |
| ----------------------- | ----------------------------------------------------------------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Next.js web             | Cloudflare Workers, preserving the existing Next.js app. OpenNext is configured today; Cloudflare now recommends beta vinext. | Run vinext's compatibility check and compare with the current OpenNext route behavior. Keep the existing adapter unless a tested migration is compatible with every required route, auth behavior, streaming, assets, and caching.                                           |
| FastAPI API             | Existing CPython 3.13 Linux image behind a Worker and Container Durable Object.                                               | Resolve the deprecated default scheduling policy before first deploy. Verify image build, Container startup/readiness, multi-instance state, resource limits, egress, cold starts, and rollback behavior.                                                                    |
| Ingestion/report worker | Long-running Python process in a supported Linux Container/runtime with explicit supervision and restart behavior.            | Choose and implement a runtime/deployment path; `deploy.ps1` currently does not deploy this service. Do not move long parsing/OCR into a short request handler.                                                                                                              |
| MCP                     | Existing MCP Python service or explicitly mounted API process, according to verified current contracts.                       | Select one externally reachable entrypoint, configure a live OAuth issuer, and test two independent clients. No MCP deployment should be inferred from the API Worker deployment.                                                                                            |
| PostgreSQL              | Existing PostgreSQL system of record with verified TLS from Python services.                                                  | Select a provider/network route, connection budget, migration runner, backup/restore, and tenant-isolation test. Hyperdrive remains an evaluation item: a Worker binding is not directly available to SQLAlchemy/asyncpg; do not insert an unvalidated SQL-over-HTTP bridge. |
| Document storage        | Private R2 using the existing S3-compatible abstraction, or an explicitly tested Worker-binding gateway.                      | Provision separate staging credentials/bucket only after approval; validate checksum, download authorization, tenant denial, retention, outage recovery, upload limits, and Container egress charges.                                                                        |
| Vectors                 | Existing Qdrant.                                                                                                              | Provision a separate staging endpoint and key; test tenant filtering, indexing, retrieval, deletion, and reindex. Do not switch to Vectorize without an evaluated migration and quality comparison.                                                                          |
| Job dispatch            | Keep PostgreSQL jobs as source of truth initially. Cloudflare Queues are optional future transport.                           | Do not create/enable Queues until the transactional outbox, idempotent consumer, acknowledgements, retry/DLQ, and recovery path exist and pass tests.                                                                                                                        |
| Secrets/telemetry       | Cloudflare environment secrets and redacted observability.                                                                    | Use separate environments and least privilege; never use frontend `NEXT_PUBLIC_*` for secrets. Verify redaction and retention before enabling document-content telemetry.                                                                                                    |

## Ordered execution gates

### Gate 1 — Resolve access and approvals

1. The user completes Cloudflare's browser security verification and selects
   the intended account, if prompted. The agent must not bypass or complete
   CAPTCHA, password, 2FA, or security confirmation steps.
2. Verify account identity, feature availability, plan, billing owner, and
   permitted deployment scope in the dashboard.
3. Before enabling Workers Paid or creating any paid resource, show a
   usage-based estimate and obtain explicit approval. Current published docs
   state a $5/month Workers Paid account minimum plus metered costs; Container
   memory/disk, active CPU, Worker/DO use, regional egress, logging, external
   PostgreSQL/Qdrant, NVIDIA, SMTP, and R2 operations/storage may add costs.
4. Do not use production credentials in local development or staging.

### Gate 2 — Correct and verify deployment configuration

1. Back up each critical config file before changing it; record the original
   commit and restore instructions.
2. Decide Container scheduling policy. Current config omits
   `scheduling_policy`, selecting deprecated `default`. Evaluate the supported
   replacement, required image/start config and deployment consequences before
   first deploy; do not combine modern `exports` with legacy `migrations`.
3. Run a non-destructive compatibility comparison for vinext versus existing
   OpenNext. Do not migrate merely because vinext is the current default.
4. Ensure exact environment names, origins, Worker names, bindings, secret
   names, and rollback identifiers; remove `.example.invalid` placeholders
   only when real verified staging hosts are supplied.
5. Add explicit staging deployment configuration for the Python worker and
   MCP path. A successful API Worker deploy alone does not deploy them.
6. Preserve external services and dependencies. Keep PostgreSQL and Qdrant
   unless a separately approved, tested migration is justified.

### Gate 3 — Build and verify locally/on Linux

1. Run lock consistency, Python tests/lint/type checks/compile, Node frozen
   install, frontend lint/typecheck, Wrangler typecheck, and dependency audits.
2. Build API, worker, MCP, and web images/Worker outputs on a supported Linux
   Docker-compatible runner. Windows `EPERM` from standalone symlink tracing
   is not a passing build.
3. Exercise the Worker-runtime preview for auth cookies, API routing, assets,
   SSE/streaming, upload failures, error handling, caching/isolation, and
   browser-to-API CORS behavior.
4. Resolve or formally risk-accept dependency/security blockers using the
   release process. The current Pillow advisory means `uv audit --locked` is
   not a pass.

### Gate 4 — Provision isolated staging

After cost approval, create only separate staging resources: Workers,
PostgreSQL database/role, private R2 bucket/key, Qdrant endpoint/collection,
OAuth issuer/client, SMTP test identity, and observability destination as
needed. Avoid custom domains unless the owner verifies the DNS zone and
approves the change. Do not create Queues until their producer/consumer
protocol is implemented.

Configure secrets using the dashboard or a secure secret-input mechanism;
never pass values on command lines, store them in files, or paste them in chat.
Run and verify the staging database migration through the approved runner;
record the revision and an independent restore point.

### Gate 5 — Deploy in sequence

1. Deploy the API Worker and Container.
2. Deploy/configure the separately supervised background worker and MCP
   endpoint.
3. Verify `/health` and `/ready`, PostgreSQL TLS, private R2, Qdrant, and
   OAuth wiring with non-production test identities.
4. Deploy the web Worker with the exact staging API URL embedded at build
   time.
5. Verify HTTPS, domain/CORS/cookies, logs and redaction, and rollback versions.
6. Do not promote production traffic.

Cloudflare documents that Container deployments are not transactional; the
new Worker can become active before a Container image/configuration update
completes. Keep a known-good version/image pair and verify each service
separately after deployment.

### Gate 6 — Staging acceptance and release decision

Execute the exact workflow and release checks in
[`PRODUCTION_RELEASE_CHECKLIST.md`](./PRODUCTION_RELEASE_CHECKLIST.md),
including real authorized annual-report ingestion, citations, deterministic
calculations, report exports, tenant denial, live NVIDIA inference/streaming,
MCP client interoperability, outage recovery, monitoring, restore, and a
rollback drill. Use the actual staging services. Record each command and
result in `docs/CLOUDFLARE_PRODUCTION_TEST_REPORT.md`.

Only after all mandatory security, product, service, build, and operational
gates pass may a separately approved production deployment be considered.

## Cost-control notes

Do not treat “free tier” as “no cost.” Containers are not included in the
Workers Free plan. The currently published pricing lists a $5/month Workers
Paid minimum and included usage/overage for provisioned Container memory and
disk, active CPU, Worker requests/CPU, Durable Objects, logs, and outbound
network. R2 has its own storage/operation pricing; Container egress to R2 is
charged as Container egress. Third-party database/vector/model/email/telemetry
charges are separate. A usage-specific estimate and approval are required
before resource creation; see the future deliverable
[`CLOUDFLARE_COST_ESTIMATE.md`](./CLOUDFLARE_COST_ESTIMATE.md).
