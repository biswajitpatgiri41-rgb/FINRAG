import { DurableObject } from "cloudflare:workers";

interface Env {
  FINRAG_API: DurableObjectNamespace<FinragApiContainer>;
  FINRAG_ENV: string;
  FINRAG_WEB_ORIGIN: string;
  FINRAG_PUBLIC_WEB_URL: string;
  SESSION_COOKIE_SECURE: string;
  DATABASE_URL: string;
  AUTH_TOKEN_PEPPER: string;
  DATABASE_POOL_SIZE?: string;
  DATABASE_MAX_OVERFLOW?: string;
  DATABASE_POOL_TIMEOUT_SECONDS?: string;
  DATABASE_POOL_RECYCLE_SECONDS?: string;
  SMTP_HOST?: string;
  SMTP_PORT?: string;
  SMTP_USERNAME?: string;
  SMTP_PASSWORD?: string;
  SMTP_FROM_EMAIL?: string;
  SMTP_TIMEOUT_SECONDS?: string;
  NVIDIA_BASE_URL?: string;
  NVIDIA_PRIMARY_API_KEY?: string;
  NVIDIA_PRIMARY_MODEL?: string;
  NVIDIA_SECONDARY_API_KEY?: string;
  NVIDIA_SECONDARY_MODEL?: string;
  NVIDIA_TIMEOUT_SECONDS?: string;
  NVIDIA_CONNECT_TIMEOUT_SECONDS?: string;
  NVIDIA_READ_TIMEOUT_SECONDS?: string;
  NVIDIA_MAX_RETRIES?: string;
  NVIDIA_MAX_CONCURRENT_REQUESTS?: string;
  NVIDIA_API_KEY?: string;
  NVIDIA_EMBEDDING_MODEL?: string;
  FINRAG_EMBEDDING_PROVIDER?: string;
  FINRAG_EMBEDDING_MODEL?: string;
  FINRAG_EMBEDDING_DEVICE?: string;
  FINRAG_EMBEDDING_MODEL_BATCH_SIZE?: string;
  FINRAG_EMBEDDING_BATCH_SIZE?: string;
  FINRAG_RERANKER_MODEL?: string;
  FINRAG_DATA_DIR?: string;
  FINRAG_DOCUMENT_STORAGE_BACKEND: string;
  FINRAG_MAX_UPLOAD_MB?: string;
  FINRAG_WORKSPACE_STORAGE_QUOTA_MB?: string;
  FINRAG_DOCUMENT_RETENTION_DAYS?: string;
  R2_ACCOUNT_ID?: string;
  R2_BUCKET_NAME?: string;
  R2_ACCESS_KEY_ID?: string;
  R2_SECRET_ACCESS_KEY?: string;
  QDRANT_URL?: string;
  QDRANT_API_KEY?: string;
  QDRANT_COLLECTION?: string;
  QDRANT_TIMEOUT_SECONDS?: string;
  QDRANT_MAX_RETRIES?: string;
  FINRAG_MCP_ALLOW_SESSION_BEARER?: string;
  FINRAG_MCP_OAUTH_ISSUER?: string;
  FINRAG_MCP_OAUTH_RESOURCE?: string;
  FINRAG_MCP_OAUTH_INTROSPECTION_URL?: string;
  FINRAG_MCP_OAUTH_CLIENT_ID?: string;
  FINRAG_MCP_OAUTH_CLIENT_SECRET?: string;
  FINRAG_MCP_OAUTH_TIMEOUT_SECONDS?: string;
  RATE_LIMIT_REQUESTS?: string;
  RATE_LIMIT_WINDOW_SECONDS?: string;
  OTEL_EXPORTER_OTLP_ENDPOINT?: string;
  FINRAG_MODEL_PRICING_FILE?: string;
}

class ApiContainerUnavailable extends Error {}

const CONTAINER_ENV_KEYS = [
  "FINRAG_ENV",
  "FINRAG_WEB_ORIGIN",
  "FINRAG_PUBLIC_WEB_URL",
  "SESSION_COOKIE_SECURE",
  "DATABASE_URL",
  "AUTH_TOKEN_PEPPER",
  "DATABASE_POOL_SIZE",
  "DATABASE_MAX_OVERFLOW",
  "DATABASE_POOL_TIMEOUT_SECONDS",
  "DATABASE_POOL_RECYCLE_SECONDS",
  "SMTP_HOST",
  "SMTP_PORT",
  "SMTP_USERNAME",
  "SMTP_PASSWORD",
  "SMTP_FROM_EMAIL",
  "SMTP_TIMEOUT_SECONDS",
  "NVIDIA_BASE_URL",
  "NVIDIA_PRIMARY_API_KEY",
  "NVIDIA_PRIMARY_MODEL",
  "NVIDIA_SECONDARY_API_KEY",
  "NVIDIA_SECONDARY_MODEL",
  "NVIDIA_TIMEOUT_SECONDS",
  "NVIDIA_CONNECT_TIMEOUT_SECONDS",
  "NVIDIA_READ_TIMEOUT_SECONDS",
  "NVIDIA_MAX_RETRIES",
  "NVIDIA_MAX_CONCURRENT_REQUESTS",
  "NVIDIA_API_KEY",
  "NVIDIA_EMBEDDING_MODEL",
  "FINRAG_EMBEDDING_PROVIDER",
  "FINRAG_EMBEDDING_MODEL",
  "FINRAG_EMBEDDING_DEVICE",
  "FINRAG_EMBEDDING_MODEL_BATCH_SIZE",
  "FINRAG_EMBEDDING_BATCH_SIZE",
  "FINRAG_RERANKER_MODEL",
  "FINRAG_DATA_DIR",
  "FINRAG_DOCUMENT_STORAGE_BACKEND",
  "FINRAG_MAX_UPLOAD_MB",
  "FINRAG_WORKSPACE_STORAGE_QUOTA_MB",
  "FINRAG_DOCUMENT_RETENTION_DAYS",
  "R2_ACCOUNT_ID",
  "R2_BUCKET_NAME",
  "R2_ACCESS_KEY_ID",
  "R2_SECRET_ACCESS_KEY",
  "QDRANT_URL",
  "QDRANT_API_KEY",
  "QDRANT_COLLECTION",
  "QDRANT_TIMEOUT_SECONDS",
  "QDRANT_MAX_RETRIES",
  "FINRAG_MCP_ALLOW_SESSION_BEARER",
  "FINRAG_MCP_OAUTH_ISSUER",
  "FINRAG_MCP_OAUTH_RESOURCE",
  "FINRAG_MCP_OAUTH_INTROSPECTION_URL",
  "FINRAG_MCP_OAUTH_CLIENT_ID",
  "FINRAG_MCP_OAUTH_CLIENT_SECRET",
  "FINRAG_MCP_OAUTH_TIMEOUT_SECONDS",
  "RATE_LIMIT_REQUESTS",
  "RATE_LIMIT_WINDOW_SECONDS",
  "OTEL_EXPORTER_OTLP_ENDPOINT",
  "FINRAG_MODEL_PRICING_FILE",
] as const satisfies readonly (keyof Env)[];

export class FinragApiContainer extends DurableObject<Env> {
  private startup: Promise<void> | undefined;

  async fetch(request: Request): Promise<Response> {
    try {
      await this.ensureReady();
    } catch (error) {
      if (error instanceof ApiContainerUnavailable) {
        return new Response("FINRAG API is not ready", {
          status: 503,
          headers: { "Retry-After": "5" },
        });
      }
      throw error;
    }

    const container = this.ctx.container;
    if (!container) {
      throw new Error("FINRAG API container binding is unavailable");
    }

    const upstreamUrl = new URL(request.url);
    const originalHost = upstreamUrl.host;
    upstreamUrl.protocol = "http:";
    upstreamUrl.host = "container";
    const upstreamRequest = new Request(upstreamUrl, request);
    const headers = new Headers(upstreamRequest.headers);
    headers.delete("host");
    headers.set("x-forwarded-host", originalHost);
    headers.set("x-forwarded-proto", "https");
    const clientIp = request.headers.get("cf-connecting-ip");
    if (clientIp) {
      headers.set("x-forwarded-for", clientIp);
    }

    return container.getTcpPort(8000).fetch(new Request(upstreamRequest, { headers }));
  }

  private ensureReady(): Promise<void> {
    if (!this.startup) {
      this.startup = this.startAndWait().catch((error: unknown) => {
        this.startup = undefined;
        throw error;
      });
    }
    return this.startup;
  }

  private async startAndWait(): Promise<void> {
    const container = this.ctx.container;
    if (!container) {
      throw new Error("FINRAG API container binding is unavailable");
    }

    await container.setInactivityTimeout(5 * 60 * 1000);
    if (!container.running) {
      const containerEnv: Record<string, string> = {};
      for (const key of CONTAINER_ENV_KEYS) {
        const value = this.env[key];
        if (typeof value === "string" && value.length > 0) {
          containerEnv[key] = value;
        }
      }
      container.start({ env: containerEnv, enableInternet: true });
    }

    const port = container.getTcpPort(8000);
    for (let attempt = 0; attempt < 120; attempt += 1) {
      try {
        const response = await port.fetch("http://container/ready");
        if (response.ok) {
          return;
        }
      } catch {
        // The container may still be starting; retry without exposing internals.
      }
      await new Promise((resolve) => setTimeout(resolve, 500));
    }
    throw new ApiContainerUnavailable("FINRAG API did not become ready");
  }
}

export default {
  fetch(request: Request, env: Env): Promise<Response> {
    const instanceId = env.FINRAG_API.idFromName(getContainerInstanceName(request));
    return env.FINRAG_API.get(instanceId).fetch(request);
  },
} satisfies ExportedHandler<Env>;

function getContainerInstanceName(request: Request): string {
  const path = new URL(request.url).pathname;
  if (path === "/mcp" || path.startsWith("/mcp/")) {
    return "finrag-api-mcp";
  }

  const affinity = request.headers.get("cf-ray") ?? crypto.randomUUID();
  let hash = 2166136261;
  for (let index = 0; index < affinity.length; index += 1) {
    hash = Math.imul(hash ^ affinity.charCodeAt(index), 16777619);
  }
  return `finrag-api-${(hash >>> 0) % 8}`;
}
