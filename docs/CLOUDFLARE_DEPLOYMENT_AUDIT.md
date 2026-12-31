# FINRAG Cloudflare Deployment Audit — Phase 1

- **Audit date:** 2026-12-31
- **Repository:** `C:\Users\LOQ\Downloads\Python_programs\FINRAG`
- **Audited commit:** `44fdcca` (`Document security remediation blockers`)
- **Phase status:** **BLOCKED** — repository audit completed; the dashboard is accessible, but account selection, plan, and Container resources remain unverified.
- **Deployment status:** **No Cloudflare resources created; no deployment attempted.**

## Scope and evidence

This is the Phase 1 repository, Git, deployment-scaffolding, and browser
accessibility audit. It is not a full source-code security review or a
production compatibility certification. The repository has 319 tracked files.
The deployment-relevant manifests, Dockerfiles, Wrangler configs, Cloudflare
scripts, current production reports/checkpoints, and service boundaries were
inspected. `.env` was not opened; no credential values or browser session data
were read.

### Git and workspace state

- Branch: `main`, at `origin/main` when inspected.
- Audited HEAD: `44fdcca`.
- Existing uncommitted changes before this audit:
  - `docs/FINANCIAL_INTELLIGENCE.md`
  - `scripts/benchmark_models.py`
- These changes were inspected as diffs, left untouched, and are not included
  in this audit's intended documentation changes.
- `scripts/cloudflare/deploy.ps1` is tracked, clean, LF-normalized, and was
  introduced in commit `78faa58` (`Prepare FINRAG Cloudflare deployment`).
  There is no later diff to that script. The reported VS Code “could not keep
  changes” error is not reproducible from the repository state and does not
  identify a PowerShell runtime failure. No edit was attempted. The exact
  editor/session failure remains unverified.
- No critical deployment configuration was changed, so no backup copy was
  needed or created.

### Cloudflare dashboard access

The shared integrated browser was accessible and navigated to the official
Cloudflare dashboard. Initially, Cloudflare displayed “Performing security
verification”; the user completed that step manually. The Workers & Pages UI
then displayed “No projects found.” The Containers page had no populated
resource inventory, and account-specific requests also produced 401/403/404 or
aborted responses. The UI evidence suggests no Workers projects are present,
but does not establish Container inventory, account permissions, plan, or
whether this is the intended account. No CAPTCHA/security check was attempted
by the agent, and no credentials, cookies, tokens, or unrelated Gmail content
were accessed. User confirmation of the selected account and a reliable
Container/plan view are still required.

## Existing repository architecture

| Component             | Inspected implementation                                                                                                                                                            | Phase 1 finding                                                                                                                                                          |
| --------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| Frontend              | `apps/web`: Next.js 15.5.29, React 19, OpenNext Cloudflare adapter 1.21.2, Wrangler assets config, App Router pages.                                                                | OpenNext is configured and the Windows Cloudflare build previously failed at standalone symlink tracing (`EPERM`). No Linux build or Workers runtime preview has passed. |
| API                   | FastAPI on CPython 3.13; `infra/docker/python.Dockerfile` has `api`, `worker`, and `mcp` stages. Root Wrangler config fronts the API through a Worker and Container Durable Object. | Python does not run as an ordinary JavaScript Worker here. The configured API Container has not been built or deployed.                                                  |
| Background worker     | Separate long-running Python process using PostgreSQL jobs and Qdrant; worker image includes Tesseract.                                                                             | No Cloudflare Worker/Container deployment config for the background process is present. No deployed supervisor, queue consumer, or stale-job recovery has been verified. |
| MCP                   | Python MCP service and API routing/code exist.                                                                                                                                      | No separate MCP Wrangler deployment is configured. Live MCP/OAuth integration remains blocked per the release evidence.                                                  |
| Relational database   | PostgreSQL remains primary. Python uses SQLAlchemy/asyncpg and the shared database layer enforces TLS for remote DSNs.                                                              | Current Python Container path is direct PostgreSQL connectivity, not a Hyperdrive binding. No database or TLS handshake has been tested from a Container.                |
| Object storage        | Shared core supports local and S3-compatible R2 storage; API configuration accepts environment-scoped R2 credentials.                                                               | Private R2 bucket, keys, authorization, retention, and live upload/download have not been provisioned or verified.                                                       |
| Vector store          | Qdrant remains the existing vector integration.                                                                                                                                     | No Cloudflare Vectorize migration is justified by current evidence; live Qdrant connection, isolation, and retrieval are untested.                                       |
| Queueing              | PostgreSQL processing-job records are the source of truth; project documentation defers Queues pending an outbox/ack protocol.                                                      | No Cloudflare Queue producer, consumer, DLQ, or recovery protocol exists.                                                                                                |
| Secrets/observability | Wrangler configs enable Worker observability; API gateway forwards an explicit allow-list of environment values.                                                                    | No Cloudflare secrets or production observability destination were configured or inspected.                                                                              |

## Existing Cloudflare configuration and operational script

- Root `wrangler.jsonc` declares `finrag-api`, an API Worker, one
  `FinragApiContainer` class, `standard-2` instances, `max_instances: 10`, and
  legacy `migrations` configuration. Staging and production origins are
  `.example.invalid` placeholders. Production disables `workers.dev`.
- The root config omits `scheduling_policy`, which selects Cloudflare's
  `default` Container policy. Current official documentation marks that policy
  deprecated. The existing legacy `migrations` array is supported by current
  docs, but it must not be combined with the newer `exports` configuration.
  Since this configuration has not been deployed, the scheduling choice must
  be resolved before first deployment.
- `apps/web/wrangler.jsonc` declares separate staging/production Worker names
  and assets; it does not provide verified domains.
- `services/api/cloudflare/worker.ts` starts the API Container, polls
  `/ready`, and starts it with `enableInternet: true`. That permits public
  outbound access; a tested egress allow-list is not present.
- `scripts/cloudflare/deploy.ps1` validates HTTPS origin syntax, migration
  confirmation, a production confirmation switch, Docker availability, and
  placeholder origins. It runs `wrangler whoami`, builds the web Worker, then
  deploys the API and frontend. It does not provision infrastructure/secrets,
  deploy the separate Python worker or MCP process, run post-deployment smoke
  tests, or implement a rollback.
- The deploy script currently requires local Docker. Current Cloudflare
  Workers Builds can build Dockerfile images in its managed Linux environment,
  but no Workers Builds project or staging Worker is configured.

## Current official Cloudflare documentation checked

Documentation was retrieved on 2026-12-31:

- [Next.js on Workers](https://developers.cloudflare.com/workers/framework-guides/web-apps/nextjs/):
  Cloudflare recommends vinext for Next.js on Workers; vinext is beta and
  requires compatibility checks before migration.
- [OpenNext adapter](https://developers.cloudflare.com/workers/framework-guides/web-apps/opennext/):
  remains documented for maintaining existing OpenNext applications and
  migration when compatibility allows; it supports the documented App Router,
  SSR, streaming, and related features, with listed limitations.
- [Containers configuration](https://developers.cloudflare.com/containers/configuration/wrangler/)
  and [scheduling policies](https://developers.cloudflare.com/containers/configuration/scheduling-policy/):
  legacy `default` scheduling is deprecated; `durable_object` scheduling is
  beta and requires explicit image/start behavior. Existing apps may continue
  using the legacy configuration; the policies are not interchangeable by
  changing one config value.
- [Container deployment](https://developers.cloudflare.com/containers/guides/deploy/):
  Wrangler builds Dockerfile images locally; Workers Builds is an alternative.
  Deployment is not transactional, and the first Container deployment may take
  several minutes.
- [Container limits](https://developers.cloudflare.com/containers/platform/limits/):
  `standard-2` is 1 vCPU, 6 GiB RAM, 12 GB disk; outbound HTTP request bodies
  have a 100 MiB default limit. A 50 MiB FINRAG upload limit is below that
  default, but the complete upload path still needs real tests.
- [Container pricing](https://developers.cloudflare.com/containers/platform/pricing/):
  Containers require Workers Paid; the documented account minimum is $5 USD per
  month, with additional Worker, Durable Object, provisioned memory/disk, CPU,
  and regional egress charges. Container-to-R2 egress is billed by Containers
  despite R2 Internet egress being free. No paid resources were created.
- [Hyperdrive PostgreSQL support](https://developers.cloudflare.com/hyperdrive/examples/connect-to-postgres/):
  Hyperdrive exposes a Worker binding and documents supported JavaScript
  drivers. Current [Container binding access](https://developers.cloudflare.com/containers/configuration/workers-connections/)
  uses outbound HTTP intercepts to a Worker entrypoint. This is not a direct
  Hyperdrive connection string for the Python SQLAlchemy/asyncpg process; a
  custom HTTP query gateway would need independent security and behavior
  validation.
- [Queues pull consumers](https://developers.cloudflare.com/queues/configuration/pull-consumers/):
  HTTP pull is available to external runtimes, but requires queue read/write
  authorization and explicit pull/ack/retry behavior; FINRAG has not
  implemented that consumer.
- [R2 S3 API](https://developers.cloudflare.com/r2/api/s3/):
  the existing S3-compatible adapter remains a viable candidate, subject to
  private-bucket and live authorization/integration tests.

## Validation evidence and limits

No application tests, builds, Cloudflare commands, or deployments were run in
this Phase 1 audit. Prior executed local checks remain documented in
`checkpoints.md`, `docs/PRODUCTION_TEST_REPORT.md`, and
`FINAL_IMPLEMENTATION_REPORT.md`; they are not rerun or relabeled here. The
latest recorded Phase 10 results include 216 Python tests passed, 2 skipped,
and 4 warnings; the Python dependency audit failed on Pillow; the Windows
OpenNext build failed during symlink finalization; Linux builds and staging
deployment were not run.

## Phase 1 conclusion

The repository has substantial Cloudflare scaffolding, but it is not deployed
and is not ready to deploy. Before staging, resolve the dashboard resource
authorization failure, obtain explicit approval for any paid plan/resource, select a
supported Container scheduling policy, assess vinext compatibility without
discarding Next.js behavior, provide Linux build capacity, configure isolated
staging services/secrets, and close or formally disposition the release
blockers in [`PRODUCTION_BLOCKERS.md`](./PRODUCTION_BLOCKERS.md). No
production-readiness claim is made.
