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
- `FINRAG_DOCUMENT_STORAGE_ROOT` — worker override for the private document
  directory; by default it uses `${FINRAG_DATA_DIR}/documents`, matching the API.
- `FINRAG_MAX_UPLOAD_MB` — per-file limit (default `50`).
- `FINRAG_WORKSPACE_STORAGE_QUOTA_MB` — per-workspace storage quota (default
  `2048`).
- `FINRAG_DOCUMENT_RETENTION_DAYS` — minimum soft-delete retention (default
  `30`).
- `FINRAG_MAX_PDF_PAGES` — maximum pages parsed per PDF by the worker (default
  `500`).
- `FINRAG_TESSERACT_CMD` — optional Tesseract executable path. If omitted, the
  worker searches `PATH`; scanned pages without OCR are explicitly warned.
- `FINRAG_DOCLING_ENABLED` — set to `true` to enable optional Docling layout
  enrichment. Install it with `uv sync --package finrag-worker --extra docling`.
- Embedding and Qdrant settings are documented in
  [`INDEXING_PIPELINE.md`](./INDEXING_PIPELINE.md).

The API exposes workspace-scoped listing, details/status, version history,
soft deletion, and retry endpoints under the same route prefix. Deleted objects
remain private and count toward quota until the core retention purge removes
their stored versions and database records.

## Processing boundary

Uploads create queued database jobs and never parse documents in the request
handler. The worker claims queued PDF jobs using database row locks, verifies
the stored byte count and checksum, then runs the shared PyMuPDF extraction
service. Extraction is repeatable by document version and replaces prior page,
table, and chunk records transactionally. Page numbers, table cell text,
normalized numeric values, headers, units, currency, footnotes, warnings, and
per-page provenance are persisted. OCR and Docling are optional and are never
represented as successful when unavailable.

Extraction success queues a separate `document_indexing` job. The worker
creates stable, page- and table-aware chunks, persists their source metadata and
BM25 terms, generates embeddings, and upserts vectors before marking a document
`READY`. At this phase the worker claims PDFs only; other supported upload
formats remain queued until their extraction adapters are implemented. Start
the worker with the optional indexing extra, sharing `DATABASE_URL`,
`FINRAG_DATA_DIR`, and `QDRANT_URL` with the deployed services.

Local SQLite tests exercise schema and service behavior only. Production
PostgreSQL skip-locked concurrency, object-storage deployment, antivirus
scanning, and live Docling/Tesseract execution remain unverified.
