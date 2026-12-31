# Document Upload and Storage

The authenticated API accepts private document uploads at
`POST /api/v1/workspaces/{workspace_id}/documents`. The workspace ID selects
the requested workspace; the shared core service resolves the active principal's
membership and role before any document operation. Upload, delete, and retry
requests require the configured same-origin check and authenticated CSRF token.

Supported extensions are PDF, CSV, XLSX, DOCX, TXT, and Markdown (`.md` and
`.markdown`). The server validates file size, filename, content signatures or
text structure, OOXML package members, archive expansion limits, and declared
MIME type. New object keys are generated from workspace and version UUIDs:
`workspaces/{workspace-uuid}/documents/{version-uuid}`. Browser filenames never
become storage paths. Legacy UUID-only keys remain readable for existing local
objects.

The development filesystem backend creates private workspace subdirectories
outside the web root, writes to an exclusive temporary file, and atomically
publishes each object. The R2 backend uses Cloudflare's S3-compatible endpoint
and a server-side boto3 client. Uploads are staged in a temporary file while
their SHA-256 and size are computed, then uploaded with the checksum in object
metadata; downloads are streamed in bounded chunks. Ensure the API/worker
temporary filesystem has adequate private capacity and is cleaned on process
exit. API downloads remain authenticated and are streamed through FINRAG; no
presigned URL is exposed, so workspace authorization is checked on every
download.

The PostgreSQL record, immutable version/checksum, queued processing job, and
audit event are committed together after storage verifies the byte count and
SHA-256 checksum. Failed database writes remove the staged object. An optional
`Idempotency-Key` is stored only as a SHA-256 digest; replaying it with identical
content returns the existing document, while different content conflicts.
Duplicate content in the same workspace is rejected. Workspace quota accounting
is serialized with a workspace-row lock on PostgreSQL.

## Configuration

- `FINRAG_DATA_DIR` — private application data directory (default `./data`).
- `FINRAG_DOCUMENT_STORAGE_BACKEND` — `local` (default) or `r2`; API and worker
  must use the same value and object store.
- `FINRAG_DOCUMENT_STORAGE_ROOT` — worker override for the private document
  directory; by default it uses `${FINRAG_DATA_DIR}/documents`, matching the API.
- `R2_ACCOUNT_ID`, `R2_BUCKET_NAME`, `R2_ACCESS_KEY_ID`, and
  `R2_SECRET_ACCESS_KEY` — required only for the R2 backend. Create a
  bucket-scoped R2 token with only the required object read/write/list
  permissions. Keep the access key and secret in server-side environment
  secrets; never expose or log them. The SDK endpoint is derived from the
  account ID.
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
download, soft deletion, and retry endpoints under the same route prefix.
Download responses are `private, no-store`, forced as attachments, and include
`X-Content-Type-Options: nosniff`. Deleted objects
remain private and count toward quota until the core retention purge removes
their stored versions and database records.
The worker invokes this purge during its polling loop after vector-deletion
jobs have had an opportunity to complete; the sweep runs at most once per
minute rather than on every poll.

## Processing boundary

Uploads create queued database jobs and never parse documents in the request
handler. The worker claims queued PDF, CSV, XLSX, DOCX, TXT, and Markdown jobs
using database row locks, verifies the stored byte count and checksum, then
dispatches to the shared format-specific extraction service. PDFs use PyMuPDF
with optional OCR/Docling. CSV and XLSX preserve table rows and numeric values;
CSV extraction recognizes the supported comma, semicolon, tab, and pipe
delimiters validated at upload.
XLSX formulas are retained as formula text and are never evaluated. DOCX
extracts document body paragraphs and tables from bounded OOXML. Plain-text
formats preserve explicit form-feed page breaks when present. CSV rows and XLSX
worksheets use logical page IDs; their original row ranges and sheet names are
stored as source locations, not represented as physical PDF pages.

Extraction is repeatable by document version and replaces prior page/table
records transactionally. Page numbers, table cell text, normalized numeric
values, headers, units, currency, footnotes, warnings, and source locations are
persisted. Explicit fiscal years, quarters, accounting basis, audit terms and
document-classification observations are stored with the deterministic keyword
method recorded. Ambiguous numbers and units remain flagged; values are not
rescaled or converted. OCR and Docling are optional and are never represented
as successful when unavailable.

Extraction success queues a separate `document_indexing` job. The worker
creates stable, page- and table-aware chunks, persists their source metadata and
BM25 terms, generates embeddings, and upserts vectors before marking a document
`READY`. The PostgreSQL processing-job table remains the transactional queue
source of truth: the API stores the job in the same commit as document metadata.
Cloudflare Queues are not used by this Python worker; adopting them would
require an outbox/acknowledgement design to avoid losing work between database
commits and queue publication. Heavy parsing remains in the long-running worker,
not the short-lived upload handler. Start the worker with the optional indexing
extra, sharing `DATABASE_URL`, `FINRAG_DATA_DIR`, and `QDRANT_URL` with the
deployed services.

Local SQLite tests exercise schema and service behavior only. Production
PostgreSQL skip-locked concurrency, live R2 credentials/permissions and
round-trip behavior, Cloudflare Hyperdrive, antivirus scanning, and live
Docling/Tesseract execution remain unverified.
