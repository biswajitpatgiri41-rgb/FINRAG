# Document Indexing Pipeline

FINRAG indexing runs in `finrag-worker` and uses reusable services from
`finrag_core`. The API creates/authorizes document and processing-job records;
it does not embed text or write directly to Qdrant. Extraction completion
queues a separate `document_indexing` job, and only successful vector upserts
allow the document lifecycle to reach `READY`.

## Configuration

Set these server-side in `.env` or the deployment secret/configuration system:

- `FINRAG_EMBEDDING_PROVIDER` — `local` (default) or `nvidia`.
- `FINRAG_EMBEDDING_MODEL` — required model identifier for the selected
  provider. The example uses `BAAI/bge-small-en-v1.5`; change it through
  configuration, not source code.
- `FINRAG_EMBEDDING_DEVICE` — optional SentenceTransformer device override.
- `FINRAG_EMBEDDING_MODEL_BATCH_SIZE` — local model encoder batch size.
- `FINRAG_EMBEDDING_BATCH_SIZE` — provider request batch size.
- `FINRAG_VECTOR_UPSERT_BATCH_SIZE` — Qdrant upsert batch size.
- `NVIDIA_API_KEY`, `NVIDIA_BASE_URL`, `NVIDIA_EMBEDDING_MODEL` — required
  only for the optional NVIDIA embedding provider. Chat `NVIDIA_MODEL` is not
  reused for embeddings.
- `QDRANT_URL` — required Qdrant HTTP(S) endpoint.
- `QDRANT_API_KEY` — optional server-side Qdrant credential. Remote Qdrant
  endpoints require HTTPS; plaintext HTTP is accepted only for loopback
  development.
- `QDRANT_COLLECTION` — collection-name prefix, not a shared collection name.
- `QDRANT_TIMEOUT_SECONDS` and `QDRANT_MAX_RETRIES` — bounded Qdrant request
  controls.

Install the optional local model dependencies and start the worker:

```powershell
uv sync --package finrag-worker --extra indexing
uv run --package finrag-worker --extra indexing finrag-worker
```

The local model is loaded lazily when the first indexing job is processed.
NVIDIA embeddings send document text to the configured hosted provider; use
the local provider when data-handling requirements prohibit that transfer.
Credentials and source text are not included in worker log messages.

## Chunk and provenance contract

Chunking is deterministic and page-bounded. Page text chunks retain the source
page ID, original page number, heading/section path, scan/OCR quality, and
extraction warnings. Tables are chunked independently per source page; each
chunk repeats the table title, column headers, units, currency, and footnotes
and retains the source table ID, page provenance, row offsets, numeric values,
validation state, and warnings. Table row values stay paired with their
headers. Empty extraction output fails indexing rather than producing a
success-shaped empty index.

Chunk IDs are UUIDv5 values derived from the document version, source type,
page/table identity, chunk ordinal, and content hash. Repeating an indexing
operation replaces version-scoped SQL chunks and upserts the same vector IDs.
PostgreSQL chunk metadata persists the content hash, section, source type,
extraction metadata, embedding model, indexing version, and BM25 tokens.

Every Qdrant payload contains the workspace, document, version, chunk, page,
table, source type, content hash, section, extraction metadata, embedding
provider/model, indexing version, and chunk text. Deletes always include the
workspace and document IDs; a soft-deleted document queues cleanup across all
collections using the configured prefix. Physical retention purge waits for
cleanup jobs and active processing to finish.
Upserts are capped at 128 points per HTTP request even if a caller supplies a
larger sequence. The worker checks Qdrant health before claiming jobs. Dense
search and deletes always include a workspace filter; PostgreSQL remains the
authorization source of truth.

## Embedding spaces and re-indexing

Each Qdrant collection name is derived from the configured prefix and a stable
digest of provider, exact model ID, and vector dimension. Equal dimensions do
not make different models compatible. Existing collections are checked for
dimension mismatch before upsert; FINRAG fails explicitly rather than mixing
incompatible vectors.

When changing provider/model, configure the new model and enqueue a re-index
for every extracted document version through
`DocumentIndexingService.enqueue_reindex`. This operation is workspace-scoped
and idempotent while a job is queued/running. It writes into the new
embedding-space collection; the previous collection is left intact so a
deployment can populate and validate the new space before switching retrieval
configuration. Remove the old collection only after the retrieval cutover and
retention requirements are satisfied. Bump `INDEXING_VERSION` when chunk
metadata or chunking behavior changes, then re-index affected versions.
All worker processes must use the same provider/model/indexing configuration
for a re-index operation; drain workers using the old configuration before
starting the new re-index fleet. The current job schema does not pin an
embedding profile per job.

BM25 terms are persisted beside canonical chunks. `BM25Index` builds
workspace-scoped rank-bm25 indexes from those chunks. Workspace-authorized
BM25, dense and hybrid retrieval, relevance thresholds, citations, and optional
reranking are described in [`RETRIEVAL.md`](./RETRIEVAL.md).

## Job and recovery behavior

- The PostgreSQL job row is committed atomically with document metadata and is
  the worker queue's source of truth. Extraction completion creates a
  `document_indexing` job; both workers claim due jobs using database row locks.
- PDF, CSV, XLSX, DOCX, TXT and Markdown extraction runs asynchronously in the
  worker. PDFs retain physical page provenance and optional OCR/table layout;
  workbooks retain sheet/row locations and CSV retains row ranges and supports
  comma, semicolon, tab, and pipe delimiters. No upload
  request performs parsing or embedding.
- Transient storage, database, embedding, vector-store and interrupted-job
  failures retry with bounded exponential delay, up to five attempts. Exhausted
  jobs are marked failed with `dead_lettered_at` for operational inspection.
  Manual document retry resets the attempt budget. Invalid/corrupted input,
  checksum mismatches, and provider configuration/authentication/bad-request
  errors fail without automatic retry.
- Embeddings are generated in bounded provider batches. The first valid batch
  establishes the embedding space before old points in that space are removed.
  If a later provider batch fails, the document remains unready and any partial
  vectors are removed by the next retry.
- The version's points are removed before batched upserts. If an upsert fails
  partway through, the document stays unready; retrying clears that version's
  partial points and writes the deterministic full set.
- A failed indexing job can be retried through the document retry service.
- Deletion cleanup retries up to five times. If all attempts fail, the
  soft-deleted document remains retained and the failed cleanup job requires
  operator intervention before purge.
- Abrupt worker termination can leave a job in `running`; automatic stale-job
  lease recovery is not implemented. Operators must identify and safely requeue
  such jobs after verifying no worker still owns them.

## Validation and external-service status

Unit and SQLite integration tests use mock embedding providers and a mock
Qdrant HTTP transport. They cover PDF/OCR and table provenance, CSV/XLSX/DOCX
extraction, sheet/row source locations, formula non-evaluation, end-to-end
upload→extract→index→READY for CSV/XLSX, stable/repeated indexing, workspace
filters, model/dimension isolation, provider errors, partial-upsert recovery,
bounded upsert batches, retry scheduling/dead-letter limits, and index cleanup.
No real annual report was available in the workspace; live PostgreSQL, R2,
Qdrant, NVIDIA embedding calls, Docling, Tesseract execution, and
SentenceTransformer model downloads were not verified.
