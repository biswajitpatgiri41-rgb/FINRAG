# FINRAG Environment and Secret Configuration

## Environment separation

| Environment       | Runtime                                                                | Data and credentials                                                                                                                                                                          |
| ----------------- | ---------------------------------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Local development | Native Next.js/FastAPI and the local-only Compose infrastructure       | `.env` is ignored by Git; use local PostgreSQL, Qdrant, and local file storage. Development cookies may be insecure only on loopback. Never load staging or production credentials.           |
| Staging           | `finrag-web-staging` and `finrag-api-staging` Workers/Containers       | Dedicated staging PostgreSQL, private R2 bucket, Qdrant endpoint, OAuth registration, NVIDIA key/quota, SMTP identity, and telemetry destination. Use synthetic or authorized test documents. |
| Production        | `finrag-web-production` and `finrag-api-production` Workers/Containers | Independent production resources and least-privilege credentials. Production secrets are entered only after staging acceptance and approval.                                                  |

Staging uses `workers.dev` by default so it can be deployed without assuming
ownership of a DNS zone. Production disables `workers.dev` access and requires
approved custom-domain routes to be attached before deployment. Set the
frontend API URL at build time for the matching environment. Do not deploy
production builds with the staging API URL.

## Cloudflare secrets

Create a separate secret in each Worker environment using Wrangler's interactive
prompt. Do not pass secret values as command-line arguments or store them in
files:

```powershell
pnpm exec wrangler secret put DATABASE_URL --config wrangler.jsonc --env staging
pnpm exec wrangler secret put AUTH_TOKEN_PEPPER --config wrangler.jsonc --env staging
```

Repeat for production only after production resources and approval exist. The
Cloudflare API gateway passes the following allow-listed settings into the
FastAPI Container:

### Required for API readiness and persistence

- `DATABASE_URL` — PostgreSQL URL accepted by the shared asyncpg database layer;
  remote connections require certificate and hostname verification.
- `AUTH_TOKEN_PEPPER` — unique random value of at least 32 bytes.
- `R2_ACCOUNT_ID`, `R2_BUCKET_NAME`, `R2_ACCESS_KEY_ID`,
  `R2_SECRET_ACCESS_KEY` — R2 S3-compatible endpoint and bucket-scoped key.
- `FINRAG_DOCUMENT_STORAGE_BACKEND=r2` — set in the corresponding Worker
  environment configuration.

### Required for research and model-backed inference

- `QDRANT_URL`, `QDRANT_API_KEY`, and `QDRANT_COLLECTION`.
- `FINRAG_EMBEDDING_PROVIDER` and `FINRAG_EMBEDDING_MODEL`; if using NVIDIA
  embeddings, also configure `NVIDIA_API_KEY` and `NVIDIA_EMBEDDING_MODEL`.
- `NVIDIA_PRIMARY_API_KEY` and `NVIDIA_PRIMARY_MODEL` for chat inference. The
  primary key/model must be configured together. Secondary credentials are
  separate and optional; no model failover is implied.
- Configure timeout, pool, batch, upload, and quota settings deliberately for
  the target resource size. Do not rely on local model defaults without a
  Container memory/cold-start test.

### Optional service credentials

- `SMTP_HOST`, `SMTP_PORT`, `SMTP_USERNAME`, `SMTP_PASSWORD`,
  `SMTP_FROM_EMAIL`.
- MCP OAuth settings must be configured as a complete issuer/resource/
  introspection/client tuple; only the client secret is secret material.
- `OTEL_EXPORTER_OTLP_ENDPOINT` and the exporter credential, if the destination
  requires authentication.

The above variables are names and setup requirements, not a complete set of
values. Set non-secret values in the Worker environment's `vars` or through the
Cloudflare dashboard. Store all credentials in Cloudflare secrets. Review
`services/api/cloudflare/worker.ts` before adding a new Container setting: the
gateway deliberately forwards only an explicit allow-list.

## Frontend build-time variable

`NEXT_PUBLIC_FINRAG_API_URL` is compiled into browser JavaScript by Next.js.
Set it to the API base URL before the OpenNext build. It must be an HTTPS URL
for staging/production and must not contain credentials or private paths. The
deployment script requires this value explicitly. Do not place API keys or
other secrets in any `NEXT_PUBLIC_*` variable.

## R2 setup

Create one private bucket per environment, for example:

```powershell
pnpm exec wrangler r2 bucket create finrag-staging-documents
pnpm exec wrangler r2 bucket create finrag-production-documents
```

Use the actual account identifier, apply the organization's retention/lifecycle
policy, and create separate S3 API credentials scoped to the corresponding
bucket. Do not enable public bucket access. Run an authorized upload, checksum,
download, cross-tenant denial, retention deletion, and outage test in staging.

## Queues, PostgreSQL and migrations

No Queue resources are bound to these Workers because the existing job source
of truth is the transactional PostgreSQL processing-job table and no outbox
protocol exists. Do not create a queue and claim it is consuming FINRAG jobs.
See [Cloudflare architecture](./CLOUDFLARE_ARCHITECTURE.md).

The Python Container currently uses direct PostgreSQL connectivity, not a
Hyperdrive binding. Run migrations from a controlled Linux/Windows operator
environment that has authorized TLS connectivity to the staging database:

```powershell
$env:FINRAG_ENV = "staging"
# Supply DATABASE_URL through the approved secret injection mechanism.
.\scripts\cloudflare\migrate.ps1 -Environment staging
```

Never paste a production connection string into chat, a committed file, shell
history, or a build log. Confirm the current Alembic revision before and after
the migration. Do not automatically downgrade schema on application rollback.
