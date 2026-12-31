# FINRAG Free Cloudflare Cost Report

**Confirmed recurring infrastructure cost: $0**

## Free services used

- Workers Free: API and frontend Workers.
- Workers Builds: Linux build/deploy environment.
- D1 Free: application persistence.
- Vectorize Free: 384-dimensional chunk index.
- Workers AI Free: 10,000-neuron/day allocation.

## Explicit exclusions

- No Workers Paid account.
- No Containers.
- No Durable Object paid feature.
- No R2 bucket.
- No paid database.
- No NVIDIA API.
- No AI Gateway.
- No paid domain.
- No paid queue.
- No billing activation.

## Cost controls

- D1, D1 migration, and Vectorize resources are dedicated to FINRAG.
- AI generation and embeddings use application-level models but require live quota monitoring.
- Document uploads are capped by application metadata and 50 MiB JSON limits.
- Chunk count is capped at 2,000 per request.
- R2 is not used.
- Workers AI is expected to stop safely on provider quota/rate errors.
