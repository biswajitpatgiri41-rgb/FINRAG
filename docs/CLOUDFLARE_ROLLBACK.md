# FINRAG Cloudflare Rollback Guide

## Rollback principles

- Roll back frontend and API Workers independently to known-good version IDs.
- A Cloudflare Worker rollback does **not** roll back bindings, secrets, database
  schema, external R2/Qdrant resources, or queued messages.
- Keep prior Container images available. A Worker version may refer to a
  Container image needed by that version; deleting old images can make rollback
  fail.
- Do not automatically downgrade PostgreSQL. Prefer a forward-only corrective
  migration unless a reviewed, tested reverse migration is safe and data loss is
  ruled out.
- A Durable Object class migration can prevent a rollback across the migration.
  Review the class migration history before choosing a version.

## Procedure

1. Stop promotion and identify the first failing deployment/version, relevant
   Container image, schema revision, and affected environment.
2. Check `/health` and `/ready`, Cloudflare Worker/Container logs, PostgreSQL,
   R2, and Qdrant. Do not copy tokens or connection strings into incident logs.
3. If the schema is backward-compatible, roll back the API Worker and frontend
   to their recorded known-good version IDs:

   ```powershell
   pnpm exec wrangler rollback <API_VERSION_ID> `
     --config wrangler.jsonc --env staging --name finrag-api-staging
   pnpm exec wrangler rollback <WEB_VERSION_ID> `
     --config apps/web/wrangler.jsonc --env staging --name finrag-web-staging
   ```

   Replace the environment and names only after checking the deployment
   inventory. Use production only with the incident lead's approval.

4. Verify the selected versions, Container image availability, Worker bindings,
   secret names, custom-domain routing, `/health`, `/ready`, login, and a
   non-destructive authenticated research request.
5. If the database migration is incompatible, do not roll back into a schema
   the old API cannot read. Follow the tested forward-fix or restore plan.
6. Preserve incident evidence, version IDs, schema revision, logs with
   sensitive fields redacted, recovery time, and follow-up actions.

Cloudflare rolls a selected Worker version to 100% of traffic, but propagation
takes time and already-loaded pages may still request newer static assets.
Containers deploy images and Worker code non-transactionally; inspect the
Container rollout and image state separately after a rollback. Test this
procedure in staging before production.
