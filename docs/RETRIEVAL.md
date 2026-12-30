# Hybrid Retrieval and Reranking

Phase 8 retrieval is a shared `finrag_core` service. API and MCP adapters must
pass the authenticated user identity and a typed request; the core authorizes
the user against the workspace before reading chunks or searching Qdrant.
This phase implements the service contract; the API and MCP adapters are
implemented in their scheduled phases.

## Retrieval flow

1. Normalize Unicode (NFKC) and whitespace in the bounded user query.
2. Load canonical chunks only from ready, non-deleted documents in the
   authorized workspace. Metadata filters are applied in PostgreSQL.
3. Run BM25 over the workspace's persisted chunk text and token metadata,
   embed the query using the configured embedding provider's `query` input
   mode, and search only the matching embedding-space Qdrant collection.
4. Apply workspace and metadata filters in Qdrant too. Resolve vector IDs back
   to canonical PostgreSQL chunks; stale, cross-workspace, non-ready, or
   filtered-out vector points are discarded. A missing embedding-space
   collection is an explicit error; search never creates an empty collection.
5. Fuse ranked results with Reciprocal Rank Fusion (`k=60`), deduplicate by
   stable chunk ID, apply the relevance threshold, and optionally rerank.
6. Select the requested top-K evidence, preserve document/version/page/table
   citations, and assemble context under the caller's character budget.

The result is typed and reports either `evidence_found` or
`insufficient_evidence`. The latter returns an explicit message and empty
evidence/context; it is not an LLM-generated fallback. Diagnostics include
candidate counts and corpus, query-embedding, BM25, dense, fusion, reranking,
and total latency measurements.

## Service usage

Construct `finrag_core.retrieval.service.RetrievalService` with an
`EmbeddingBatchService`, a vector index that implements `search`, and
optionally a `CrossEncoderReranker`. Call
`retrieve(session, user_id=authenticated_principal.user.id, request=...)`.
Do not use a caller-provided workspace ID without this backend authorization.
When the configured query-embedding provider is NVIDIA, the normalized query
is sent to NVIDIA's hosted embeddings endpoint; use a local embedding provider
when query data cannot leave the deployment boundary.

`RetrievalRequest` supports `bm25`, `dense`, and `hybrid` modes; independent
`top_k` and `candidate_k` limits; a `min_relevance` threshold from 0 to 1;
document/version/table/page/source-type/section filters; optional reranking;
and a bounded context character budget. The default threshold is 0.15. For
BM25 it means the fraction of distinct query terms present in a candidate
chunk; for dense
retrieval it is the normalized cosine score; after reranking it is the
cross-encoder sigmoid probability. A requested reranker that is not configured
fails explicitly rather than silently changing the requested pipeline.

BM25 currently materializes a workspace corpus in memory per request and
refuses corpora above 50,000 chunks by default. Configure a lower cap with
`RetrievalService(max_bm25_chunks=...)` if memory limits require it. A
persistent/incremental BM25 index is a future scale optimization.

## Retrieval benchmark

`finrag_core.retrieval.benchmark.evaluate_retrieval` accepts labeled query
samples and an async adapter to the service. By default it compares BM25 only,
dense only, hybrid fusion, and hybrid plus reranking. It reports macro-average
Recall@1/3/5/10, MRR, retrieval latency excluding reranking, and reranking
latency. Benchmark samples require a workspace ID and human-labeled relevant
chunk IDs; the evaluator requests top-10 evidence and uses the same document
corpus and relevance judgments for every configuration.

Unit tests verify metric calculation with controlled test responses. No
representative labeled FINRAG corpus or live retrieval services were available
in this phase, so no production recall or latency measurements are claimed.
