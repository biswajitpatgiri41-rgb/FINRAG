# FINRAG Free Cloudflare Security Report

## Security review

- No high-confidence vulnerabilities were found in the reviewed Cloudflare migration changes.
- Passwords use PBKDF2-SHA256 with 100,000 iterations, random 16-byte salts, and constant-time digest comparison. This is a runtime-compatible fallback, not the existing Argon2id implementation used by the local CPython app.
- Sessions use opaque UUID cookies, server-side expiry/revocation, Secure/SameSite=None cookies, and D1-backed CSRF digest validation.
- Tenant access is rechecked in workspace, document, chunk, report, and conversation operations.
- The API is request-size limited to 1 MiB JSON bodies.
- Final GitHub CI passed web and Python jobs, including dependency audit.
- Browser document originals are device-local only; no R2 or public object URL is used.
- Worker logs contain error classes/codes and route metadata, not passwords, credentials, document text, or AI prompts.

## Dependency findings

| Component                    | Result                                                                                         |
| ---------------------------- | ---------------------------------------------------------------------------------------------- |
| Node production dependencies | `pnpm audit --prod`: no known vulnerabilities                                                  |
| Python dependencies          | `pip-audit`: no known vulnerabilities                                                          |
| RAGAS/langchain-community    | Removed from the default lock graph                                                            |
| ReportLab/Pillow             | ReportLab and Pillow removed from the active dependency graph; PDF export uses a stdlib writer |

## Remaining security gates

- Live CORS and third-party cookie behavior on the final frontend URL.
- Real browser file parsing and XSS-safe document text rendering.
- MCP OAuth and external client authorization.
- R2 and long-term retention are not deployed.
