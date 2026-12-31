# FINRAG Free Cloudflare Deployment Report

**Assessment:** DEPLOYED - LIMITED FUNCTIONALITY

## Live URLs

- Frontend: `https://finrag-web-free.samirpatgiri09.workers.dev`
- API: `https://finrag-api-production.samirpatgiri09.workers.dev`
- MCP: Not deployed; authentication/interoperability gate remains incomplete.

## Verified Cloudflare resources

| Resource   | Name                    | Status                                                 |
| ---------- | ----------------------- | ------------------------------------------------------ |
| Worker     | `finrag-api-production` | Deployed                                               |
| Worker     | `finrag-web-free`       | Workers Builds deployment completed on the first build |
| D1         | `finrag-free`           | Created and migration `0001_init.sql` applied          |
| Vectorize  | `finrag-chunks`         | Created with 384 dimensions and cosine metric          |
| Workers AI | Account binding         | Live model probe and evidence-backed research passed   |
| R2         | None                    | Not created                                            |
| Queue      | None                    | Not created                                            |
| Container  | None                    | Not created                                            |

## Live verified behavior

- `/health` and `/ready` return success.
- Registration, login, CSRF, workspaces, D1 document metadata, and chunk persistence work.
- BGE-small Workers AI embeddings generated 384-dimensional vectors.
- Vectorize indexing reported two vectors for a live test document.
- Gemma-4 Workers AI inference returned an evidence-backed answer.
- Citations were generated from persisted chunks and document metadata.
- Worker build and deploy completed for the frontend on Cloudflare Linux Workers Builds.
- Browser registration, login, provider-health display, and workspace creation passed on the live frontend.

## Known limitations

- The browser bundle currently deployed by the first build predates the latest browser-processing commit; the latest Workers Build must complete and replace it.
- R2 is unavailable because no hard no-overage guarantee was verified.
- Native PDF/OCR/Docling processing is not deployed inside Workers; browser processing is the target implementation.
- MCP is not publicly deployed.
- PDF/DOCX/XLSX browser exports are implemented, but live browser download acceptance remains pending.
- D1 backup/restore automation and external MCP interoperability remain incomplete.
