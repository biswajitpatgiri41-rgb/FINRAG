# FINRAG Cloudflare Deployment Architecture

**Status:** Prepared locally; staging deployment and production acceptance are
**BLOCKED / NOT VERIFIED**.

## Proposed topology

```text
Browser
  ├─ HTTPS ─> OpenNext Next.js Worker (frontend/assets)
  └─ HTTPS ─> API Worker gateway
                └─ Durable Object shards ─> Cloudflare Container (FastAPI, CPython 3.13)
                                              ├─ PostgreSQL (direct verified-TLS connection)
                                              ├─ Qdrant (managed HTTPS endpoint)
                                              ├─ R2 (private S3-compatible endpoint)
                                              └─ NVIDIA / SMTP / OAuth / OTLP endpoints

Long-running Linux worker process ─> PostgreSQL jobs + Qdrant + private R2
```

The API Worker forwards the original request and streams the Container response.
Eight request shards distribute ordinary API traffic; `/mcp` is kept on one
shard because the current MCP transport has process-local session state. The
Container starts on demand, receives only an allow-listed set of server-side
environment values, and uses the API `/ready` endpoint before accepting traffic.
This is a staging topology, not a measured production scale configuration.

## Runtime decisions

### Frontend

The existing application is Next.js 15.5.29. The frontend is configured for
Cloudflare Workers with the OpenNext Cloudflare adapter and Wrangler. Cloudflare
currently recommends vinext for new Workers apps, but documents OpenNext as the
maintenance path for existing Next.js apps. OpenNext preserves Next.js instead
of replacing its framework APIs with a beta reimplementation. The compatibility
build and Workers-runtime preview still must pass in Linux CI before release.

The existing standalone Docker build remains available. It is enabled
specifically for the Docker build with `FINRAG_NEXT_STANDALONE=1`; the
Cloudflare OpenNext build uses the adapter output instead.

### Python API and worker

Cloudflare Containers run Linux container images and are the selected candidate
for the CPython/FastAPI API. The API image uses the existing locked Python 3.13
workspace Dockerfile, installs only into a virtual environment, runs as a
non-root user, includes the model-pricing data file, and has `/health` as its
container liveness check. The worker image installs the Tesseract executable and
now handles SIGTERM by finishing the current bounded job and closing clients.
Docling remains an optional extra and is not included in the default worker
image.

Containers do not make a short-lived Worker request suitable for arbitrary
document processing. The current worker remains a separately supervised,
long-running CPython process. Its PostgreSQL job polling is the durable source
of truth. Container memory, CPU, disk, model download size, cold start, maximum
job duration, process restart, and graceful-shutdown behavior need measurements
against real documents and the chosen Cloudflare plan. The API Worker currently
enables outbound internet access for configured provider and data-service
connections; this is not an egress allowlist.

### PostgreSQL and Hyperdrive

PostgreSQL remains the relational system of record. Hyperdrive is a binding used
from Cloudflare Workers; its connection details are not automatically available
to the Python process in a Container. FINRAG's API and worker use SQLAlchemy
with asyncpg, and the shared database layer enforces verified TLS for remote
PostgreSQL DSNs. Therefore this configuration uses a direct, TLS-verified
PostgreSQL connection from the Container and does **not** claim Hyperdrive
integration.

If Hyperdrive is a mandatory requirement, design and test a supported database
access path for the Python service before deployment. Do not copy a Worker
binding or an unverified Hyperdrive connection string into the Container and
call it tested. Validate provider network allowlists, TLS certificate/hostname
verification, pool limits, migrations, failure recovery, and concurrent writes
from the actual staging Container.

### R2 and Qdrant

The existing R2 adapter uses the S3-compatible HTTPS API, checks object size and
SHA-256 metadata, streams downloads, and supports authorized access through the
API. The Container receives a dedicated, bucket-scoped R2 access key through
Worker secrets. Buckets must remain private; do not enable `r2.dev` public
access. Staging and production use different buckets and credentials.

Qdrant remains the initial vector store. Configure a separate managed Qdrant
endpoint and key for each non-local environment. Do not migrate to Vectorize
without a measured retrieval-quality and tenant-isolation evaluation.

### Queues and job delivery

Cloudflare Queues are **not wired into FINRAG yet**. Upload/job creation is
transactional in PostgreSQL, while the current Python worker claims jobs using
database locks. Publishing a Queue message after the database commit can lose
the wake-up; publishing before commit can produce a message for a missing job.
Adding a Queue without a transactional outbox, idempotent consumer, and
acknowledgement/recovery protocol would create a second inconsistent queue.

Keep PostgreSQL polling until that protocol and stale-job lease recovery are
implemented and tested. Cloudflare documents HTTP pull consumers for external
languages/runtimes; this is a candidate for the long-running Python worker, not
an implemented integration. Do not configure production Queue resources until
the producer, consumer, dead-letter policy, replay procedure, and duplicate
delivery behavior have acceptance tests.

## Resource sizing and constraints

The Wrangler API configuration uses the Cloudflare `standard-2` Container
instance (1 vCPU, 6 GiB memory, 12 GB disk) as a starting point and caps the
Container application at 10 instances. Cloudflare documents larger and custom
instance types and account-specific limits. These values are not a capacity
claim. Benchmark API startup, local embedding/reranking memory, upload sizes,
OCR, and concurrent requests before production sizing.

The configured upload limit is 50 MiB, below the documented default 100 MiB
outbound HTTP body limit for Container-to-external-service requests. Verify
actual multipart behavior and limits against the selected account and R2
transfer path. Container disks are not durable document storage.

## Security boundaries

- Keep all API credentials in environment-specific Cloudflare Worker secrets.
  The gateway forwards a fixed allow-list to the API Container at startup; it
  never returns or logs secret values.
- Keep `DATABASE_URL`, `AUTH_TOKEN_PEPPER`, NVIDIA keys, Qdrant credentials,
  R2 keys, SMTP password, OAuth client secret, and telemetry credentials
  server-side. Never put them in `vars`, `NEXT_PUBLIC_*`, Docker build args,
  source maps, logs, or the checked-in `.env.example`.
- Set `SESSION_COOKIE_SECURE=true` in staging and production. Configure exact
  `FINRAG_WEB_ORIGIN` and `FINRAG_PUBLIC_WEB_URL`; use HTTPS.
- Use separate staging/production Workers, databases, buckets, Qdrant
  collections/instances, OAuth registrations, and secrets. Never copy
  production credentials into local development.
- Bind custom domains only after the owner has selected and verified the DNS
  zone. Keep the web and API hosts under a compatible same-site domain for
  cookie-backed browser authentication; configure exact CORS origins.
- `wrangler.jsonc` enables Worker observability. Configure OTLP separately if
  required. Do not attach bearer tokens, prompts containing private data, or
  provider keys to logs or traces.
- Add Cloudflare edge rate limits for authentication, upload, research, and
  MCP traffic. The application's current API limiter is process-local and is
  not a substitute for shared multi-instance enforcement.

## Verified and unverified

Verified locally: Wrangler 4.177.0 accepts the API Worker configuration and
generates its runtime types; the OpenNext and Wrangler dependencies are locked;
the Worker source type-check is configured; the SIGTERM regression test passes.

Not verified: Linux/Docker image builds, OpenNext build or preview (the Windows
build failed while Next.js tried to create standalone-output symlinks), Worker
or Container deployment, real Cloudflare secrets/bindings, Hyperdrive, Queue
delivery, managed PostgreSQL/R2/Qdrant connectivity, live NVIDIA inference,
custom domains/TLS, tenant isolation against deployed services, rollback, and
end-to-end staging acceptance. The Windows host has no Docker CLI; the installed
WSL distribution could not start because its virtual disk path was missing.
