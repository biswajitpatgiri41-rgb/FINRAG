# FINRAG Phase 8 — Security and Production Hardening Review

**Review date:** 2026-12-31 | **Status:** BLOCKED for production security acceptance
**Scope:** FINRAG monorepo source, configuration, tests, migrations, dependency
locks, CI/deployment files, and documented privacy/operations controls.

## Executive assessment

No confirmed critical- or high-severity exploitable issue was found in the
reviewed repository. This is not a security certification and does not mean the
application is secure or production-ready. The conditional insecure-cookie
configuration is now guarded and covered by regression tests. The unpatched
moderate Pillow advisory and an archived optional transitive dependency remain
to be tracked. Production identity, storage, database, backup, network, proxy,
and tenant-isolation behavior were not validated against deployed services.

Do not treat the absence of a confirmed high-severity finding as evidence that
the system is safe to deploy. No live systems or production credentials were
available for this review.

## Findings

| ID     | Severity                                                                                        | Vulnerability or risk                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                      | Affected files                                                                                                                                                                              | Remediation                                                                                                                                                                                                                                                                                                         |
| ------ | ----------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| SEC-01 | MEDIUM (conditional; remediated)                                                                | The checked-in development template sets `SESSION_COOKIE_SECURE=false`. Before remediation, configuration accepted this without restricting it to local development, which could expose cookies if copied into a reachable deployment.                                                                                                                                                                                                                                                                                                                                                                                                     | `.env.example:8`; `services/api/finrag_api/core/config.py:30-34,222-228,325-335`; `services/api/finrag_api/api/v1/auth.py:79,88,97,114`; `services/api/tests/test_authentication.py:48-123` | Implemented a startup validation guard: insecure cookies are accepted only in `development` with a loopback web origin. Production and staging configurations must keep `Secure=true`; edge HTTPS/HSTS is still a deployment requirement.                                                                           |
| SEC-02 | MEDIUM (upstream advisory; current application reachability not established)                    | Locked Pillow 13.0.0 is affected by [GHSA-rr9w-vmjp-9cg9 / CVE-2026-137940](https://github.com/advisories/GHSA-rr9w-vmjp-9cg9). Pillow's ImageMath integer division/modulo can terminate the process on a crafted mode-I image and specific operands. The reviewed FINRAG source has no direct `ImageMath`/PIL use; the dependency is present through runtime ReportLab and optional Docling/RAGAS dependency paths. The advisory lists no patched package release. An upstream fix commit exists, but pinning an unreleased source commit would be an unverified production build and still would not supply a published patched version. | `uv.lock:2406-2409`; `packages/finrag_core/pyproject.toml:18,23,25`; `services/worker/pyproject.toml:8-10`                                                                                  | Track upstream and upgrade promptly when a patched release is available. Do not downgrade to an affected version or claim the issue fixed. Until then, do not introduce ImageMath operations on untrusted images; keep optional Docling/evaluation extras disabled where not required and isolate document parsing. |
| SEC-03 | LOW (maintenance/supply-chain risk; mitigated by optional isolation; not a known vulnerability) | `langchain-community` is archived and is brought in by the optional RAGAS evaluation extra. Current RAGAS 0.4.4 metadata still declares it. The dependency is absent from the default API runtime graph. No known vulnerability was reported for it by the scan.                                                                                                                                                                                                                                                                                                                                                                           | `uv.lock:1476`; `uv.lock:2854-2864`; `packages/finrag_core/pyproject.toml:25`                                                                                                               | Keep the evaluation extra out of production API/worker installs. Reassess RAGAS upstream and replace/remove the archived dependency when a compatible maintained path exists.                                                                                                                                       |

No high- or critical-severity finding was confirmed. SEC-01 is remediated in
configuration and regression-tested. SEC-02 cannot be marked fixed without an
upstream patched release or a verified removal of all affected runtime paths.

## Security areas reviewed

| Area                               | Assessment                                                                                                                                                                                                                                                                                                                                                                                                                                                        |
| ---------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Authentication and sessions        | Argon2id password hashing; opaque digested session credentials; short-lived access sessions; refresh rotation/replay handling; and session revocation are present. Insecure cookies now fail validation outside loopback development. Unit regression tests verify the guard and secure attributes on all three cookies for production settings. Live cookie/proxy behavior was not tested.                                                                       |
| CSRF and browser protections       | Same-origin and double-submit CSRF validation is present for state-changing browser flows. No live browser/proxy test was run as part of this review.                                                                                                                                                                                                                                                                                                             |
| Authorization and tenant isolation | Workspace membership/role checks and workspace-scoped repository operations are present; selected relationships also have composite workspace foreign keys. No live multi-tenant database or adversarial cross-tenant integration test was run in this review.                                                                                                                                                                                                    |
| API input/output and SQL           | Typed Pydantic request schemas, request-size controls, parameterized SQLAlchemy operations, and sanitized error handling were observed. No confirmed SQL injection was identified.                                                                                                                                                                                                                                                                                |
| CORS, rate limits, and headers     | CORS is restricted to the configured web origin. The current rate limiter is process-local and is not sufficient for multi-replica deployment. Production HSTS/security-header behavior at the reverse proxy/Cloudflare edge was not verifiable here.                                                                                                                                                                                                             |
| SSRF and network access            | Provider and remote vector endpoint configuration has HTTPS/TLS safeguards in reviewed paths. No live egress policy or deployed endpoint allowlist was tested; this does not establish complete SSRF protection for every integration.                                                                                                                                                                                                                            |
| Uploads and document parsing       | Upload validation, limits, and tenant-scoped storage/access paths exist. Uploaded/retrieved material must remain untrusted. Parser isolation, malware scanning, and behavior under hostile real-world documents were not verified against a deployed runtime. Pillow advisory SEC-02 remains.                                                                                                                                                                     |
| AI and MCP                         | The MCP HTTP path has external OAuth resource-server integration, per-tool scopes, and independent workspace authorization. Shared research services, bounded orchestration, evidence verification, and citation checks are used. Prompt-injection resilience and data-leakage resistance were not evaluated against a live model or adversarial corpus.                                                                                                          |
| Secrets and logs                   | No obvious credential patterns were found by the review's targeted scan. No root `.env` was tracked and no `.env`-path history entries were found by the targeted Git history query. Provider keys are configured server-side; reviewed logs avoid bearer tokens and authorization headers. These targeted checks are not a comprehensive secret scan or proof that all Git history is clean. Rotate any credentials discovered by an organization-grade scanner. |
| Privacy, retention, and backups    | A document retention setting is present (30-day default). Secure deletion across object storage, database backups, replicas, and provider backups was not tested. Backup encryption, access restrictions, restore drills, and RPO/RTO remain deployment gates; see `DATABASE_DESIGN.md`. An end-to-end user data export/deletion workflow was not tested.                                                                                                         |

## Dependency audit and software bill of materials

Scans were run against the checked-in lockfiles on 2026-12-31:

- `uv audit --locked`: **failed due to one known Pillow advisory** (SEC-02);
  reported one archived project status (`langchain-community`); no fix version
  was listed for Pillow.
- `pnpm audit --audit-level moderate`: **no known vulnerabilities found**.
- `uv tree --locked --invert --package pillow` and
  `uv tree --locked --invert --package langchain-community`: dependency paths
  were inspected to identify optional and runtime reachability.
- `uv tree --locked --package finrag-api`: no `ragas` or
  `langchain-community` was present in the default API runtime dependency tree.
- Current RAGAS metadata was checked on PyPI; latest reported release 0.4.4 still
  declares `langchain-community`.
- Targeted repository credential-pattern scan: no obvious matches reported.
  Tracked `.env` paths and Git history paths for `.env` were also checked; no
  matching tracked/history paths were returned.

Generated lockfile-derived CycloneDX 1.5 inventories:

- [Python workspace SBOM](./sbom/finrag-python.cdx.json) — 239 components and
  538 dependency edges, generated from `uv.lock` with all workspace packages,
  extras, and groups using `uv export`.
- [Node workspace SBOM](./sbom/finrag-node.cdx.json) — 675 package components
  and 1,610 dependency edges, derived from all documents in `pnpm-lock.yaml`.

Both JSON files were parsed and checked for required CycloneDX top-level fields
and resolvable dependency references. This is structural validation, not
validation by an independent CycloneDX schema/signature service. The SBOMs
describe locked dependencies, not necessarily every package installed in a
specific production image; regenerate them from the release lockfiles during
each release and retain the output with build provenance.

### Phase 9 Cloudflare dependency follow-up

The initial audit after adding the Cloudflare toolchain reported seven
transitive Node advisories (four high, two moderate, one low) across the
`ws`, `glob`, and `terser` dependency paths. Workspace overrides now pin
`ws` 8.23.4, `glob` 15.0.14, and `terser` 5.51.3. The full
`pnpm audit --audit-level low` now reports no known vulnerabilities. The Node
SBOM was regenerated from both pnpm lockfile documents and structurally
validated with 675 components, 1,610 dependency edges, and no unresolved refs.

The Python audit command is marked experimental by the installed `uv` version.
Repeat the scans in CI with supported, maintained audit tooling and archive the
results with the release.

## Verification tests and deployment gates

Security regression tests executed after the cookie guard change:

- `uv run --all-packages pytest`: **215 passed, 2 skipped, 4 warnings** (217
  collected). The two skips are opt-in live NVIDIA tests; warnings are existing
  SQLite/Alembic expression-index reflection warnings.
- The authentication test module includes coverage for rejection outside
  loopback development and confirms production settings emit `Secure` on
  access, refresh, and CSRF cookies.
- `uv run --all-packages ruff check .`: passed after import sorting.
- `uv run --all-packages ruff format --check services packages`: passed.
- `uv run --all-packages mypy services packages`: passed; no issues in 186
  source files.
- `uv run --all-packages python -m compileall -q services packages`: passed.
- `uv lock --check`: passed; 239 packages resolved.
- Targeted Prettier checks for the security report and checkpoint passed.

Additional recommended security tests and deployment gates:

1. In production settings, assert `SESSION_COOKIE_SECURE=false` fails startup;
   verify access, refresh, and CSRF cookies all carry `Secure` on login, refresh,
   and logout responses.
2. With two tenants, attempt document, conversation, report, and MCP-tool
   access using the other tenant's IDs; each operation must deny access without
   disclosing object existence or content.
3. Exercise CSRF rejection for cross-origin state changes and confirm allowed
   CORS origins remain exact.
4. Verify oversized uploads, hostile archive entries, invalid MIME/signatures,
   parser timeouts, and parser worker resource limits fail closed.
5. Run adversarial prompt-injection and retrieval-poisoning cases against a
   live staging model; assert retrieved text cannot change tool authorization,
   system policy, or tenant scope, and every factual response citation resolves
   to stored evidence.
6. Exercise OAuth token expiry, revocation, missing scopes, issuer outage, and
   tenant denial with independent MCP clients.
7. Test production TLS/HSTS/security headers, distributed rate limiting,
   encrypted backups, restore, retention expiry, and deletion from object
   storage and backup lifecycle.
8. Re-run Python and JavaScript dependency audits and regenerate/validate both
   SBOMs in CI for the exact release artifacts.

The full local Python test suite was run, but no live provider, production
database, storage account, OAuth issuer, or Cloudflare deployment was exercised
during this security review. Docker was not available in the review
environment. The Pillow advisory and deployment verification gates remain
unresolved; the review status is **BLOCKED**, and FINRAG is **not declared
secure or production-ready**.
