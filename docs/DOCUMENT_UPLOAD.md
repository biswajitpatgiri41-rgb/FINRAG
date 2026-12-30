# Document Upload and Storage

The authenticated API accepts private document uploads at
`POST /api/v1/workspaces/{workspace_id}/documents`. The workspace ID selects
the requested workspace; the shared core service resolves the active principal's
membership and role before any document operation. Upload, delete, and retry
requests require the configured same-origin check and authenticated CSRF token.

Supported extensions are PDF, CSV, XLSX, DOCX, TXT, and Markdown (`.md` and
`.markdown`). The server validates file size, filename, content signatures or
text structure, OOXML package members, archive expansion limits, and declared
MIME type. Files are stored outside the web root using generated version UUIDs.
The development filesystem backend creates a private directory and streams data
to an exclusive temporary file before atomically publishing the object.

The PostgreSQL record, immutable version/checksum, queued processing job, and
audit event are committed together after storage verifies the byte count and
SHA-256 checksum. Failed database writes remove the staged object. An optional
`Idempotency-Key` is stored only as a SHA-256 digest; replaying it with identical
content returns the existing document, while different content conflicts.
Duplicate content in the same workspace is rejected. Workspace quota accounting
is serialized with a workspace-row lock on PostgreSQL.

## Configuration

- `FINRAG_DATA_DIR` — private application data directory (default `./data`).
- `FINRAG_MAX_UPLOAD_MB` — per-file limit (default `50`).
- `FINRAG_WORKSPACE_STORAGE_QUOTA_MB` — per-workspace storage quota (default
  `2048`).
- `FINRAG_DOCUMENT_RETENTION_DAYS` — minimum soft-delete retention (default
  `30`).

The API exposes workspace-scoped listing, details/status, version history,
soft deletion, and retry endpoints under the same route prefix. Deleted objects
remain private and count toward quota until the core retention purge removes
their stored versions and database records.

## Processing boundary

Uploads create queued database jobs and never parse documents in the request
handler. The shared core job lifecycle supports queued, running, indexing,
ready, and failed transitions, persisted failure codes, and retries. The
repository's worker entry point is still a scaffold: no queue consumer or
document parser is enabled yet, so uploads remain queued until a later phase
implements and operates that worker. The API does not claim successful
extraction or indexing.

Local SQLite tests exercise schema and service behavior only. Production
PostgreSQL locking, object-storage deployment, antivirus scanning, and worker
execution remain deployment/later-phase verification items.
