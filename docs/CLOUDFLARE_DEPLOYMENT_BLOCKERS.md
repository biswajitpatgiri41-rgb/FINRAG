# FINRAG Cloudflare Deployment Blockers — Phase 1

**As of:** 2026-12-31 · **Status:** **BLOCKED — no deployment attempted.**
**Source of truth:** This file records Cloudflare-specific gates. Product and
security blockers remain in [`PRODUCTION_BLOCKERS.md`](./PRODUCTION_BLOCKERS.md)
and [`PRODUCTION_RELEASE_CHECKLIST.md`](./PRODUCTION_RELEASE_CHECKLIST.md).

| ID    | Priority | Status         | Blocker                                                                                                                                                                                                                                                         | Exit condition                                                                                                                                                    |
| ----- | -------- | -------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| CF-01 | P0       | BLOCKED        | Cloudflare dashboard stops at “Performing security verification” in the shared browser. No authenticated account was reached.                                                                                                                                   | User completes the check in the shared browser and selects the intended account. No passwords, 2FA codes, cookies, or tokens are to be sent to the agent.         |
| CF-02 | P0       | BLOCKED        | Paid plan/account approval and usage budget are unknown. Containers require Workers Paid; usage can incur additional Worker, Durable Object, Container CPU/memory/disk, egress and logging costs.                                                               | Confirm account billing owner and obtain explicit approval after reviewing a usage-based cost estimate. Create no paid resources beforehand.                      |
| CF-03 | P0       | BLOCKED        | Root Container configuration omits `scheduling_policy`, selecting Cloudflare's deprecated `default` policy. A first deployment has not occurred.                                                                                                                | Choose and implement a current supported policy with correct Durable Object/Container image lifecycle, then validate locally and on staging.                      |
| CF-04 | P0       | BLOCKED        | The existing OpenNext build failed on Windows at symlink finalization; no supported Linux image build or Workers runtime preview passed. Docker was reported unavailable in the latest release assessment.                                                      | Run all API/web/worker/MCP builds and runtime previews on a supported Linux/Docker-compatible runner.                                                             |
| CF-05 | P0       | BLOCKED        | `scripts/cloudflare/deploy.ps1` has no verified authenticated Cloudflare account, rejects unresolved placeholder origins, and requires local Docker. No Workers Builds project is configured.                                                                   | Select an approved build path, configure verified isolated staging names/origins, authenticate through the approved flow, and validate a non-production deploy.   |
| CF-06 | P0       | BLOCKED        | API, Python worker and MCP are not a complete deployed topology. The current deployment script deploys only API and web; no separate worker/MCP deployment configuration is present.                                                                            | Choose explicit service routing and a supported supervised Python worker runtime; deploy and verify MCP separately or document/test its API composition.          |
| CF-07 | P0       | BLOCKED        | Staging PostgreSQL, private R2, Qdrant, OAuth issuer, SMTP/telemetry, and model resources are not provisioned or tested.                                                                                                                                        | Obtain cost approval, provision isolated staging resources/secrets, run migrations, and pass connectivity, auth, tenant-isolation, outage, and recovery tests.    |
| CF-08 | P1       | BLOCKED        | Current app uses direct TLS PostgreSQL from Python. Hyperdrive is a Worker binding; HTTP outbound intercepts can reach Worker bindings, but no secure HTTP database gateway compatible with FINRAG's SQLAlchemy/asyncpg operations has been designed or tested. | Keep direct verified-TLS PostgreSQL unless a secure, fully compatible Hyperdrive path is implemented and benchmarked. Do not claim Hyperdrive is integrated.      |
| CF-09 | P1       | BLOCKED        | R2 S3 adapter configuration is not live-validated; direct Container egress to R2 is billable per current Container pricing.                                                                                                                                     | Verify private bucket behavior, authorization, checksums, retention, failures, upload limits, and egress costs in staging.                                        |
| CF-10 | P1       | BLOCKED        | Cloudflare Queues have no producer/consumer/outbox/acknowledgement implementation.                                                                                                                                                                              | Keep PostgreSQL jobs as source of truth until transactional outbox, idempotent consumer, pull/push choice, retry/DLQ, ack, and recovery tests are implemented.    |
| CF-11 | P1       | BLOCKED        | Current Cloudflare docs recommend beta vinext for Next.js, while the repository is configured for OpenNext. Compatibility has not been checked.                                                                                                                 | Run the official compatibility check and compare required Next.js features; retain or migrate only after behavior tests and a reviewed rollback plan.             |
| CF-12 | P0       | BLOCKED        | FINRAG release gates remain open: dependency audit failure, unresolved live model inference, incomplete/untested end-to-end journey, production auth/MCP interoperability, backup/restore, distributed rate limiting, and staging security.                     | Close or explicitly disposition each required gate in the release checklist with executed staging evidence.                                                       |
| CF-13 | P2       | NOT REPRODUCED | Prior VS Code message said it could not keep changes to `deploy.ps1`. The tracked script is clean, LF-normalized, and unchanged since its Phase 9 commit; no repository-level corruption or runtime failure was found.                                          | If the editor error recurs, capture the exact operation/error and editor session context before attempting an edit. Do not overwrite or reset the tracked script. |

## Explicit non-actions

- No Cloudflare resources, domain records, queues, buckets, databases, or
  Workers were created.
- No account plan, billing, paid feature, or custom domain was changed.
- No deployment config, lockfile, application source, or existing user change
  was modified as part of the repository audit.
- No `.env` values, browser cookies, passwords, 2FA codes, or API tokens were
  read or disclosed.
- No staging or production deployment is claimed.

## Next required action

The user must complete Cloudflare's security verification in the shared
integrated browser. After access is available, verify the intended account and
resource permissions without creating anything. Then provide a concrete cost
estimate and obtain approval before enabling paid features or provisioning
resources.
