# FINRAG Deployment Runbook

**Current release state:** **DO NOT DEPLOY TO PRODUCTION**

**Target:** Cloudflare Workers/OpenNext frontend and API Worker/Container

**Environment separation:** Local, staging, and production must use distinct
credentials and data resources.

This runbook is an operator procedure, not evidence that a deployment has
passed. The Phase 10 release decision is **NOT READY**. Keep production
unavailable until the [release checklist](./PRODUCTION_RELEASE_CHECKLIST.md)
is approved.

## 1. Preconditions

Before any staging deployment:

- Use an authorized Linux Docker-compatible runner with Node.js 24, pnpm 12,
  Python 3.13, and `uv`.
- Use a Cloudflare account/plan with Containers enabled and a narrowly scoped
  deploy token. Do not put tokens in command-line arguments, committed files,
  build args, or logs.
- Provision isolated staging PostgreSQL, private R2, Qdrant, OAuth issuer,
  NVIDIA credentials/model entitlement, SMTP, and telemetry resources as
  required by the chosen acceptance scope.
- Select verified HTTPS web/API domains. Production Workers have
  `workers_dev` disabled and require operator-configured custom-domain routes.
- Supply an authorized real annual report and a test identity/workspace.
- Resolve or obtain documented security-risk acceptance for the Pillow advisory.
- Confirm resource sizing, network allowlists, backups, retention, monitoring,
  rate limits, and rollback contacts.

Do not use production credentials in local development or staging.

## 2. Verify the source and local gates

Run from the repository root:

```powershell
uv lock --check
uv run --all-packages pytest
uv run --all-packages ruff check .
uv run --all-packages ruff format --check services packages
uv run --all-packages mypy services packages
uv run --all-packages python -m compileall -q services packages
uv audit --locked
pnpm install --frozen-lockfile
pnpm --filter @finrag/web lint
pnpm --filter @finrag/web typecheck
pnpm cloudflare:typecheck
pnpm audit --audit-level low
```

`uv audit --locked` currently fails due to the Pillow advisory and reports the
archived optional `langchain-community` project status. Do not skip or suppress
that result; follow the organization's exception/remediation process. The
latest Windows OpenNext build failed during symlink creation. Build and preview
on the supported Linux runner before deployment.

## 3. Provision secrets and environment configuration

Review [Cloudflare environment configuration](./CLOUDFLARE_ENVIRONMENTS.md)
and [architecture decisions](./CLOUDFLARE_ARCHITECTURE.md). Configure
environment-specific values through Cloudflare secrets and approved secret
injection for the migration runner. Required API secret names include
`DATABASE_URL`, `AUTH_TOKEN_PEPPER`, R2 credentials, Qdrant credentials, and
the explicitly selected model/embedding credentials.

Set exact origins, staging/production names, and storage backend in the
environment-specific Wrangler configuration. Production must use secure
cookies, private R2, verified PostgreSQL TLS, and the approved custom domains.
Keep `NEXT_PUBLIC_FINRAG_API_URL` limited to a public HTTPS API URL; never put a
secret in a `NEXT_PUBLIC_*` variable.

Use the Wrangler interactive prompt to set secrets, for example:

```powershell
pnpm exec wrangler secret put DATABASE_URL --config wrangler.jsonc --env staging
pnpm exec wrangler secret put AUTH_TOKEN_PEPPER --config wrangler.jsonc --env staging
```

Do not paste credentials into this runbook, shell history, chat, or CI output.
Repeat with production values only after approval and staging acceptance.

## 4. Apply and verify migrations

From an authorized migration runner, provide the staging database URL through
the approved secret mechanism; do not place it in a committed file.

```powershell
$env:FINRAG_ENV = "staging"
.\scripts\cloudflare\migrate.ps1 -Environment staging
```

Confirm the Alembic revision before and after the migration, inspect the
migration result, and verify PostgreSQL TLS/hostname validation. SQLite
migration tests do not replace a clean PostgreSQL migration, rollback, or
concurrency test.

## 5. Build and deploy staging

Build and preview both frontend and API image on Linux. Configure verified
staging HTTPS origins; the checked-in `.example.invalid` values are deliberate
placeholders and the deployment script rejects them.

```powershell
$env:NEXT_PUBLIC_FINRAG_API_URL = "https://<staging-api-host>"
pnpm --filter @finrag/web run cf:build
pnpm --filter @finrag/web run cf:preview
```

After migrations are applied and independently verified, deploy:

```powershell
.\scripts\cloudflare\deploy.ps1 `
  -Environment staging `
  -ApiUrl "https://<staging-api-host>" `
  -MigrationsApplied
```

The script checks Wrangler authentication, builds the frontend before deploying
the API Worker/Container and then the frontend Worker. It does not provision
infrastructure, create domains, set secrets, or run migrations.

## 6. Run staging acceptance

The basic URL smoke check is:

```powershell
.\scripts\cloudflare\verify-staging.ps1 `
  -WebUrl "https://<staging-web-host>" `
  -ApiUrl "https://<staging-api-host>"
```

This checks web HTTP 200 and API `/health` and `/ready` only. It does not prove
authentication, inference, document processing, tenant isolation, MCP
authorization, or report export.

Complete the entire 20-step workflow and all security, recovery, AI-quality,
performance, monitoring, backup/restore, and rollback gates in the
[production test report](./PRODUCTION_TEST_REPORT.md) and
[release checklist](./PRODUCTION_RELEASE_CHECKLIST.md). Attach timestamps,
resource versions, correlation IDs with secrets/private content removed, and
test artifacts to the release record. Never substitute synthetic documents or
mock services for a required live acceptance test.

## 7. Production promotion

Production promotion is currently prohibited. Only after every blocking item
is closed or explicitly approved by the authorized risk owner:

1. Verify signed build artifacts, exact commit, dependency audits, and SBOMs.
2. Verify production schema compatibility and backward-compatible rollout.
3. Configure and verify production custom-domain routes; production
   `workers.dev` access is disabled.
4. Apply production migration through the controlled migration process.
5. Deploy with explicit approval:

   ```powershell
   .\scripts\cloudflare\deploy.ps1 `
     -Environment production `
     -ApiUrl "https://<production-api-host>" `
     -MigrationsApplied `
     -ConfirmProduction
   ```

6. Run the approved production smoke tests and monitor alerts, error rates,
   model inference, worker backlog, cost, and security events.
7. Stop promotion and invoke rollback if a release gate fails.

## 8. Rollback

Use the version IDs recorded during deployment and follow
[Cloudflare rollback](./CLOUDFLARE_ROLLBACK.md). Roll back frontend/API Workers
independently. Do not automatically downgrade PostgreSQL or delete old
Container images. Verify schema compatibility, routes, secrets, readiness,
login, and an authorized non-destructive research request after rollback.
Perform a rollback drill in staging before production.
