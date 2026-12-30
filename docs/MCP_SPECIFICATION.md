# FINRAG MCP Specification

## Validation status

The official Python MCP SDK client test initializes Streamable HTTP,
authenticates with a FINRAG session, lists all seven tools, invokes search and
financial-calculation adapters, and verifies denial for a workspace without
membership. This validates protocol behavior against an in-process test
adapter only. It does not validate hosted deployment, OAuth onboarding, the
STDIO client path, or production search/calculation because the API host does
not inject the production retrieval and financial-observation services.

Test the intended external client after OAuth and production service
composition exist; do not infer general client compatibility from the SDK
test.

## Transport

Use the official MCP Python SDK with Streamable HTTP for hosted deployments. Keep local STDIO support as a development option only when explicitly configured.
The API mounts Streamable HTTP at `/mcp`; `/mcp/health` is a liveness endpoint.
HTTP requests require a valid short-lived FINRAG access-session bearer token,
which is checked against the authentication service on each request. Revoking
the FINRAG session therefore revokes MCP access as well.

The current FINRAG authentication service is not an OAuth authorization server:
it does not implement OAuth client registration, consent, authorization-code
grant, or MCP protected-resource metadata. Do not describe this integration as
standards-compliant OAuth or assume arbitrary third-party MCP clients can
obtain tokens. A separate OAuth issuer/client-consent flow is required before
making that claim. The authenticated principal's current workspace role is
checked for each tool call; the current user-session token format does not
provide configurable per-tool OAuth scopes.

For local STDIO only, `finrag-mcp` requires `DATABASE_URL`, `AUTH_TOKEN_PEPPER`,
and `FINRAG_MCP_LOCAL_USER_ID`. The explicitly configured local user is still
checked for workspace membership and role. Do not set this local identity
override on the HTTP deployment.

The HTTP and STDIO adapters share the existing `ResearchToolRegistry` and
document service when supplied by the host. The API currently wires the document
service and authorization services; retrieval and normalized financial
observation loaders must be supplied by deployment composition before those
tools can execute. They return explicit service-unavailable errors rather than
fabricating results.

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
- The MCP adapter must use bearer authentication and must not expose access,
  refresh, provider, or storage credentials in tool inputs or outputs.

`search_financial_documents` and `retrieve_evidence` must use the shared
`finrag_core.retrieval.service.RetrievalService` contract for workspace authorization,
hybrid retrieval, evidence thresholds, citations, and diagnostics. The MCP
server is an adapter; it must not implement separate retrieval logic or trust
workspace IDs without backend authorization.
