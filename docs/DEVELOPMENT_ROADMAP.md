# FINRAG Development Roadmap and Release Status

This roadmap is reconciled with `checkpoints.md` on 2026-12-30. “Tested”
means the listed local tests passed; it does not imply live-service validation
or production readiness. See [FINAL_IMPLEMENTATION_REPORT.md](../FINAL_IMPLEMENTATION_REPORT.md)
for the Phase 15 review and exact final validation.

| Phase                                | Status      | Release qualification                                                                                              |
| ------------------------------------ | ----------- | ------------------------------------------------------------------------------------------------------------------ |
| 1. Repository foundation             | TESTED      | Local toolchain, CI foundation and checks pass.                                                                    |
| 2. Database and persistence          | IMPLEMENTED | SQLite tests pass; live PostgreSQL is not verified.                                                                |
| 3. Authentication and multi-tenancy  | TESTED      | Local SQLite/ASGI tests pass; production database/SMTP not verified.                                               |
| 4. Model gateway                     | TESTED      | Mocked contracts pass; live NVIDIA integration not verified.                                                       |
| 5. Document upload and storage       | TESTED      | Local tests pass; production object storage and worker deployment not verified.                                    |
| 6. Document extraction               | TESTED      | Synthetic/local PDF tests pass; live Docling/Tesseract quality not verified.                                       |
| 7. Embedding and indexing            | TESTED      | Unit tests pass; live Qdrant/model execution not verified.                                                         |
| 8. Hybrid retrieval                  | TESTED      | Local retrieval tests/benchmarks pass; representative live corpus not verified.                                    |
| 9. Financial intelligence            | TESTED      | Deterministic calculations and provenance tests pass.                                                              |
| 10. Agent orchestration              | TESTED      | Local bounded-workflow tests pass; production API composition and durable resume are not verified.                 |
| 11. Evidence and security            | TESTED      | Heuristic controls and adversarial unit tests pass; not a penetration test.                                        |
| 12. MCP                              | BLOCKED     | Official SDK client test passes; OAuth and production retrieval/financial services are absent.                     |
| 13. Dashboard                        | IMPLEMENTED | Lint/type/format pass; Windows standalone build is blocked on symlink permission; live API flows are not verified. |
| 14. Evaluation and observability     | TESTED      | Synthetic BM25 measured; other experiment arms and live telemetry are not run.                                     |
| 15. Production hardening and release | BLOCKED     | Static/dependency review and local checks completed; live deployment and full workflow are not verified.           |

## Remaining release prerequisites

- Resolve the unpatched Pillow advisory and review archived
  `langchain-community`; full Python dependency audit currently fails closed.
- Connect the API to production research/tool services and complete a real
  document-to-cited-answer workflow with tenant-isolation checks.
- Add OAuth/client consent if external MCP clients need independently scoped
  credentials.
- Validate PostgreSQL, Qdrant, Redis, NVIDIA, SMTP, OCR/Docling and OTLP against
  controlled live services.
- Validate Docker builds/Compose, migrations on PostgreSQL, backups/restore,
  failure recovery and production network/secret settings.
- Add frontend interaction/end-to-end tests, load tests, and service-backed
  retrieval/answer evaluation.

Do not announce a release or claim deployment success until each prerequisite
is resolved or explicitly accepted by the accountable operator with evidence.
