# FINRAG Security and Release Baseline

## Status

FINRAG is **not production-ready**. The checks below are code-level and local
test evidence; they do not establish deployment security. No production
environment, live database/vector store/provider, SMTP server, OTLP collector,
or end-to-end research request was available for validation.

## Implemented controls

- Passwords use Argon2id. Opaque auth/session/reset credentials are stored as
  keyed digests, refresh tokens rotate, and session revocation is checked.
- Authenticated API operations check workspace membership and role in shared
  services/repositories. Document and conversation isolation are covered by
  tests. PostgreSQL RLS and per-tenant DB identities are not configured.
- Browser sessions use HttpOnly cookies and CSRF/origin checks. Secure cookies
  are required outside the explicitly local-development template.
- Upload routes validate size, declared MIME and file signatures, use
  workspace quotas/checksums/idempotency and store originals privately. Worker
  parsers process untrusted files; parser CPU/memory isolation at the OS or
  container level has not been validated.
- Retrieved passages are treated as untrusted evidence. Injection and PII
  detections are heuristic controls, not comprehensive classifiers.
- NVIDIA and Qdrant URL settings are server-side configuration, require HTTPS
  for NVIDIA provider settings, and are not user-editable through the API.
  Production egress policy/DNS rebinding protections are still required.
- Structured logs use allowlisted fields and redaction. Tests check credential
  and email redaction. Metrics omit document/prompt content, credentials and
  tenant IDs.
- MCP requests require a revocable FINRAG session and check workspace roles.
  This is not OAuth: client registration, consent, protected-resource
  metadata and scoped OAuth credentials are absent.
- Local Compose image references are versioned and pinned to reviewed OCI
  digests; CI actions are pinned to verified full commit SHAs.

## Dependency audit (2026-12-30)

- `pnpm audit --audit-level moderate`: **passed after remediation**. The
  earlier findings were 4 critical, 19 high, and 20 moderate. Next.js was
  upgraded to 15.5.29, pnpm to 12.10.0, and PostCSS/sharp are overridden to
  8.5.35/0.35.6. The patched graph reports no known advisories.
- Full `uv audit --locked`: **blocked** by the upstream Pillow advisory
  `GHSA-rr9w-vmjp-9cg9` / `CVE-2026-137940` for Pillow 13.0.0. At audit time
  PyPI still published 13.0.0 and the advisory reported no fixed version.
  Pillow is pulled by the optional Docling and RAGAS extras. It concerns
  `ImageMath` integer division/modulo causing a hardware exception; this
  project does not directly invoke `ImageMath`, but the dependency remains in
  the workspace lock and must be resolved or risk-accepted before release.
- `uv audit` also reported `langchain-community` as archived in the full
  optional dependency graph. This is a maintenance/adverse-status concern
  associated with the RAGAS evaluation extra, not evidence that the module is
  reachable in the default API runtime. Reassess the evaluator dependency
  before enabling it in production.
- The Python audit gate is in CI and currently fails closed on the unresolved
  finding. Do not waive it silently.

## Security-review findings and remediation

| #   | Severity  | Finding                                                          | Remediation                                                                  |
| --- | --------- | ---------------------------------------------------------------- | ---------------------------------------------------------------------------- |
| 1   | 🟡 MEDIUM | PostgreSQL, Qdrant (`latest`) and Redis used mutable image tags. | Compose now pins explicit versions and verified image digests.               |
| 2   | 🟡 MEDIUM | GitHub Actions used mutable major-version tags.                  | CI now pins verified release commit SHAs and requests only `contents: read`. |

These are source/configuration findings, not a penetration test. The internal
security reviewer reported no additional code findings in its inspected
scope; the whole product has not been penetration-tested.

## Operational requirements before production

1. Resolve the Pillow advisory and reassess archived RAGAS dependencies.
2. Provide managed secret storage, production-only credentials, HTTPS,
   trusted proxy configuration, and restricted outbound network policy.
3. Use least-privilege PostgreSQL roles, managed backups, restore drills,
   migration rehearsals, and verified failover.
4. Replace process-local API rate limiting with a distributed limiter for
   multi-replica deployments; define abuse limits for login, uploads and MCP.
5. Add an audit sink/retention policy and validate PII, document retention and
   deletion across originals, vectors, logs and backups.
6. Implement and test production research API composition, OAuth/MCP client
   onboarding if needed, streaming cancellation, and end-to-end document-to-
   cited-answer workflows.
7. Deploy, exercise live service failure recovery, load test, and review
   container/network/observability configuration.
