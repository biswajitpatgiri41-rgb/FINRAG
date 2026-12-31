# FINRAG Final Security Audit — Phase 10

**Audit date:** 2026-12-31

**Repository commit:** `78faa58`

**Decision:** **NOT READY FOR PRODUCTION**

## Scope and limitations

This final release review collates current automated dependency-audit results,
security-focused unit tests, the Phase 8 source review, the current production
blocker inventory, and the Phase 10 local environment checks. It is not a
penetration test, a comprehensive source-level audit, a secret-scanning
certification, or an audit of deployed infrastructure. No production secrets
were read and no live security probes were sent to an external service.

## Findings

| ID     | Severity                                                           | Finding                                                                                                                                                                                                                                                    | Affected component                                                                                               | Evidence and action                                                                                                                                                                                                                                                                                                                                                                                                             |
| ------ | ------------------------------------------------------------------ | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| SEC-01 | **MEDIUM — unresolved upstream advisory**                          | Pillow 13.0.0 is affected by GHSA-rr9w-vmjp-9cg9 / CVE-2026-137940; crafted ImageMath integer division/modulo can terminate a process under the advisory's stated conditions.                                                                              | `uv.lock`; Pillow dependency paths in `packages/finrag_core/pyproject.toml` and `services/worker/pyproject.toml` | `uv audit --locked` fails. The current GitHub advisory still has `first_patched_version: null`. The upstream fix is merged as PR 10641 but assigned to the unreleased 13.1.0 milestone; PyPI returns 404 for 13.0.1 and 13.1.0. Do not pin an unverified source commit or claim remediated. Keep parsing isolated, avoid ImageMath on untrusted input, and upgrade/test when a published fixed release exists.                  |
| SEC-02 | **LOW — maintenance risk, not a known vulnerability**              | `langchain-community` is archived and remains a transitive dependency of the optional RAGAS evaluation extra.                                                                                                                                              | `uv.lock`; `packages/finrag_core/pyproject.toml` optional `evaluation` extra                                     | `uv audit --locked` reports an adverse project status, not a vulnerability. `uv tree --locked --invert --package langchain-community` traces it through RAGAS and the optional evaluation extra; the default API runtime does not include that extra. Removing RAGAS would remove the optional RAGAS evaluation capability, so retain it isolated and evaluate a compatible maintained replacement before changing the feature. |
| SEC-03 | **Release blocker — control not verified**                         | Production tenant isolation, rate limiting across replicas, proxy trust, HTTPS/HSTS, backup protection, secure deletion, and restore behavior have not been verified against deployed services.                                                            | API, Worker/Durable Object gateway, PostgreSQL, R2, Qdrant, Cloudflare account configuration                     | No staging services were available and local ports for API, PostgreSQL, Qdrant, and Redis were closed. Implement/configure and test the controls in staging before production. This is an unverified-control finding, not a confirmed exploit.                                                                                                                                                                                  |
| SEC-04 | **Release blocker — MCP authorization not interoperably verified** | OAuth resource-server introspection and workspace/scope checks have local tests, but no live authorization issuer or independent external MCP clients were exercised. Client registration, consent, and token issuance are delegated to the chosen issuer. | `services/mcp/finrag_mcp/auth.py`, `services/mcp/finrag_mcp/server.py`, API startup and Cloudflare routing       | Mocked introspection tests pass within the unit suite. Configure a standards-compliant issuer and verify discovery, scoped calls, expiry/revocation, issuer outage, and workspace denial with two independent clients.                                                                                                                                                                                                          |
| SEC-05 | **Release blocker — supply-chain/secret assurance incomplete**     | No new full Git-history secret scan, production image SBOM scan, or independent SBOM signature/schema certification was performed for this release.                                                                                                        | Git history, release images, dependency SBOMs                                                                    | The current Node audit reports no known vulnerabilities and the lockfile-derived Node SBOM has 675 components/1,610 edges with no unresolved refs. Python audit still fails on SEC-01. Run organization-approved secret, image, and SBOM validation in release CI.                                                                                                                                                              |

No critical or high Node dependency advisory was reported by the final
`pnpm audit --audit-level low`. That result does not establish the absence of
source-code, configuration, infrastructure, or unknown vulnerabilities. The
Python audit remains non-passing.

### User-selected remediation follow-up

The request to fix all findings was checked against current upstream release
evidence. There is no published Pillow fix version as of 2026-12-31, and the
upstream patch has not shipped in a Pillow release. No dependency or lockfile
change was made because pinning an unreleased native-extension source build
cannot be validated on the available Windows host and would not establish a
production-safe artifact. The archived `langchain-community` status is not a
known vulnerability; it is isolated to the optional RAGAS evaluation extra,
which was retained rather than silently deleting requested evaluation
functionality. Both findings remain open and keep security acceptance blocked.

## Security test evidence

The executed Python suite passed **216 tests**, skipped **2 opt-in live NVIDIA
tests**, and emitted **4 SQLite/Alembic expression-index reflection warnings**.
Relevant local coverage includes:

- Authentication, cookie configuration, CSRF, session behavior, and error
  redaction in API unit tests.
- Workspace membership denial and report/document authorization tests using
  local SQLite state.
- Citation and numerical-claim verification, prompt-injection pattern checks,
  PII redaction, and workspace-scoped evidence checks.
- MCP OAuth introspection behavior using mocked HTTP responses, including
  invalid/revoked tokens, issuer errors, and scope-related behavior.
- Qdrant and R2 adapter behavior through mocked HTTP transports.

These are component tests. They do not prove PostgreSQL/R2/Qdrant isolation,
hostile-document parser containment, complete SSRF resistance, live OAuth
interoperability, or real model output safety. The session contains no
successful deployed cross-tenant attack/denial test.

## Production control status

| Control                                                    | Status                                                         |
| ---------------------------------------------------------- | -------------------------------------------------------------- |
| Secret values in this report or test output                | **No values read or included**                                 |
| Node dependency audit                                      | **PASS** — no known vulnerabilities at low severity threshold  |
| Python dependency audit                                    | **FAIL** — SEC-01; archived dependency status SEC-02           |
| Authentication and authorization unit coverage             | **PASS locally; deployed verification NOT RUN**                |
| Tenant isolation against PostgreSQL/R2/Qdrant              | **NOT RUN**                                                    |
| File upload/parser abuse and malware scanning              | **NOT RUN against hostile files or production parser runtime** |
| SSRF/egress allowlist verification                         | **NOT RUN**; API Container outbound internet remains enabled   |
| MCP OAuth interoperability and revocation                  | **NOT RUN with a live issuer or external clients**             |
| Distributed rate limiting and edge rules                   | **NOT CONFIGURED/VERIFIED in staging**                         |
| Linux image/dependency scan and production SBOM            | **NOT RUN**                                                    |
| Backup encryption, restore, retention, and deletion drills | **NOT RUN**                                                    |

## Conclusion

Security acceptance is **BLOCKED**. Resolve or formally risk-accept SEC-01
through the organization's security process, configure a production-like
staging environment, and complete the unverified control tests. FINRAG is not
declared secure or production-ready.

See [production blockers](./PRODUCTION_BLOCKERS.md) and the [production test
report](./PRODUCTION_TEST_REPORT.md).
