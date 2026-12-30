# Authentication and Workspace Access

The API owns authentication, sessions, invitations, and workspace authorization.
Reusable password/session and workspace policy services live in
`packages/finrag_core/src/finrag_core/authentication`; FastAPI routes are adapters
in `services/api/finrag_api/api/v1/auth.py`.

## Required configuration

- `AUTH_TOKEN_PEPPER`: unique random secret with at least 32 UTF-8 bytes. Share the
  same value across API instances. Rotating it invalidates existing sessions,
  password-reset links, and login-throttle keys.
- `SESSION_COOKIE_SECURE=true` in deployed environments. The example sets it to
  `false` only for local HTTP development.
- `FINRAG_WEB_ORIGIN`: exact browser origin permitted by credentialed CORS and
  same-origin checks.
- SMTP `SMTP_HOST`, `SMTP_FROM_EMAIL`, and optionally both `SMTP_USERNAME` and
  `SMTP_PASSWORD`: STARTTLS delivery for password resets and workspace invites.
  Reset and invitation requests return HTTP 503 when delivery is not configured
  or fails; no token is returned by the API.
- `FINRAG_PUBLIC_WEB_URL`: public dashboard base URL used in email links.

The `.env.example` contains placeholders only. Do not commit populated secrets.

## Session and request protections

Passwords use Argon2id. Access and refresh tokens are random opaque values;
only peppered HMAC digests are persisted. Access cookies are HttpOnly and short
lived; refresh cookies are HttpOnly, path-scoped, and rotated on use. Reuse of a
previous refresh token revokes the session. A readable CSRF cookie is paired
with `X-CSRF-Token` and a validated `Origin` on state-changing authenticated
requests. Credentialed CORS is restricted to the configured web origin.

Registration responses are deliberately uniform for new and existing email
addresses. Login failures use a generic response and persistent email/IP
throttles. Request-validation responses omit submitted input values so malformed
passwords and other credentials are not reflected to clients.

## Workspace roles and endpoints

Built-in `OWNER`, `ADMIN`, `RESEARCHER`, and `VIEWER` roles and their permission
records are seeded by the authentication migration. Workspace paths identify a
requested resource only; each operation rechecks the authenticated active user,
workspace, membership, and role in the shared service layer.

The `/api/v1/auth` router provides registration/login/logout/refresh, current
identity, session listing/revocation, password-reset request/application,
workspace creation/listing, member listing and role changes, invitation issue,
acceptance, and revocation. Password reset and invitation tokens are delivered
only by email, placed in URL fragments to keep them out of HTTP request logs, and
not included in API response bodies.

## Migration and validation

Apply schema changes with:

```powershell
uv run --package finrag-api alembic -c services/api/alembic.ini upgrade head
```

Authentication tests use disposable SQLite databases for service behavior,
migration upgrade, cookie/CSRF handling, and workspace isolation. SQLite tests
do not certify PostgreSQL locking behavior or production SMTP delivery; those
integrations still require deployment-environment verification.
The authentication migration downgrade removes its added tables/index but keeps
built-in role and permission reference rows so existing workspace memberships
remain valid.
