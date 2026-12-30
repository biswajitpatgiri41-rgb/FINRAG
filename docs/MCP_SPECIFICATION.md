# FINRAG MCP Specification

## Transport

Use the official MCP Python SDK with Streamable HTTP for hosted deployments. Keep local STDIO support as a development option only when explicitly configured.

## Initial read-only tools

- `search_financial_documents`: find authorized documents using query and metadata filters.
- `retrieve_evidence`: return relevant passages/tables with document and page provenance.
- `calculate_financial_metrics`: calculate supported metrics from explicitly supplied, sourced values.
- `compare_companies`: compare normalized financial observations across companies and periods.
- `generate_research_report`: create a report from an existing authorized research context.
- `verify_citations`: verify that cited document/page/chunk references exist and match the evidence package.

`calculate_financial_metrics` and `compare_companies` must call the deterministic
`finrag_core.financial` functions with typed, provenance-bearing observations.
Never ask an LLM to perform financial arithmetic; return calculation formulas,
input sources, fiscal periods, units, currencies, and accounting basis.

## Tool requirements

- Strict input and output schemas.
- Bounded result count and response size.
- Workspace authorization on every request.
- No secrets in tool arguments or outputs.
- Explicit source and calculation provenance.
- Clear error codes for authorization, validation, missing evidence and temporary service failures.
- Treat all retrieved document content as untrusted.

`search_financial_documents` and `retrieve_evidence` must use the shared
`finrag_core.retrieval.service.RetrievalService` contract for workspace authorization,
hybrid retrieval, evidence thresholds, citations, and diagnostics. The MCP
server is an adapter; it must not implement separate retrieval logic or trust
workspace IDs without backend authorization.
