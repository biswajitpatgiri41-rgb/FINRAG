# FINRAG Free Cloudflare Rollback Guide

## Frontend rollback

Use the Workers deployments page or Workers Builds history to redeploy the last successful frontend version. CLI fallback:

```powershell
pnpm exec wrangler rollback --config apps/web/wrangler.jsonc
```

## API rollback

Redeploy the last known API version or roll back the Worker:

```powershell
pnpm exec wrangler rollback --config wrangler.jsonc --env production
```

This changes the Worker version only; it does not reverse D1 writes.

## D1 rollback

No destructive database rollback is automatic. Before a release:

1. Export the FINRAG D1 database.
2. Verify the migration in `infra/cloudflare/d1/`.
3. Restore a dated D1 export or D1 Time Travel snapshot as an isolated recovery operation.
4. Reapply the API Worker compatible with that schema.

Do not use PostgreSQL Alembic migrations for D1 rollback.

## Vectorize rollback

Keep the index immutable until a replacement index is verified. If a bad index version is deployed, point `VECTOR_INDEX` to a rebuilt index and keep the previous index until tenant-filter deletion tests pass.

## Cost safeguard

If a Worker, D1, Vectorize, or Workers AI usage alarm appears, disable the affected route, stop builds/deployments, and do not enable paid plans or billing.
