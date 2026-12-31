# FINRAG $0 Cloudflare Deployment Roadmap

**Current state:** Phase 1 compatibility/account audit updated with read-only inventory evidence; no resources created.

**Release assessment:** Not deployed; full Cloudflare Free acceptance is currently blocked by runtime and cost guarantees.

## Phase 1 — Repository and account eligibility audit

**Status: IMPLEMENTED (audit/documentation only).**

- Confirmed dashboard plan shows Free, $0.
- Confirmed Containers require Workers Paid; excluded them.
- Confirmed Wrangler is authenticated and the active account identity is verified.
- Mapped current PostgreSQL, Qdrant, Python worker, document processing, Next.js, model, and MCP dependencies to Cloudflare Free alternatives and identified gaps.
- Recorded official free limits and R2 overage risk.
- No cloud resources, deployments, credentials, billing changes, or application code were changed.

## Phase 2 — Account identity and zero-cost eligibility gate

**Status: IN_PROGRESS — Wrangler identity is verified; D1/Vectorize/Queues inventories are empty, while R2, hard no-charge controls, and live inference remain unverified.**

Prerequisites:

1. Wrangler login is complete; `wrangler whoami` reports the account ID in the dashboard URL. Keep the token restricted to read-only eligibility checks until separate approval.
2. Read-only inventory of Workers, D1, R2, Vectorize, Queues, and Workers AI is reviewed before creating anything. Do not use, modify, or delete unrelated resources.
3. Verify account billing settings and enforceable hard no-charge controls for every planned product. R2 remains blocked without a proven no-overage safeguard.
4. Stop if any prompt requires Workers Paid, Containers, payment method, billing activation, or a potentially chargeable resource.

No resource creation is authorized by this roadmap phase.

## Phase 3 — Local compatibility spike (no provisioning)

**Status: NOT_STARTED.**

Run local-only checks, without `--remote` or deployment:

- Linux Next.js/OpenNext production build.
- Python Worker/Pyodide health route and import/lifespan test for the actual dependency lock.
- Exercise an authenticated API request and its failure behavior.
- Prototype D1-compatible repository behavior using local tooling; do not reuse PostgreSQL migrations as-is.
- Prototype Vectorize and Workers AI bindings with local or mocked test fixtures only; do not present mocks as live integrations.
- Establish whether any real document parser can meet the Worker runtime constraints. Tesseract/subprocess and full Docling processing are blockers unless a proven alternate runtime is selected.

Record command/output evidence, exact versions, CPU/memory constraints, and all failed checks before proceeding.

## Phase 4 — Architecture and migration decision

**Status: NOT_STARTED; depends on Phases 2 and 3.**

- Decide whether to proceed with a restricted Cloudflare edge slice or stop the Cloudflare migration.
- Design new D1 schema/migrations and replace PostgreSQL-specific transactions/row locks.
- Implement Vectorize adapter and preserve workspace/document provenance filters.
- Adapt the model gateway to only an account-eligible non-paid Workers AI model.
- Define a Queue consumer, idempotency, retry/dead-letter, retention, and bounded-use policies.
- Decide the document-processing runtime. If Cloudflare Free cannot process real PDFs/OCR, explicitly exclude upload/processing or evaluate a user-controlled local worker as a separate user-approved design; do not silently substitute fake results.
- Obtain explicit user approval before any service provisioning. A free allowance without a no-charge ceiling does not satisfy the absolute $0 constraint.

## Phase 5 — Isolated resource provisioning

**Status: NOT_STARTED; blocked until prior gates close and user approves.**

- Check target names and account inventory read-only immediately before creation.
- Create only explicitly approved FINRAG resources; never repurpose unrelated resources.
- Use isolated staging data and least-privilege bindings.
- Provision only services proven incapable of incurring charges under the agreed constraint; otherwise leave them uncreated.
- Use separate environment-specific names/configuration and do not copy production credentials into development.

## Phase 6 — Integration, security, and recovery verification

**Status: NOT_STARTED.**

Run and record:

- Clean D1 migration, rollback/recovery, concurrent writes/job claims, and tenant-isolation tests.
- R2 upload/download, authorization, deletion, interrupted upload, and quota-stop tests (only if the $0 gate is proven).
- Vectorize idempotent upsert/search/delete, filters, outage, and quota tests.
- Queue retries, duplicate delivery, dead-letter recovery, and worker restart tests.
- Workers AI live inference for the approved model, output validation, quota exhaustion, and outage handling.
- Real annual-report extraction, OCR, tables, evidence, citations, research, exports, and authorized MCP client tests.
- Linux build, responsive frontend tests, security tests, observability, backup/restore, and rollback.

Mocks may support unit tests but do not count as live integration evidence.

## Phase 7 — Release decision

**Status: NOT_STARTED.**

Release only after every required feature has executed against the selected $0 infrastructure, no critical/high security issue remains, the no-charge guard is proven, and rollback/recovery is tested. Otherwise report **NOT READY** or explicitly scope a restricted deployment; never represent it as the complete FINRAG workflow.

## Immediate next action

Do not start a build/deploy command or create R2, D1, Vectorize, Queue, or Workers AI resources. Continue with local compatibility work that does not provision remote state, and obtain explicit approval before charge-capable resources are touched.
