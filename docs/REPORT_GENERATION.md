# Report generation

FINRAG generates downloadable reports from saved, completed research
conversations. The report builder does not start another LLM request or
recalculate values; it includes only persisted verified citations, financial
observations, and deterministic calculation audit data. A report type selects
the requested report classification and scope label, not a new research run.

## API lifecycle

All endpoints require an authenticated workspace member. Mutating requests
also require the existing same-origin CSRF checks.

- `POST /api/v1/workspaces/{workspace_id}/reports` queues a report from a
  completed conversation. The request includes `conversation_id` and typed
  `options` (`title`, `report_type`, requested `formats`, and optional
  `custom_focus`).
- `GET /api/v1/workspaces/{workspace_id}/reports` lists status and export
  metadata.
- `GET /api/v1/workspaces/{workspace_id}/reports/{report_id}` returns one
  workspace-scoped job.
- `POST /api/v1/workspaces/{workspace_id}/reports/{report_id}/retry` retries a
  failed report.
- `GET /api/v1/workspaces/{workspace_id}/reports/{report_id}/download/{format}`
  streams an authorized PDF, DOCX, or XLSX export. Export bytes are not exposed
  through public URLs.

At creation time the API snapshots the completed answer-message ID and
research tool-execution IDs. This keeps retries independent of later edits to
the source conversation. The worker claims PostgreSQL jobs with `SKIP LOCKED`,
an expiring lease, bounded retries, and dead-letter state. Transient worker
failures are retried with bounded backoff; absent verified evidence is a
terminal failure. Operators can retry failed jobs from the reports screen.

## Output and provenance

- PDF and DOCX include report metadata, methodology, saved answer and evidence
  summaries, financial highlights, formula/input audit, limitations, citation
  locations, and source excerpts.
- XLSX separates summary, financial data, calculation audit, and sources.
  Formula-like content is stored as text to prevent spreadsheet formula
  injection and preserve exact reported numeric strings; formulas and inputs
  are supplied as reproducibility records, not executable workbook formulas.
- Citations retain document/version, page, section, table/chunk identifiers,
  content hash, and verified excerpt where the research record includes it.
- Each export records byte size and SHA-256 checksum. Object keys include
  workspace, report, and attempt identifiers and are validated by the private
  storage adapter.

## Configuration and limitations

`FINRAG_REPORT_JOB_LEASE_SECONDS` defaults to `900` and must be at least `60`.
`FINRAG_REPORT_MAX_ATTEMPTS` defaults to `3` and accepts `1` through `10`.
Exports use the same local-development or R2 storage backend as document
storage. `python-docx` and ReportLab provide DOCX and PDF generation;
`openpyxl` provides XLSX generation.

The report contract and exports are tested locally with synthetic evidence.
Live annual-report validation, PostgreSQL concurrency, R2 round trips,
authenticated browser downloads, and production worker deployment remain
unverified until those services and an authorized source document are
available. FINRAG is not production-ready on the basis of these local tests.
