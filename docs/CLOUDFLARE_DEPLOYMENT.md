# FINRAG Cloudflare Staging Deployment

**Current state:** Deployment configuration is prepared; no staging deployment
has been performed. Docker, Cloudflare account credentials, staging
infrastructure, and domain ownership were unavailable in this environment.

## Prerequisites

- Cloudflare Workers Paid plan with Containers enabled for the account.
- Linux Docker-compatible build environment for the API Container image; local
  Wrangler deployment builds Dockerfile images. Workers Builds may build from a
  connected Git repository in its Linux environment.
- Node.js 24 and pnpm 12; Python 3.13 and `uv` for migrations and worker
  validation.
- `CLOUDFLARE_ACCOUNT_ID` and a narrowly scoped `CLOUDFLARE_API_TOKEN`, or an
  authenticated Wrangler profile. Never print or check in the token.
- Separate staging PostgreSQL, Qdrant, R2 bucket and scoped credentials.
- A staging NVIDIA credential/model that has passed a real inference check.
- A registered test email/SMTP identity if account registration or password
  recovery is included in acceptance.
- A staging OAuth issuer/client if remote MCP authentication is in acceptance.
- Approved staging web/API hosts and exact HTTPS origins.

## Local checks

From the repository root:

```powershell
uv lock --check
uv run --all-packages pytest
uv run --all-packages ruff check .
uv run --all-packages ruff format --check services packages
uv run --all-packages mypy services packages
uv run --all-packages python -m compileall -q services packages
pnpm install --frozen-lockfile
pnpm lint
pnpm typecheck
pnpm cloudflare:typecheck
pnpm audit --audit-level moderate
```

Build and preview the frontend using a supported Linux environment:

```powershell
$env:NEXT_PUBLIC_FINRAG_API_URL = "https://<staging-api-host>"
pnpm --filter @finrag/web run cf:build
pnpm --filter @finrag/web run cf:preview
```

The API Container must be built and started using the Linux Dockerfile. The
Docker build context is the repository root; the Wrangler API config points at
`infra/docker/python.Dockerfile`. The default final Docker stage is the API.
Explicit worker and MCP targets remain available via `--target worker` and
`--target mcp`.

## Provision staging resources

1. Create a separate staging PostgreSQL database/user with least-privilege
   access. Restrict its network access to the actual Container egress path and
   verify the provider's certificate/hostname. Do not assume Hyperdrive applies
   to this Python Container.
2. Create the private staging R2 bucket, S3-compatible key, Qdrant collection,
   OAuth client, SMTP identity, and monitoring destination as required.
3. Configure the staging Worker secrets and `vars` described in
   [environment configuration](./CLOUDFLARE_ENVIRONMENTS.md). Do not use any
   production credentials.
4. Confirm `FINRAG_WEB_ORIGIN` equals the exact staging frontend origin,
   `SESSION_COOKIE_SECURE=true`, and storage is set to `r2`.
5. Apply migrations from the authorized migration runner:

   ```powershell
   $env:FINRAG_ENV = "staging"
   .\scripts\cloudflare\migrate.ps1 -Environment staging
   ```

6. Confirm the active Alembic revision and create/verify Qdrant collections.
   Queue creation is intentionally deferred until an outbox and consumer are
   implemented.

## Deploy staging

Use an authenticated Linux Docker-compatible runner:

```powershell
.\scripts\cloudflare\deploy.ps1 `
  -Environment staging `
  -ApiUrl "https://<staging-api-host>" `
  -MigrationsApplied
```

The script first builds OpenNext with the selected API URL embedded, then
deploys the API Worker/Container and the frontend Worker. A failed frontend
build therefore cannot leave a newly deployed API paired with the previous
frontend. It refuses production unless `-ConfirmProduction` is explicitly
supplied. It does not create DNS records, provision external data services,
set secrets, or run migrations.

For CI, use a protected staging environment, a short-lived least-privilege
Cloudflare token, Linux Docker support, pnpm frozen installs, and stored
redacted logs. Deploy the web and API Workers as separate resources. Do not
configure a production Worker as a non-production branch build target.

## Staging acceptance checklist

Run and record all results before promoting:

1. API Worker startup, Container cold start, Container restart, and graceful
   shutdown; verify `/health` and `/ready`.
2. API readiness with PostgreSQL and private R2; verify an outage fails readiness
   without leaking DSNs or credentials.
3. Execute a clean database migration, an upgrade, and a tested backup/restore
   in staging.
4. Create two isolated workspaces; test cross-tenant document, report,
   conversation, and vector access denial.
5. Upload an authorized real annual report and a scanned/table-heavy sample;
   verify storage checksum, extraction provenance, OCR, indexing completion,
   retrieval, deletion, and retention.
6. Run a real NVIDIA completion and streaming request using the staging key.
   A health endpoint is not inference verification. Confirm the model ID,
   citations, provider error handling, latency, and usage reporting.
7. Test login, secure cookies, CSRF, refresh/revocation, registration/reset
   delivery, expiration, and rate limiting from the staging web origin.
8. Exercise queue processing only after a transactional outbox, idempotent
   consumer, retry/DLQ, and acknowledgement implementation exists.
9. Verify HTTPS, exact CORS/domain configuration, edge rate limits, logs/OTLP,
   alerting, backup retention, and successful rollback.

Use the smoke script for basic URL checks:

```powershell
.\scripts\cloudflare\verify-staging.ps1 `
  -WebUrl "https://<staging-web-host>" `
  -ApiUrl "https://<staging-api-host>"
```

It checks only web availability and API liveness/readiness. It is not a
substitute for the acceptance checklist or proof of model inference.

## Health and operations

- `/health` is liveness; it does not prove dependencies or inference work.
- `/ready` checks PostgreSQL and document storage. It does not prove Qdrant,
  authentication delivery, NVIDIA inference, queue consumption, or MCP OAuth.
- The worker performs its own PostgreSQL/Qdrant startup checks and closes
  clients on SIGTERM. Keep it under a Linux supervisor with a termination grace
  period longer than the longest expected in-flight job. Stale-job recovery
  remains a separate release blocker.
- Keep Cloudflare `observability.enabled` on. Scrub personal/document content
  and tokens before sending telemetry to an external OTLP destination.
- Provision backups and demonstrate restore and retention deletion before
  accepting production data.
