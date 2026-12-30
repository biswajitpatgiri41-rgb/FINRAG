# Evaluation and observability

## Golden dataset and benchmark

`finrag_core.evaluation.datasets/financial_golden_v1.json` is an original,
synthetic-only CC0 dataset. It preserves document/version/page identifiers,
evidence passages, expected figures, and one intentionally unsupported question.
The benchmark plan beside it declares vector, BM25, hybrid, reranked, verified,
single-step, and agentic arms.

Run the measured local BM25 arm from the repository root:

```powershell
uv run --package finrag-core python -m finrag_core.evaluation.run_dataset
```

The JSON report includes measured recall, MRR, local latency, and evidence
sufficiency. It does not claim that unavailable vector, reranking, verification,
agent, or RAGAS arms ran. The deterministic lexical answer metrics are explicitly
identified as proxies; RAGAS scoring requires caller-supplied evaluator LLM and
embedding objects and is opt-in. The evaluation extra is available with
`uv sync --package finrag-core --extra evaluation`.

## Pricing and usage

`configs/model-pricing.json` intentionally contains no prices. FINRAG never
infers a provider price from an API key, free trial, model name, or token count.
Operators may add entries with provider/model, currency, input/output price per
million tokens, an effective timestamp, and a source. The file path can be
overridden with `FINRAG_MODEL_PRICING_FILE`.

Unknown price metadata produces a null cost with an unknown status; an explicitly
configured zero price is reported as free. Usage persistence stores token counts,
latency, correlation and conversation IDs, and pricing provenance. The
administrator-only `GET /api/v1/workspaces/{workspace_id}/usage?days=30` endpoint
returns workspace, model, and research-session aggregates. Totals are null when
any requests are unpriced or multiple currencies would otherwise be combined.

## Tracing, logs, and metrics

Every HTTP request receives a validated `X-Correlation-ID` (or a generated UUID),
which is returned to the caller and attached to structured logs and request
spans. FINRAG instruments model calls, research/tool calls, MCP tool dispatch,
and document ingestion/indexing. Span attributes and metric labels exclude
prompts, retrieved text, document contents, credentials, and tenant IDs.

Logs are JSON and use an allowlist for structured fields; credential-like strings
and email addresses are redacted. OTel API instruments remain no-op when no
collector is configured. To export traces and histograms, set
`OTEL_EXPORTER_OTLP_ENDPOINT` to an OTLP/HTTP collector base URL and install the
service observability extra (already selected by API, MCP, and worker packages).
The collector/backend should calculate p50/p95/p99 from exported duration
histograms; latency and failure counters are separated by bounded operation,
provider/model, and result labels.

The usage route summarizes persisted model usage per workspace. The repository
does not yet mount a production research HTTP route or compose the retrieval/tool
registry into the API lifespan, so no production chat usage can be recorded until
that existing integration gap is resolved.
