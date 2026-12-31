FROM node:24.16.0-alpine3.22@sha256:191c9f0080fcbbc6547a85dc0ff7988072214a355aabdc1d2ec55a7dae5eea8a AS base

ENV PNPM_HOME=/pnpm \
    PATH=/pnpm:$PATH

WORKDIR /workspace
RUN corepack enable && corepack prepare pnpm@12.10.0 --activate

FROM base AS builder
COPY . .
RUN pnpm install --frozen-lockfile

ARG NEXT_PUBLIC_FINRAG_API_URL=http://localhost:8000
ENV NEXT_PUBLIC_FINRAG_API_URL=$NEXT_PUBLIC_FINRAG_API_URL
ENV FINRAG_NEXT_STANDALONE=1
ENV NEXT_TELEMETRY_DISABLED=1
RUN pnpm --filter @finrag/web build

FROM base AS runner
ENV NODE_ENV=production \
    NEXT_TELEMETRY_DISABLED=1 \
    HOSTNAME=0.0.0.0 \
    PORT=3000

RUN addgroup -S -g 1001 nextjs \
    && adduser -S -u 1001 -G nextjs nextjs
COPY --from=builder --chown=nextjs:nextjs /workspace/apps/web/.next/standalone ./
COPY --from=builder --chown=nextjs:nextjs /workspace/apps/web/.next/static ./apps/web/.next/static
WORKDIR /workspace/apps/web
USER nextjs
EXPOSE 3000
CMD ["node", "server.js"]
