export type WorkspaceRole = "OWNER" | "ADMIN" | "RESEARCHER" | "VIEWER";

export interface AuthenticatedUser {
  id: string;
  email: string;
  display_name: string;
}

export interface Workspace {
  id: string;
  name: string;
  slug: string;
  role: WorkspaceRole;
  created_at: string;
}

export interface WorkspaceMember {
  user_id: string;
  email: string;
  display_name: string;
  role: WorkspaceRole;
  joined_at: string;
}

export interface WorkspaceMemberList {
  members: WorkspaceMember[];
}

export interface WorkspaceInvitation {
  id: string;
  email: string;
  role: WorkspaceRole;
  expires_at: string;
}

export interface AuthSession {
  id: string;
  created_at: string;
  access_expires_at: string;
  expires_at: string;
  last_used_at: string | null;
  current: boolean;
}

export interface AuthSessionList {
  sessions: AuthSession[];
}

export type DocumentState =
  "UPLOADED" | "VALIDATING" | "QUEUED" | "PROCESSING" | "INDEXING" | "READY" | "FAILED";

export interface DocumentRecord {
  id: string;
  workspace_id: string;
  original_filename: string;
  media_type: string;
  status: DocumentState;
  current_version_id: string | null;
  version_number: number | null;
  checksum_sha256: string | null;
  byte_size: number | null;
  processing_job_id: string | null;
  processing_job_status: string | null;
  failure_reason: string | null;
  created_at: string;
  updated_at: string;
}

export interface DocumentList {
  items: DocumentRecord[];
  total: number;
  limit: number;
  offset: number;
}

export interface DocumentUpload {
  document: DocumentRecord;
  created: boolean;
}

export interface DocumentVersion {
  id: string;
  version_number: number;
  checksum_sha256: string;
  byte_size: number;
  created_at: string;
}

export interface DocumentVersionList {
  items: DocumentVersion[];
}

export interface DocumentDeletion {
  document_id: string;
  deleted_at: string;
  retention_until: string;
}

export interface EvidenceCitation {
  document_id: string;
  document_version_id: string;
  document_title: string;
  document_version: number;
  chunk_id: string;
  page_number: number;
  source_table_id: string | null;
  source_type: string;
  filename: string;
  section: string | null;
  content_hash: string;
}

export interface ResearchRequest {
  workspace_id: string;
  query: string;
  conversation_id?: string | null;
  document_ids?: string[];
}

export interface ResearchToolResult {
  status: "succeeded" | "insufficient_evidence";
  summary: string;
  data: Record<string, unknown>;
  citations: EvidenceCitation[];
  verified_citations: EvidenceCitation[];
  insufficient_evidence: boolean;
}

export interface ResearchToolExecution {
  tool_call_id: string;
  tool_name: string;
  status: "succeeded" | "insufficient_evidence" | "failed" | "rejected";
  arguments: Record<string, unknown>;
  result: ResearchToolResult | null;
  error_code: string | null;
  duration_ms: number;
}

export interface ResearchRunResult {
  conversation_id: string;
  status: "completed" | "insufficient_evidence" | "interrupted";
  answer: string | null;
  tool_history: ResearchToolExecution[];
  verified_citations: EvidenceCitation[];
  iterations: number;
  model_provider: string;
  model_name: string | null;
}

export interface ConversationSummary {
  id: string;
  workspace_id: string;
  title: string;
  created_at: string;
  updated_at: string;
}

export interface ConversationList {
  items: ConversationSummary[];
  limit: number;
  offset: number;
}

export interface ConversationMessage {
  id: string;
  role: "system" | "user" | "assistant" | "tool";
  content: string;
  sequence_number: number;
  created_at: string;
}

export interface StoredToolExecution {
  id: string;
  tool_name: string;
  status: "pending" | "running" | "succeeded" | "failed";
  arguments: Record<string, unknown>;
  result: Record<string, unknown> | null;
  duration_ms: number | null;
  created_at: string;
}

export interface ConversationDetail extends ConversationSummary {
  messages: ConversationMessage[];
  tool_executions: StoredToolExecution[];
}

export interface ResearchRead {
  research_id: string;
  conversation_id: string;
  workspace_id: string;
  status: "completed" | "insufficient_evidence" | "in_progress";
  answer: string | null;
  verified_citations: EvidenceCitation[];
}

export type ReportType =
  | "company_overview"
  | "annual_performance"
  | "quarterly_performance"
  | "ratio_analysis"
  | "profitability"
  | "cash_flow"
  | "balance_sheet"
  | "peer_comparison"
  | "earnings_call"
  | "risk_assessment"
  | "custom";
export type ReportFormat = "pdf" | "docx" | "xlsx";

export interface ReportFormatStatus {
  format: ReportFormat;
  byte_size: number | null;
  checksum_sha256: string | null;
}

export interface ReportRecord {
  id: string;
  workspace_id: string;
  conversation_id: string;
  title: string;
  report_type: ReportType;
  status: "queued" | "running" | "completed" | "failed";
  requested_formats: ReportFormat[];
  available_formats: ReportFormatStatus[];
  attempt_count: number;
  failure_code: string | null;
  created_at: string;
  generated_at: string | null;
}

export interface ReportList {
  items: ReportRecord[];
  limit: number;
  offset: number;
}

export interface ModelUsageBucket {
  provider: string;
  model: string;
  currency: string | null;
  request_count: number;
  input_tokens: number;
  output_tokens: number;
  unpriced_request_count: number;
  cost_total: string | number | null;
  average_latency_ms: string | number | null;
  pricing_status: "known" | "free" | "unknown";
}

export interface WorkspaceUsageSummary {
  workspace_id: string;
  since: string;
  request_count: number;
  input_tokens: number;
  output_tokens: number;
  total_tokens: number;
  unpriced_request_count: number;
  cost_total: string | number | null;
  currency: string | null;
  pricing_status: "known" | "free" | "unknown" | "partial" | "mixed_currency" | "no_usage";
  by_model: ModelUsageBucket[];
  by_session: {
    conversation_session_id: string;
    currency: string | null;
    request_count: number;
    input_tokens: number;
    output_tokens: number;
    unpriced_request_count: number;
    cost_total: string | number | null;
    pricing_status: "known" | "free" | "unknown";
  }[];
}

export interface ChatStreamHandlers {
  onToken: (token: string) => void;
  onComplete: (result: ResearchRunResult) => void;
  signal?: AbortSignal;
}

export interface ProviderHealth {
  provider: string;
  configured: boolean;
  healthy: boolean;
  model: string | null;
  latency_ms: number | null;
  error_code: string | null;
  checked_at: string;
}

export interface PasswordResetResult {
  message: string;
}

export interface MCPHealth {
  status: "ok";
  service: "finrag-mcp";
}

export class APIError extends Error {
  readonly status: number;
  readonly details: unknown;

  constructor(message: string, status: number, details?: unknown) {
    super(message);
    this.name = "APIError";
    this.status = status;
    this.details = details;
  }
}

const API_BASE = (process.env.NEXT_PUBLIC_FINRAG_API_URL ?? "http://localhost:8000").replace(
  /\/+$/,
  "",
);

interface RequestOptions {
  retrySession?: boolean;
}

function csrfCookie(): string | null {
  if (typeof document === "undefined") return null;
  const entry = document.cookie.split("; ").find((cookie) => cookie.startsWith("finrag_csrf="));
  if (!entry) return null;
  return decodeURIComponent(entry.slice("finrag_csrf=".length));
}

async function responseDetails(response: Response): Promise<unknown> {
  const contentType = response.headers.get("content-type") ?? "";
  if (contentType.includes("application/json")) {
    try {
      return await response.json();
    } catch {
      return undefined;
    }
  }
  try {
    return await response.text();
  } catch {
    return undefined;
  }
}

function errorMessage(details: unknown, fallback: string): string {
  if (typeof details === "string" && details.trim()) return details;
  if (details && typeof details === "object" && "detail" in details) {
    const detail = details.detail;
    if (typeof detail === "string") return detail;
    if (Array.isArray(detail)) {
      return detail
        .map((item) => {
          if (item && typeof item === "object" && "msg" in item) return String(item.msg);
          return "Invalid request value";
        })
        .join("; ");
    }
  }
  return fallback;
}

async function refreshSession(): Promise<boolean> {
  const token = csrfCookie();
  if (!token) return false;
  let response: Response;
  try {
    response = await fetch(`${API_BASE}/api/v1/auth/refresh`, {
      method: "POST",
      credentials: "include",
      headers: { "X-CSRF-Token": token },
    });
  } catch (error) {
    if (error instanceof TypeError) {
      throw new APIError("The FINRAG API could not be reached.", 0);
    }
    throw error;
  }
  if (response.status === 401 || response.status === 403) return false;
  if (!response.ok) {
    const details = await responseDetails(response);
    throw new APIError(
      errorMessage(details, "The session could not be refreshed."),
      response.status,
      details,
    );
  }
  return true;
}

async function request<T>(
  path: string,
  init: RequestInit = {},
  options: RequestOptions = {},
): Promise<T> {
  const { retrySession = true } = options;
  const headers = new Headers(init.headers);
  if (init.body && !(init.body instanceof FormData) && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }
  let response: Response;
  try {
    response = await fetch(`${API_BASE}${path}`, {
      ...init,
      headers,
      credentials: "include",
    });
  } catch (error) {
    if (error instanceof TypeError) {
      throw new APIError("The FINRAG API could not be reached. Check the API connection.", 0);
    }
    throw error;
  }
  if (response.status === 401 && retrySession) {
    if (await refreshSession()) return request<T>(path, init, { retrySession: false });
  }
  if (!response.ok) {
    const details = await responseDetails(response);
    throw new APIError(
      errorMessage(details, `Request failed (${response.status}).`),
      response.status,
      details,
    );
  }
  if (response.status === 204) return undefined as T;
  try {
    return (await response.json()) as T;
  } catch {
    throw new APIError("The API returned an unreadable response.", response.status);
  }
}

async function requestBlob(path: string, retrySession = true): Promise<Blob> {
  let response: Response;
  try {
    response = await fetch(`${API_BASE}${path}`, { credentials: "include" });
  } catch (error) {
    if (error instanceof TypeError) {
      throw new APIError("The FINRAG API could not be reached. Check the API connection.", 0);
    }
    throw error;
  }
  if (response.status === 401 && retrySession && (await refreshSession())) {
    return requestBlob(path, false);
  }
  if (!response.ok) {
    const details = await responseDetails(response);
    throw new APIError(
      errorMessage(details, `Request failed (${response.status}).`),
      response.status,
      details,
    );
  }
  return response.blob();
}

function isResearchRunResult(value: unknown): value is ResearchRunResult {
  if (!value || typeof value !== "object") return false;
  const result = value as Partial<ResearchRunResult>;
  return (
    typeof result.conversation_id === "string" &&
    (result.status === "completed" ||
      result.status === "insufficient_evidence" ||
      result.status === "interrupted") &&
    Array.isArray(result.tool_history) &&
    Array.isArray(result.verified_citations)
  );
}

async function streamChat(
  body: ResearchRequest,
  handlers: ChatStreamHandlers,
  retrySession = true,
): Promise<void> {
  let token = csrfCookie();
  if (!token) token = (await request<{ csrf_token: string }>("/api/v1/auth/csrf")).csrf_token;
  let response: Response;
  try {
    response = await fetch(`${API_BASE}/api/v1/chat/stream`, {
      method: "POST",
      credentials: "include",
      signal: handlers.signal,
      headers: {
        "Content-Type": "application/json",
        "X-CSRF-Token": token,
        Accept: "text/event-stream",
      },
      body: JSON.stringify(body),
    });
  } catch (error) {
    if (error instanceof TypeError) {
      throw new APIError("The FINRAG API could not be reached. Check the API connection.", 0);
    }
    throw error;
  }
  if (response.status === 401 && retrySession && (await refreshSession())) {
    return streamChat(body, handlers, false);
  }
  if (!response.ok) {
    const details = await responseDetails(response);
    throw new APIError(
      errorMessage(details, `Research failed (${response.status}).`),
      response.status,
      details,
    );
  }
  if (!response.body)
    throw new APIError("The API did not open a research stream.", response.status);

  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  let eventName = "message";
  let dataLines: string[] = [];
  let completed = false;

  function dispatchEvent(): void {
    if (dataLines.length === 0) {
      eventName = "message";
      return;
    }
    let payload: unknown;
    try {
      payload = JSON.parse(dataLines.join("\n"));
    } catch {
      throw new APIError("The API sent an invalid research event.", response.status);
    }
    if (eventName === "token") {
      if (
        !payload ||
        typeof payload !== "object" ||
        !("token" in payload) ||
        typeof payload.token !== "string"
      ) {
        throw new APIError("The API sent an invalid research token.", response.status);
      }
      handlers.onToken(payload.token);
    } else if (eventName === "complete") {
      if (!isResearchRunResult(payload)) {
        throw new APIError("The API sent an invalid research result.", response.status);
      }
      completed = true;
      handlers.onComplete(payload);
    } else if (eventName === "error") {
      const error =
        payload && typeof payload === "object" && "detail" in payload
          ? String(payload.detail)
          : "Research could not be completed.";
      throw new APIError(error, 500, payload);
    }
    eventName = "message";
    dataLines = [];
  }

  function consumeLine(line: string): void {
    if (line === "") {
      dispatchEvent();
    } else if (line.startsWith(":")) {
      return;
    } else if (line.startsWith("event:")) {
      eventName = line.slice(6).trim();
    } else if (line.startsWith("data:")) {
      dataLines.push(line.slice(5).trimStart());
    }
  }

  try {
    while (true) {
      const { done, value } = await reader.read();
      buffer += decoder.decode(value, { stream: !done });
      let newline = buffer.indexOf("\n");
      while (newline >= 0) {
        consumeLine(buffer.slice(0, newline).replace(/\r$/, ""));
        buffer = buffer.slice(newline + 1);
        newline = buffer.indexOf("\n");
      }
      if (done) break;
    }
    if (buffer) consumeLine(buffer.replace(/\r$/, ""));
    dispatchEvent();
  } finally {
    reader.releaseLock();
  }
  if (!completed)
    throw new APIError("The research stream ended before completion.", response.status);
}

async function mutation<T>(
  path: string,
  method: "POST" | "PATCH" | "DELETE",
  body?: unknown,
): Promise<T> {
  let token = csrfCookie();
  if (!token) {
    const response = await request<{ csrf_token: string }>("/api/v1/auth/csrf");
    token = response.csrf_token;
  }
  const headers = new Headers({ "X-CSRF-Token": token });
  const init: RequestInit = { method, headers };
  if (body !== undefined) init.body = JSON.stringify(body);
  return request<T>(path, init);
}

function uploadOnce(
  workspaceId: string,
  file: File,
  idempotencyKey: string,
  onProgress: (progress: number) => void,
): Promise<DocumentUpload> {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open("POST", `${API_BASE}/api/v1/workspaces/${encodeURIComponent(workspaceId)}/documents`);
    xhr.withCredentials = true;
    xhr.setRequestHeader("Idempotency-Key", idempotencyKey);
    const token = csrfCookie();
    if (token) xhr.setRequestHeader("X-CSRF-Token", token);
    xhr.upload.onprogress = (event) => {
      if (event.lengthComputable) onProgress(Math.round((event.loaded / event.total) * 100));
    };
    xhr.onerror = () => reject(new APIError("The upload could not reach the FINRAG API.", 0));
    xhr.onload = () => {
      let payload: unknown;
      try {
        payload = JSON.parse(xhr.responseText);
      } catch {
        payload = xhr.responseText;
      }
      if (xhr.status < 200 || xhr.status >= 300) {
        reject(
          new APIError(
            errorMessage(payload, `Upload failed (${xhr.status}).`),
            xhr.status,
            payload,
          ),
        );
        return;
      }
      resolve(payload as DocumentUpload);
    };
    const form = new FormData();
    form.append("file", file);
    xhr.send(form);
  });
}

async function uploadDocument(
  workspaceId: string,
  file: File,
  onProgress: (progress: number) => void,
): Promise<DocumentUpload> {
  if (!csrfCookie()) await request<{ csrf_token: string }>("/api/v1/auth/csrf");
  const idempotencyKey = crypto.randomUUID();
  try {
    return await uploadOnce(workspaceId, file, idempotencyKey, onProgress);
  } catch (error) {
    if (error instanceof APIError && error.status === 401 && (await refreshSession())) {
      return uploadOnce(workspaceId, file, idempotencyKey, onProgress);
    }
    throw error;
  }
}

export const api = {
  auth: {
    me: () => request<AuthenticatedUser>("/api/v1/auth/me"),
    login: (email: string, password: string) =>
      request<{ user: AuthenticatedUser; access_expires_at: string }>(
        "/api/v1/auth/login",
        {
          method: "POST",
          body: JSON.stringify({ email, password }),
        },
        { retrySession: false },
      ),
    register: (email: string, displayName: string, password: string) =>
      request<{ message: string }>(
        "/api/v1/auth/register",
        {
          method: "POST",
          body: JSON.stringify({ email, display_name: displayName, password }),
        },
        { retrySession: false },
      ),
    requestPasswordReset: (email: string) =>
      request<PasswordResetResult>(
        "/api/v1/auth/password-reset/request",
        {
          method: "POST",
          body: JSON.stringify({ email }),
        },
        { retrySession: false },
      ),
    applyPasswordReset: (token: string, newPassword: string) =>
      request<PasswordResetResult>(
        "/api/v1/auth/password-reset/apply",
        {
          method: "POST",
          body: JSON.stringify({ token, new_password: newPassword }),
        },
        { retrySession: false },
      ),
    logout: () => mutation<{ message: string }>("/api/v1/auth/logout", "POST"),
    sessions: () => request<AuthSessionList>("/api/v1/auth/sessions"),
    revokeSession: (sessionId: string) =>
      mutation<{ message: string }>(
        `/api/v1/auth/sessions/${encodeURIComponent(sessionId)}`,
        "DELETE",
      ),
    workspaces: async () =>
      (await request<{ workspaces: Workspace[] }>("/api/v1/auth/workspaces")).workspaces,
    createWorkspace: (name: string, slug: string) =>
      mutation<Workspace>("/api/v1/auth/workspaces", "POST", { name, slug }),
    members: (workspaceId: string) =>
      request<WorkspaceMemberList>(
        `/api/v1/auth/workspaces/${encodeURIComponent(workspaceId)}/members`,
      ),
    inviteMember: (workspaceId: string, email: string, role: WorkspaceRole) =>
      mutation<WorkspaceInvitation>(
        `/api/v1/auth/workspaces/${encodeURIComponent(workspaceId)}/invitations`,
        "POST",
        { email, role },
      ),
    changeMemberRole: (workspaceId: string, userId: string, role: WorkspaceRole) =>
      mutation<{ message: string }>(
        `/api/v1/auth/workspaces/${encodeURIComponent(workspaceId)}/members/${encodeURIComponent(userId)}`,
        "PATCH",
        { role },
      ),
    removeMember: (workspaceId: string, userId: string) =>
      mutation<{ message: string }>(
        `/api/v1/auth/workspaces/${encodeURIComponent(workspaceId)}/members/${encodeURIComponent(userId)}`,
        "DELETE",
      ),
  },
  documents: {
    list: (workspaceId: string, limit = 100, offset = 0) =>
      request<DocumentList>(
        `/api/v1/workspaces/${encodeURIComponent(workspaceId)}/documents?limit=${limit}&offset=${offset}`,
      ),
    upload: uploadDocument,
    versions: (workspaceId: string, documentId: string) =>
      request<DocumentVersionList>(
        `/api/v1/workspaces/${encodeURIComponent(workspaceId)}/documents/${encodeURIComponent(documentId)}/versions`,
      ),
    download: (workspaceId: string, documentId: string) =>
      requestBlob(
        `/api/v1/workspaces/${encodeURIComponent(workspaceId)}/documents/${encodeURIComponent(documentId)}/download`,
      ),
    remove: (workspaceId: string, documentId: string) =>
      mutation<DocumentDeletion>(
        `/api/v1/workspaces/${encodeURIComponent(workspaceId)}/documents/${encodeURIComponent(documentId)}`,
        "DELETE",
      ),
    retry: (workspaceId: string, documentId: string) =>
      mutation<DocumentRecord>(
        `/api/v1/workspaces/${encodeURIComponent(workspaceId)}/documents/${encodeURIComponent(documentId)}/retry`,
        "POST",
      ),
  },
  providers: {
    nvidiaHealth: () => request<ProviderHealth>("/api/v1/providers/nvidia/health"),
  },
  usage: {
    workspace: (workspaceId: string, days = 30) =>
      request<WorkspaceUsageSummary>(
        `/api/v1/workspaces/${encodeURIComponent(workspaceId)}/usage?days=${days}`,
      ),
  },
  mcp: {
    health: () => request<MCPHealth>("/mcp/health"),
  },
  research: {
    run: (body: ResearchRequest) => mutation<ResearchRunResult>("/api/v1/research", "POST", body),
    stream: streamChat,
    conversations: (workspaceId: string, limit = 100, offset = 0) => {
      const params = new URLSearchParams({
        workspace_id: workspaceId,
        limit: String(limit),
        offset: String(offset),
      });
      return request<ConversationList>(`/api/v1/conversations?${params}`);
    },
    conversation: (workspaceId: string, conversationId: string) => {
      const params = new URLSearchParams({ workspace_id: workspaceId });
      return request<ConversationDetail>(
        `/api/v1/conversations/${encodeURIComponent(conversationId)}?${params}`,
      );
    },
    deleteConversation: (workspaceId: string, conversationId: string) => {
      const params = new URLSearchParams({ workspace_id: workspaceId });
      return mutation<void>(
        `/api/v1/conversations/${encodeURIComponent(conversationId)}?${params}`,
        "DELETE",
      );
    },
    result: (workspaceId: string, researchId: string) => {
      const params = new URLSearchParams({ workspace_id: workspaceId });
      return request<ResearchRead>(`/api/v1/research/${encodeURIComponent(researchId)}?${params}`);
    },
  },
  reports: {
    list: (workspaceId: string, limit = 50, offset = 0) =>
      request<ReportList>(
        `/api/v1/workspaces/${encodeURIComponent(workspaceId)}/reports?limit=${limit}&offset=${offset}`,
      ),
    create: (
      workspaceId: string,
      conversationId: string,
      options: {
        title: string;
        report_type: ReportType;
        formats: ReportFormat[];
        custom_focus?: string | null;
      },
    ) =>
      mutation<ReportRecord>(
        `/api/v1/workspaces/${encodeURIComponent(workspaceId)}/reports`,
        "POST",
        { conversation_id: conversationId, options },
      ),
    retry: (workspaceId: string, reportId: string) =>
      mutation<ReportRecord>(
        `/api/v1/workspaces/${encodeURIComponent(workspaceId)}/reports/${encodeURIComponent(reportId)}/retry`,
        "POST",
      ),
    download: (workspaceId: string, reportId: string, format: ReportFormat) =>
      requestBlob(
        `/api/v1/workspaces/${encodeURIComponent(workspaceId)}/reports/${encodeURIComponent(reportId)}/download/${format}`,
      ),
  },
};

export function apiBaseUrl(): string {
  return API_BASE;
}

export function getErrorMessage(error: unknown): string {
  if (error instanceof APIError) return error.message;
  if (error instanceof Error) return error.message;
  return "An unexpected error occurred.";
}
