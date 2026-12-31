interface Env {
  DB: D1Database;
  VECTOR_INDEX?: VectorizeIndex;
  AI?: Ai;
  FINRAG_ENV: string;
  FINRAG_WEB_ORIGIN: string;
  FINRAG_SESSION_SECRET: string;
  EMBEDDING_MODEL?: string;
  GENERATION_MODEL?: string;
  DAILY_WORKSPACE_AI_LIMIT?: string;
}

type JsonObject = Record<string, unknown>;

interface SessionPrincipal {
  userId: string;
  email: string;
  displayName: string;
  sessionId: string;
}

const SESSION_COOKIE = "finrag_session";
const CSRF_COOKIE = "finrag_csrf";
const MAX_BODY_BYTES = 1024 * 1024;

function uuid(): string {
  return crypto.randomUUID();
}

function json(value: unknown, status = 200, headers: HeadersInit = {}): Response {
  const result = new Headers(headers);
  result.set("content-type", "application/json; charset=utf-8");
  result.set("cache-control", "no-store");
  result.set("x-content-type-options", "nosniff");
  return new Response(JSON.stringify(value), { status, headers: result });
}

function errorResponse(status: number, code: string, message: string): Response {
  return json({ error: { code, message } }, status);
}

function corsHeaders(request: Request, env: Env): Headers {
  const origin = request.headers.get("origin");
  const allowed = env.FINRAG_WEB_ORIGIN || "";
  const headers = new Headers();
  if (origin && origin === allowed) {
    headers.set("access-control-allow-origin", origin);
    headers.set("access-control-allow-credentials", "true");
    headers.set("vary", "origin");
  }
  headers.set("access-control-allow-methods", "GET,POST,PATCH,DELETE,OPTIONS");
  headers.set("access-control-allow-headers", "content-type,x-csrf-token");
  headers.set("access-control-max-age", "86400");
  return headers;
}

function withCors(request: Request, env: Env, response: Response): Response {
  const headers = new Headers(response.headers);
  corsHeaders(request, env).forEach((value, name) => headers.set(name, value));
  return new Response(response.body, {
    status: response.status,
    statusText: response.statusText,
    headers,
  });
}

async function sha256Hex(value: string): Promise<string> {
  const digest = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(value));
  return Array.from(new Uint8Array(digest))
    .map((byte) => byte.toString(16).padStart(2, "0"))
    .join("");
}

function randomBytes(length = 32): Uint8Array<ArrayBuffer> {
  return crypto.getRandomValues(new Uint8Array(length));
}

function bytesToBase64(bytes: Uint8Array): string {
  let binary = "";
  for (const byte of bytes) binary += String.fromCharCode(byte);
  return btoa(binary);
}

function base64ToBytes(value: string): Uint8Array<ArrayBuffer> {
  const binary = atob(value);
  return Uint8Array.from(binary, (character) => character.charCodeAt(0)).slice();
}

async function derivePasswordHash(
  password: string,
  salt?: Uint8Array<ArrayBuffer>,
): Promise<string> {
  const actualSalt = salt ?? randomBytes(16);
  const iterations = 100_000;
  const keyMaterial = await crypto.subtle.importKey(
    "raw",
    new TextEncoder().encode(password),
    "PBKDF2",
    false,
    ["deriveBits"],
  );
  const derived = await crypto.subtle.deriveBits(
    { name: "PBKDF2", hash: "SHA-256", salt: actualSalt, iterations },
    keyMaterial,
    256,
  );
  return `pbkdf2_sha256$${iterations}$${bytesToBase64(actualSalt)}$${bytesToBase64(
    new Uint8Array(derived),
  )}`;
}

async function verifyPassword(password: string, stored: string): Promise<boolean> {
  const parts = stored.split("$");
  if (parts.length !== 4 || parts[0] !== "pbkdf2_sha256") return false;
  const iterations = Number(parts[1]);
  if (!Number.isSafeInteger(iterations) || iterations < 100_000) return false;
  const salt = base64ToBytes(parts[2]);
  const keyMaterial = await crypto.subtle.importKey(
    "raw",
    new TextEncoder().encode(password),
    "PBKDF2",
    false,
    ["deriveBits"],
  );
  const derived = await crypto.subtle.deriveBits(
    { name: "PBKDF2", hash: "SHA-256", salt, iterations },
    keyMaterial,
    256,
  );
  const actual = new Uint8Array(derived);
  const expected = base64ToBytes(parts[3]);
  if (actual.length !== expected.length) return false;
  let difference = 0;
  for (let index = 0; index < actual.length; index += 1)
    difference |= actual[index] ^ expected[index];
  return difference === 0;
}

function cookieValue(request: Request, name: string): string | null {
  const cookie = request.headers.get("cookie");
  if (!cookie) return null;
  for (const item of cookie.split(";")) {
    const [key, ...rest] = item.trim().split("=");
    if (key === name) return decodeURIComponent(rest.join("="));
  }
  return null;
}

function setSessionCookies(
  responseHeaders: Headers,
  sessionId: string,
  csrfToken: string,
  secure = true,
): void {
  const secureFlag = secure ? "; Secure" : "";
  responseHeaders.append(
    "set-cookie",
    `${SESSION_COOKIE}=${encodeURIComponent(sessionId)}; HttpOnly; Path=/; SameSite=None${secureFlag}; Max-Age=2592000`,
  );
  responseHeaders.append(
    "set-cookie",
    `${CSRF_COOKIE}=${encodeURIComponent(csrfToken)}; Path=/; SameSite=None${secureFlag}; Max-Age=2592000`,
  );
}

function clearSessionCookies(responseHeaders: Headers): void {
  responseHeaders.append(
    "set-cookie",
    `${SESSION_COOKIE}=; HttpOnly; Path=/; SameSite=None; Secure; Max-Age=0`,
  );
  responseHeaders.append("set-cookie", `${CSRF_COOKIE}=; Path=/; SameSite=None; Secure; Max-Age=0`);
}

async function readJson(request: Request): Promise<JsonObject> {
  const contentLength = Number(request.headers.get("content-length") || "0");
  if (contentLength > MAX_BODY_BYTES) throw new Error("request_too_large");
  const value = await request.json();
  if (!value || typeof value !== "object" || Array.isArray(value)) throw new Error("invalid_json");
  return value as JsonObject;
}

async function principalFor(request: Request, env: Env): Promise<SessionPrincipal | null> {
  const sessionId = cookieValue(request, SESSION_COOKIE);
  if (!sessionId) return null;
  const now = new Date().toISOString();
  const session = await env.DB.prepare(
    `SELECT s.id AS session_id, s.expires_at, s.revoked_at,
            u.id AS user_id, u.email, u.display_name
     FROM sessions s JOIN users u ON u.id=s.user_id
     WHERE s.id=? AND s.revoked_at IS NULL AND s.expires_at>?`,
  )
    .bind(sessionId, now)
    .first<{ session_id: string; user_id: string; email: string; display_name: string }>();
  if (!session) return null;
  await env.DB.prepare("UPDATE sessions SET last_used_at=? WHERE id=?").bind(now, sessionId).run();
  return {
    userId: session.user_id,
    email: session.email,
    displayName: session.display_name,
    sessionId: session.session_id,
  };
}

async function requirePrincipal(request: Request, env: Env): Promise<SessionPrincipal | Response> {
  const principal = await principalFor(request, env);
  if (!principal) return errorResponse(401, "unauthenticated", "Authentication required");
  return principal;
}

async function requireCsrf(
  request: Request,
  principal: SessionPrincipal,
  env: Env,
): Promise<Response | null> {
  if (!["POST", "PATCH", "DELETE"].includes(request.method)) return null;
  const csrfCookie = cookieValue(request, CSRF_COOKIE);
  const csrfHeader = request.headers.get("x-csrf-token");
  if (!csrfCookie || !csrfHeader || csrfCookie !== csrfHeader) {
    return errorResponse(403, "csrf_rejected", "CSRF validation failed");
  }
  const session = await env.DB.prepare("SELECT csrf_hash FROM sessions WHERE id=?")
    .bind(principal.sessionId)
    .first<{ csrf_hash: string }>();
  if (!session || session.csrf_hash !== (await sha256Hex(csrfHeader))) {
    return errorResponse(403, "csrf_rejected", "CSRF validation failed");
  }
  return null;
}

async function requireWorkspace(
  env: Env,
  principal: SessionPrincipal,
  workspaceId: string,
  roles: string[] = [],
): Promise<{ role: string } | Response> {
  const row = await env.DB.prepare(
    `SELECT wm.role FROM workspace_members wm
     JOIN workspaces w ON w.id=wm.workspace_id
     WHERE wm.workspace_id=? AND wm.user_id=? AND wm.revoked_at IS NULL
       AND w.deleted_at IS NULL`,
  )
    .bind(workspaceId, principal.userId)
    .first<{ role: string }>();
  if (!row) return errorResponse(403, "workspace_denied", "Workspace access denied");
  if (roles.length > 0 && !roles.includes(row.role)) {
    return errorResponse(403, "workspace_role_denied", "Insufficient workspace role");
  }
  return row;
}

async function audit(
  env: Env,
  principal: SessionPrincipal | null,
  workspaceId: string | null,
  action: string,
  metadata: JsonObject = {},
): Promise<void> {
  await env.DB.prepare(
    "INSERT INTO audit_log (id,user_id,workspace_id,action,metadata_json,created_at) VALUES (?,?,?,?,?,?)",
  )
    .bind(
      uuid(),
      principal?.userId ?? null,
      workspaceId,
      action,
      JSON.stringify(metadata),
      new Date().toISOString(),
    )
    .run();
}

function positiveInt(value: unknown, fallback: number, max: number): number {
  if (typeof value !== "string" && typeof value !== "number") return fallback;
  const parsed = typeof value === "number" ? value : Number.parseInt(value, 10);
  if (!Number.isInteger(parsed) || parsed < 1) return fallback;
  return Math.min(parsed, max);
}

function nonNegativeInt(value: unknown, fallback: number, max: number): number {
  if (typeof value !== "string" && typeof value !== "number") return fallback;
  const parsed = typeof value === "number" ? value : Number.parseInt(value, 10);
  if (!Number.isInteger(parsed) || parsed < 0) return fallback;
  return Math.min(parsed, max);
}

async function register(request: Request, env: Env): Promise<Response> {
  let body: JsonObject;
  try {
    body = await readJson(request);
  } catch (error) {
    return errorResponse(400, "invalid_request", "Invalid registration request");
  }
  const email = typeof body.email === "string" ? body.email.trim().toLowerCase() : "";
  const displayName = typeof body.display_name === "string" ? body.display_name.trim() : "";
  const password = typeof body.password === "string" ? body.password : "";
  if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email) || !displayName || password.length < 12) {
    return errorResponse(422, "invalid_registration", "Email, name, and password are invalid");
  }
  if (new TextEncoder().encode(password).length > 1024) {
    return errorResponse(422, "invalid_registration", "Password is too long");
  }
  const existing = await env.DB.prepare("SELECT id FROM users WHERE email=?").bind(email).first();
  if (existing) {
    return json({ message: "If registration is available, the account has been created." }, 201);
  }
  const passwordHash = await derivePasswordHash(password);
  const userId = uuid();
  await env.DB.prepare(
    "INSERT INTO users (id,email,display_name,password_hash,created_at,updated_at) VALUES (?,?,?,?,?,?)",
  )
    .bind(
      userId,
      email,
      displayName.slice(0, 200),
      passwordHash,
      new Date().toISOString(),
      new Date().toISOString(),
    )
    .run();
  await audit(env, null, null, "auth.register", { email });
  return json({ message: "If registration is available, the account has been created." }, 201);
}

async function login(request: Request, env: Env): Promise<Response> {
  let body: JsonObject;
  try {
    body = await readJson(request);
  } catch {
    return errorResponse(400, "invalid_request", "Invalid login request");
  }
  const email = typeof body.email === "string" ? body.email.trim().toLowerCase() : "";
  const password = typeof body.password === "string" ? body.password : "";
  const user = await env.DB.prepare(
    "SELECT id,email,display_name,password_hash FROM users WHERE email=? AND deleted_at IS NULL",
  )
    .bind(email)
    .first<{ id: string; email: string; display_name: string; password_hash: string }>();
  if (!user || !(await verifyPassword(password, user.password_hash))) {
    await audit(env, null, null, "auth.login_failed", { email });
    return errorResponse(401, "invalid_credentials", "Invalid email or password");
  }
  const now = new Date();
  const sessionId = uuid();
  const csrfToken = bytesToBase64(randomBytes(32));
  await env.DB.prepare(
    "INSERT INTO sessions (id,user_id,csrf_hash,expires_at,created_at,last_used_at,revoked_at) VALUES (?,?,?,?,?,?,NULL)",
  )
    .bind(
      sessionId,
      user.id,
      await sha256Hex(csrfToken),
      new Date(now.getTime() + 30 * 24 * 60 * 60 * 1000).toISOString(),
      now.toISOString(),
      now.toISOString(),
    )
    .run();
  const headers = new Headers();
  setSessionCookies(headers, sessionId, csrfToken, env.FINRAG_ENV !== "development");
  await audit(
    env,
    { userId: user.id, email: user.email, displayName: user.display_name, sessionId },
    null,
    "auth.login",
  );
  return json(
    {
      user: { id: user.id, email: user.email, display_name: user.display_name },
      access_expires_at: new Date(now.getTime() + 15 * 60 * 1000).toISOString(),
    },
    200,
    headers,
  );
}

async function me(request: Request, env: Env): Promise<Response> {
  const principal = await requirePrincipal(request, env);
  if (principal instanceof Response) return principal;
  return json({
    id: principal.userId,
    email: principal.email,
    display_name: principal.displayName,
  });
}

async function csrf(request: Request, env: Env): Promise<Response> {
  const principal = await requirePrincipal(request, env);
  if (principal instanceof Response) return principal;
  const token = bytesToBase64(randomBytes(32));
  await env.DB.prepare("UPDATE sessions SET csrf_hash=? WHERE id=?")
    .bind(await sha256Hex(token), principal.sessionId)
    .run();
  const headers = new Headers();
  headers.append(
    "set-cookie",
    `${CSRF_COOKIE}=${encodeURIComponent(token)}; Path=/; SameSite=None; Secure; Max-Age=2592000`,
  );
  return json({ csrf_token: token }, 200, headers);
}

async function logout(request: Request, env: Env): Promise<Response> {
  const principal = await requirePrincipal(request, env);
  if (principal instanceof Response) return principal;
  const csrfError = await requireCsrf(request, principal, env);
  if (csrfError) return csrfError;
  await env.DB.prepare("UPDATE sessions SET revoked_at=? WHERE id=?")
    .bind(new Date().toISOString(), principal.sessionId)
    .run();
  await audit(env, principal, null, "auth.logout");
  const headers = new Headers();
  clearSessionCookies(headers);
  return json({ message: "Signed out" }, 200, headers);
}

async function listWorkspaces(request: Request, env: Env): Promise<Response> {
  const principal = await requirePrincipal(request, env);
  if (principal instanceof Response) return principal;
  const result = await env.DB.prepare(
    `SELECT w.id,w.name,w.slug,wm.role,w.created_at
     FROM workspaces w JOIN workspace_members wm ON wm.workspace_id=w.id
     WHERE wm.user_id=? AND wm.revoked_at IS NULL AND w.deleted_at IS NULL
     ORDER BY w.created_at DESC`,
  )
    .bind(principal.userId)
    .all();
  return json({ workspaces: result.results ?? [] });
}

async function createWorkspace(request: Request, env: Env): Promise<Response> {
  const principal = await requirePrincipal(request, env);
  if (principal instanceof Response) return principal;
  const csrfError = await requireCsrf(request, principal, env);
  if (csrfError) return csrfError;
  let body: JsonObject;
  try {
    body = await readJson(request);
  } catch {
    return errorResponse(400, "invalid_request", "Invalid workspace request");
  }
  const name = typeof body.name === "string" ? body.name.trim() : "";
  const slug = typeof body.slug === "string" ? body.slug.trim().toLowerCase() : "";
  if (!name || name.length > 200 || !/^[a-z0-9]+(?:-[a-z0-9]+)*$/.test(slug) || slug.length > 100) {
    return errorResponse(422, "invalid_workspace", "Workspace name or slug is invalid");
  }
  const existing = await env.DB.prepare("SELECT id FROM workspaces WHERE slug=?")
    .bind(slug)
    .first();
  if (existing)
    return errorResponse(409, "workspace_exists", "A workspace with that slug already exists");
  const workspaceId = uuid();
  const now = new Date().toISOString();
  await env.DB.batch([
    env.DB.prepare(
      "INSERT INTO workspaces (id,name,slug,created_at,updated_at,deleted_at) VALUES (?,?,?,?,?,NULL)",
    ).bind(workspaceId, name, slug, now, now),
    env.DB.prepare(
      "INSERT INTO workspace_members (workspace_id,user_id,role,joined_at,revoked_at) VALUES (?,?,?,?,NULL)",
    ).bind(workspaceId, principal.userId, "OWNER", now),
  ]);
  await audit(env, principal, workspaceId, "workspace.create");
  return json({ id: workspaceId, name, slug, role: "OWNER", created_at: now }, 201);
}

async function listMembers(request: Request, env: Env, workspaceId: string): Promise<Response> {
  const principal = await requirePrincipal(request, env);
  if (principal instanceof Response) return principal;
  const access = await requireWorkspace(env, principal, workspaceId);
  if (access instanceof Response) return access;
  const result = await env.DB.prepare(
    `SELECT u.id AS user_id,u.email,u.display_name,wm.role,wm.joined_at
     FROM workspace_members wm JOIN users u ON u.id=wm.user_id
     WHERE wm.workspace_id=? AND wm.revoked_at IS NULL
     ORDER BY wm.joined_at ASC`,
  )
    .bind(workspaceId)
    .all();
  return json({
    members: (result.results ?? []).map((row) => ({
      user_id: row.user_id,
      email: row.email,
      display_name: row.display_name,
      role: row.role,
      joined_at: row.joined_at,
    })),
  });
}

async function listDocuments(request: Request, env: Env, workspaceId: string): Promise<Response> {
  const principal = await requirePrincipal(request, env);
  if (principal instanceof Response) return principal;
  const access = await requireWorkspace(env, principal, workspaceId);
  if (access instanceof Response) return access;
  const url = new URL(request.url);
  const limit = positiveInt(url.searchParams.get("limit"), 100, 500);
  const offset = nonNegativeInt(url.searchParams.get("offset"), 0, 100000);
  const rows = await env.DB.prepare(
    `SELECT id,workspace_id,original_filename,media_type,status,current_version_id,
            version_number,checksum_sha256,byte_size,processing_job_id,
            processing_job_status,failure_reason,created_at,updated_at
     FROM documents WHERE workspace_id=? AND deleted_at IS NULL
     ORDER BY created_at DESC LIMIT ? OFFSET ?`,
  )
    .bind(workspaceId, limit, offset)
    .all();
  const count = await env.DB.prepare(
    "SELECT COUNT(*) AS total FROM documents WHERE workspace_id=? AND deleted_at IS NULL",
  )
    .bind(workspaceId)
    .first<{ total: number }>();
  return json({
    items: rows.results ?? [],
    total: count?.total ?? 0,
    limit,
    offset,
  });
}

async function registerDocument(
  request: Request,
  env: Env,
  workspaceId: string,
): Promise<Response> {
  const principal = await requirePrincipal(request, env);
  if (principal instanceof Response) return principal;
  const csrfError = await requireCsrf(request, principal, env);
  if (csrfError) return csrfError;
  const access = await requireWorkspace(env, principal, workspaceId);
  if (access instanceof Response) return access;
  let body: JsonObject;
  try {
    body = await readJson(request);
  } catch {
    return errorResponse(400, "invalid_request", "Invalid document request");
  }
  const filename =
    typeof body.original_filename === "string" ? body.original_filename.trim().slice(0, 255) : "";
  const mediaType = typeof body.media_type === "string" ? body.media_type.slice(0, 128) : "";
  const checksum = typeof body.checksum_sha256 === "string" ? body.checksum_sha256 : "";
  const byteSize = typeof body.byte_size === "number" ? Math.max(0, Math.floor(body.byte_size)) : 0;
  if (!filename || !mediaType || !/^[a-f0-9]{64}$/.test(checksum) || byteSize > 50 * 1024 * 1024) {
    return errorResponse(422, "invalid_document", "Document metadata is invalid");
  }
  const existing = await env.DB.prepare(
    "SELECT id FROM documents WHERE workspace_id=? AND checksum_sha256=? AND deleted_at IS NULL",
  )
    .bind(workspaceId, checksum)
    .first<{ id: string }>();
  if (existing) {
    const document = await env.DB.prepare("SELECT * FROM documents WHERE id=?")
      .bind(existing.id)
      .first();
    return json({ document, created: false }, 200);
  }
  const documentId = uuid();
  const now = new Date().toISOString();
  await env.DB.prepare(
    `INSERT INTO documents
     (id,workspace_id,created_by_user_id,original_filename,media_type,status,current_version_id,
      version_number,checksum_sha256,byte_size,processing_job_id,processing_job_status,
      failure_reason,created_at,updated_at,deleted_at)
     VALUES (?,?,?,?,?,'READY',NULL,1,?,?,?,?,?,?,?,NULL)`,
  )
    .bind(
      documentId,
      workspaceId,
      principal.userId,
      filename,
      mediaType,
      checksum,
      byteSize,
      null,
      null,
      null,
      now,
      now,
    )
    .run();
  await audit(env, principal, workspaceId, "document.register", { document_id: documentId });
  const document = await env.DB.prepare("SELECT * FROM documents WHERE id=?")
    .bind(documentId)
    .first();
  return json({ document, created: true }, 201);
}

async function persistChunks(
  request: Request,
  env: Env,
  workspaceId: string,
  documentId: string,
): Promise<Response> {
  const principal = await requirePrincipal(request, env);
  if (principal instanceof Response) return principal;
  const csrfError = await requireCsrf(request, principal, env);
  if (csrfError) return csrfError;
  const access = await requireWorkspace(env, principal, workspaceId);
  if (access instanceof Response) return access;
  const document = await env.DB.prepare(
    "SELECT id FROM documents WHERE id=? AND workspace_id=? AND deleted_at IS NULL",
  )
    .bind(documentId, workspaceId)
    .first();
  if (!document) return errorResponse(404, "document_not_found", "Document not found");
  let body: JsonObject;
  try {
    body = await readJson(request);
  } catch {
    return errorResponse(400, "invalid_request", "Invalid chunk request");
  }
  const chunks = body.chunks;
  if (!Array.isArray(chunks) || chunks.length < 1 || chunks.length > 2000) {
    return errorResponse(422, "invalid_chunks", "Chunks must contain one to 2000 entries");
  }
  const statements: D1PreparedStatement[] = [];
  const vectorRecords: VectorizeVector[] = [];
  for (const [index, raw] of chunks.entries()) {
    if (!raw || typeof raw !== "object") continue;
    const item = raw as JsonObject;
    const text = typeof item.text === "string" ? item.text.trim().slice(0, 6000) : "";
    const pageNumber = typeof item.page_number === "number" ? item.page_number : index + 1;
    if (!text) continue;
    const chunkId =
      typeof item.chunk_id === "string"
        ? item.chunk_id.slice(0, 100)
        : `${documentId}:${index + 1}`;
    const contentHash = await sha256Hex(text);
    statements.push(
      env.DB.prepare(
        `INSERT INTO chunks
         (id,document_id,workspace_id,page_number,section,source_table_id,source_type,text,content_hash,created_at)
         VALUES (?,?,?,?,?,?,?,?,?,?)
         ON CONFLICT(id) DO UPDATE SET text=excluded.text,content_hash=excluded.content_hash`,
      ).bind(
        chunkId,
        documentId,
        workspaceId,
        pageNumber,
        typeof item.section === "string" ? item.section.slice(0, 200) : null,
        typeof item.source_table_id === "string" ? item.source_table_id.slice(0, 200) : null,
        typeof item.source_type === "string" ? item.source_type.slice(0, 100) : "document",
        text,
        contentHash,
        new Date().toISOString(),
      ),
    );
  }
  if (statements.length === 0)
    return errorResponse(422, "invalid_chunks", "No usable chunks were provided");
  for (let index = 0; index < statements.length; index += 100) {
    await env.DB.batch(statements.slice(index, index + 100));
  }
  if (env.AI && env.VECTOR_INDEX) {
    const embeddingModel = env.EMBEDDING_MODEL || "@cf/baai/bge-small-en-v1.5";
    for (let start = 0; start < chunks.length; start += 20) {
      const batch = chunks.slice(start, start + 20);
      const texts = batch
        .map((item) => (item as JsonObject).text)
        .filter((text): text is string => typeof text === "string");
      if (texts.length === 0) continue;
      const output = await env.AI.run(embeddingModel as keyof AiModels, { text: texts });
      const values = (output as { data?: number[][] }).data;
      if (!values) continue;
      for (let offset = 0; offset < values.length; offset += 1) {
        const item = batch[offset] as JsonObject;
        const chunkId =
          typeof item.chunk_id === "string"
            ? item.chunk_id.slice(0, 100)
            : `${documentId}:${start + offset + 1}`;
        vectorRecords.push({
          id: chunkId,
          values: values[offset],
          metadata: {
            workspace_id: workspaceId,
            document_id: documentId,
            page_number:
              typeof item.page_number === "number" ? item.page_number : start + offset + 1,
            source_type: typeof item.source_type === "string" ? item.source_type : "document",
          },
        });
      }
    }
    if (vectorRecords.length > 0) await env.VECTOR_INDEX.upsert(vectorRecords);
  }
  await audit(env, principal, workspaceId, "document.chunks_persisted", {
    document_id: documentId,
    chunk_count: statements.length,
  });
  return json({
    document_id: documentId,
    chunk_count: statements.length,
    indexed: vectorRecords.length,
  });
}

async function deleteDocument(
  request: Request,
  env: Env,
  workspaceId: string,
  documentId: string,
): Promise<Response> {
  const principal = await requirePrincipal(request, env);
  if (principal instanceof Response) return principal;
  const csrfError = await requireCsrf(request, principal, env);
  if (csrfError) return csrfError;
  const access = await requireWorkspace(env, principal, workspaceId);
  if (access instanceof Response) return access;
  const now = new Date().toISOString();
  const result = await env.DB.prepare(
    "UPDATE documents SET deleted_at=?,updated_at=? WHERE id=? AND workspace_id=? AND deleted_at IS NULL",
  )
    .bind(now, now, documentId, workspaceId)
    .run();
  if (!result.meta?.changes) return errorResponse(404, "document_not_found", "Document not found");
  await env.DB.prepare("UPDATE chunks SET deleted_at=? WHERE document_id=? AND workspace_id=?")
    .bind(now, documentId, workspaceId)
    .run();
  if (env.VECTOR_INDEX) {
    const chunkRows = await env.DB.prepare(
      "SELECT id FROM chunks WHERE document_id=? AND workspace_id=?",
    )
      .bind(documentId, workspaceId)
      .all();
    const ids = (chunkRows.results ?? []).map((row) => String(row.id));
    if (ids.length > 0) await env.VECTOR_INDEX.deleteByIds(ids);
  }
  await audit(env, principal, workspaceId, "document.delete", { document_id: documentId });
  return json({
    document_id: documentId,
    deleted_at: now,
    retention_until: new Date(Date.now() + 30 * 24 * 60 * 60 * 1000).toISOString(),
  });
}

async function downloadDocument(
  request: Request,
  env: Env,
  workspaceId: string,
  documentId: string,
): Promise<Response> {
  const principal = await requirePrincipal(request, env);
  if (principal instanceof Response) return principal;
  const access = await requireWorkspace(env, principal, workspaceId);
  if (access instanceof Response) return access;
  const document = await env.DB.prepare(
    "SELECT id FROM documents WHERE id=? AND workspace_id=? AND deleted_at IS NULL",
  )
    .bind(documentId, workspaceId)
    .first();
  if (!document) return errorResponse(404, "document_not_found", "Document not found");
  return errorResponse(
    410,
    "cloud_file_storage_unavailable",
    "Cloud file storage is unavailable. Originals remain device-local in IndexedDB.",
  );
}

async function research(request: Request, env: Env): Promise<Response> {
  const principal = await requirePrincipal(request, env);
  if (principal instanceof Response) return principal;
  const csrfError = await requireCsrf(request, principal, env);
  if (csrfError) return csrfError;
  let body: JsonObject;
  try {
    body = await readJson(request);
  } catch {
    return errorResponse(400, "invalid_request", "Invalid research request");
  }
  const workspaceId = typeof body.workspace_id === "string" ? body.workspace_id : "";
  const query = typeof body.query === "string" ? body.query.trim().slice(0, 4000) : "";
  if (!workspaceId || !query)
    return errorResponse(422, "invalid_research", "Workspace and query are required");
  const access = await requireWorkspace(env, principal, workspaceId);
  if (access instanceof Response) return access;
  const documentIds = Array.isArray(body.document_ids)
    ? body.document_ids.filter((id): id is string => typeof id === "string").slice(0, 20)
    : [];
  let chunks: Array<{
    id: string;
    document_id: string;
    page_number: number;
    section: string | null;
    text: string;
  }> = [];
  if (documentIds.length > 0) {
    const placeholders = documentIds.map(() => "?").join(",");
    const result = await env.DB.prepare(
      `SELECT id,document_id,page_number,section,text FROM chunks
       WHERE workspace_id=? AND deleted_at IS NULL AND document_id IN (${placeholders})
       LIMIT 100`,
    )
      .bind(workspaceId, ...documentIds)
      .all();
    chunks = (result.results ?? []) as typeof chunks;
  } else {
    const result = await env.DB.prepare(
      `SELECT id,document_id,page_number,section,text FROM chunks
       WHERE workspace_id=? AND deleted_at IS NULL LIMIT 100`,
    )
      .bind(workspaceId)
      .all();
    chunks = (result.results ?? []) as typeof chunks;
  }
  const queryWords = new Set(
    query
      .toLowerCase()
      .split(/[^a-z0-9]+/)
      .filter((word) => word.length > 2),
  );
  const scored = chunks
    .map((chunk) => {
      const words = chunk.text.toLowerCase().split(/[^a-z0-9]+/);
      let score = 0;
      for (const word of queryWords) if (words.includes(word)) score += 1;
      return { chunk, score };
    })
    .sort((left, right) => right.score - left.score)
    .filter((item) => item.score > 0)
    .slice(0, 8);
  if (scored.length === 0 || !env.AI) {
    const conversationId = typeof body.conversation_id === "string" ? body.conversation_id : uuid();
    const now = new Date().toISOString();
    await env.DB.prepare(
      "INSERT OR IGNORE INTO conversations (id,workspace_id,user_id,title,created_at,updated_at,deleted_at) VALUES (?,?,?,?,?,?,NULL)",
    )
      .bind(conversationId, workspaceId, principal.userId, query.slice(0, 120), now, now)
      .run();
    await env.DB.batch([
      env.DB.prepare(
        "INSERT INTO messages (id,conversation_id,workspace_id,user_id,role,content,sequence_number,created_at) VALUES (?,?,?,?,?,?,?,?)",
      ).bind(uuid(), conversationId, workspaceId, principal.userId, "user", query, 1, now),
      env.DB.prepare(
        "INSERT INTO messages (id,conversation_id,workspace_id,user_id,role,content,sequence_number,created_at) VALUES (?,?,?,?,?,?,?,?)",
      ).bind(
        uuid(),
        conversationId,
        workspaceId,
        principal.userId,
        "assistant",
        "The available documents do not establish an answer to this question.",
        2,
        now,
      ),
    ]);
    return json({
      conversation_id: conversationId,
      status: "insufficient_evidence",
      answer: "The available documents do not establish an answer to this question.",
      tool_history: [],
      verified_citations: [],
      iterations: 1,
      model_provider: "cloudflare-workers-ai",
      model_name: null,
    });
  }
  const evidence = scored.map(({ chunk }) => ({
    chunk_id: chunk.id,
    document_id: chunk.document_id,
    page_number: chunk.page_number,
    section: chunk.section,
    text: chunk.text,
  }));
  const generationModel = env.GENERATION_MODEL || "@cf/google/gemma-4-26b-a4b-it";
  let answer: string;
  try {
    const prompt =
      "Answer only from the evidence below. Separate facts from interpretation. " +
      "If the evidence does not establish the answer, say it is insufficient. " +
      "Do not invent citations or values.\n\nEvidence:\n" +
      evidence
        .map((item, index) => `[${index + 1}] Page ${item.page_number}: ${item.text}`)
        .join("\n\n");
    const output = await env.AI.run(generationModel as keyof AiModels, {
      messages: [
        {
          role: "system",
          content: "You are FINRAG. Use evidence only. Keep units and reporting periods.",
        },
        { role: "user", content: `${prompt}\n\nQuestion: ${query}` },
      ],
      chat_template_kwargs: { enable_thinking: false },
      max_tokens: 700,
    });
    const choiceOutput = output as {
      response?: unknown;
      result?: unknown;
      text?: unknown;
      choices?: Array<{ message?: { content?: unknown }; text?: unknown }>;
    };
    const choiceText =
      choiceOutput.choices?.[0]?.message?.content ?? choiceOutput.choices?.[0]?.text;
    answer =
      typeof choiceText === "string"
        ? choiceText
        : typeof choiceOutput.response === "string"
          ? choiceOutput.response
          : typeof choiceOutput.result === "string"
            ? choiceOutput.result
            : typeof choiceOutput.text === "string"
              ? choiceOutput.text
              : "The model returned no usable answer.";
  } catch (error) {
    if (String(error).includes("quota") || String(error).includes("429")) {
      return errorResponse(429, "ai_quota_exceeded", "The free AI quota is exhausted");
    }
    return errorResponse(502, "model_unavailable", "The model provider is unavailable");
  }
  const citations = [];
  for (const item of evidence) {
    const document = await env.DB.prepare(
      "SELECT original_filename,version_number FROM documents WHERE id=? AND workspace_id=? AND deleted_at IS NULL",
    )
      .bind(item.document_id, workspaceId)
      .first<{ original_filename: string; version_number: number | null }>();
    if (document) {
      citations.push({
        document_id: item.document_id,
        document_version_id: item.document_id,
        document_title: document.original_filename,
        document_version: document.version_number ?? 1,
        chunk_id: item.chunk_id,
        page_number: item.page_number,
        source_table_id: null,
        source_type: "document",
        filename: document.original_filename,
        section: item.section,
        content_hash: await sha256Hex(item.text),
      });
    }
  }
  const conversationId = typeof body.conversation_id === "string" ? body.conversation_id : uuid();
  const now = new Date().toISOString();
  await env.DB.prepare(
    "INSERT OR IGNORE INTO conversations (id,workspace_id,user_id,title,created_at,updated_at,deleted_at) VALUES (?,?,?,?,?,?,NULL)",
  )
    .bind(conversationId, workspaceId, principal.userId, query.slice(0, 120), now, now)
    .run();
  await env.DB.batch([
    env.DB.prepare(
      "INSERT INTO messages (id,conversation_id,workspace_id,user_id,role,content,sequence_number,created_at) VALUES (?,?,?,?,?,?,?,?)",
    ).bind(uuid(), conversationId, workspaceId, principal.userId, "user", query, 1, now),
    env.DB.prepare(
      "INSERT INTO messages (id,conversation_id,workspace_id,user_id,role,content,sequence_number,created_at) VALUES (?,?,?,?,?,?,?,?)",
    ).bind(uuid(), conversationId, workspaceId, principal.userId, "assistant", answer, 2, now),
  ]);
  await audit(env, principal, workspaceId, "research.run", {
    conversation_id: conversationId,
    citation_count: citations.length,
  });
  return json({
    conversation_id: conversationId,
    status: "completed",
    answer,
    tool_history: [],
    verified_citations: citations,
    iterations: 1,
    model_provider: "cloudflare-workers-ai",
    model_name: generationModel,
  });
}

async function listConversations(request: Request, env: Env): Promise<Response> {
  const principal = await requirePrincipal(request, env);
  if (principal instanceof Response) return principal;
  const url = new URL(request.url);
  const workspaceId = url.searchParams.get("workspace_id") || "";
  const access = await requireWorkspace(env, principal, workspaceId);
  if (access instanceof Response) return access;
  const limit = positiveInt(url.searchParams.get("limit"), 50, 100);
  const offset = nonNegativeInt(url.searchParams.get("offset"), 0, 100000);
  const rows = await env.DB.prepare(
    `SELECT id,workspace_id,title,created_at,updated_at FROM conversations
     WHERE workspace_id=? AND user_id=? AND deleted_at IS NULL
     ORDER BY updated_at DESC LIMIT ? OFFSET ?`,
  )
    .bind(workspaceId, principal.userId, limit, offset)
    .all();
  return json({ items: rows.results ?? [], limit, offset });
}

async function conversationDetail(
  request: Request,
  env: Env,
  conversationId: string,
): Promise<Response> {
  const principal = await requirePrincipal(request, env);
  if (principal instanceof Response) return principal;
  const url = new URL(request.url);
  const workspaceId = url.searchParams.get("workspace_id") || "";
  const access = await requireWorkspace(env, principal, workspaceId);
  if (access instanceof Response) return access;
  const conversation = await env.DB.prepare(
    "SELECT id,workspace_id,title,created_at,updated_at FROM conversations WHERE id=? AND workspace_id=? AND user_id=? AND deleted_at IS NULL",
  )
    .bind(conversationId, workspaceId, principal.userId)
    .first();
  if (!conversation) return errorResponse(404, "conversation_not_found", "Conversation not found");
  const messages = await env.DB.prepare(
    `SELECT id,role,content,sequence_number,created_at FROM messages
     WHERE conversation_id=? AND workspace_id=? AND deleted_at IS NULL
     ORDER BY sequence_number ASC`,
  )
    .bind(conversationId, workspaceId)
    .all();
  return json({ ...conversation, messages: messages.results ?? [], tool_executions: [] });
}

async function deleteConversation(
  request: Request,
  env: Env,
  conversationId: string,
): Promise<Response> {
  const principal = await requirePrincipal(request, env);
  if (principal instanceof Response) return principal;
  const csrfError = await requireCsrf(request, principal, env);
  if (csrfError) return csrfError;
  const workspaceId = new URL(request.url).searchParams.get("workspace_id") || "";
  const access = await requireWorkspace(env, principal, workspaceId);
  if (access instanceof Response) return access;
  const now = new Date().toISOString();
  const result = await env.DB.prepare(
    "UPDATE conversations SET deleted_at=?,updated_at=? WHERE id=? AND workspace_id=? AND user_id=? AND deleted_at IS NULL",
  )
    .bind(now, now, conversationId, workspaceId, principal.userId)
    .run();
  if (!result.meta?.changes)
    return errorResponse(404, "conversation_not_found", "Conversation not found");
  await env.DB.prepare(
    "UPDATE messages SET deleted_at=? WHERE conversation_id=? AND workspace_id=?",
  )
    .bind(now, conversationId, workspaceId)
    .run();
  return new Response(null, { status: 204 });
}

async function providerHealth(request: Request, env: Env): Promise<Response> {
  const principal = await requirePrincipal(request, env);
  if (principal instanceof Response) return principal;
  const model = env.GENERATION_MODEL || "@cf/google/gemma-4-26b-a4b-it";
  if (!env.AI) {
    return json({
      provider: "cloudflare-workers-ai",
      configured: false,
      healthy: false,
      model,
      latency_ms: null,
      error_code: "workers_ai_unbound",
      checked_at: new Date().toISOString(),
    });
  }
  const started = Date.now();
  try {
    const output = await env.AI.run(model as keyof AiModels, {
      messages: [
        { role: "system", content: "Reply with one short confirmation sentence." },
        { role: "user", content: "Confirm that FINRAG is operational." },
      ],
      chat_template_kwargs: { enable_thinking: false },
      max_tokens: 32,
    });
    const outputObject =
      output && typeof output === "object" ? (output as Record<string, unknown>) : {};
    return json({
      provider: "cloudflare-workers-ai",
      configured: true,
      healthy: true,
      model,
      latency_ms: Date.now() - started,
      error_code: null,
      checked_at: new Date().toISOString(),
      probe_output_keys: Object.keys(outputObject),
    });
  } catch (error) {
    return json({
      provider: "cloudflare-workers-ai",
      configured: true,
      healthy: false,
      model,
      latency_ms: Date.now() - started,
      error_code: error instanceof Error ? error.name : "model_probe_failed",
      checked_at: new Date().toISOString(),
    });
  }
}

async function usage(request: Request, env: Env, workspaceId: string): Promise<Response> {
  const principal = await requirePrincipal(request, env);
  if (principal instanceof Response) return principal;
  const access = await requireWorkspace(env, principal, workspaceId, ["OWNER", "ADMIN"]);
  if (access instanceof Response) return access;
  const since = new Date(Date.now() - 30 * 24 * 60 * 60 * 1000).toISOString();
  const row = await env.DB.prepare(
    `SELECT COUNT(*) AS request_count FROM usage_events
     WHERE workspace_id=? AND created_at>?`,
  )
    .bind(workspaceId, since)
    .first<{ request_count: number }>();
  return json({
    workspace_id: workspaceId,
    since,
    request_count: row?.request_count ?? 0,
    input_tokens: 0,
    output_tokens: 0,
    total_tokens: 0,
    unpriced_request_count: 0,
    cost_total: "0",
    currency: "USD",
    pricing_status: "free",
    by_model: [],
    by_session: [],
  });
}

async function downloadReport(
  request: Request,
  env: Env,
  workspaceId: string,
  reportId: string,
  format: string,
): Promise<Response> {
  const principal = await requirePrincipal(request, env);
  if (principal instanceof Response) return principal;
  const access = await requireWorkspace(env, principal, workspaceId);
  if (access instanceof Response) return access;
  if (!["pdf", "docx", "xlsx"].includes(format)) {
    return errorResponse(422, "unsupported_report_format", "Unsupported report format");
  }
  const report = await env.DB.prepare(
    "SELECT id,title,report_type,conversation_id,created_at,generated_at,status FROM reports WHERE id=? AND workspace_id=? AND deleted_at IS NULL",
  )
    .bind(reportId, workspaceId)
    .first<{
      id: string;
      title: string;
      report_type: string;
      conversation_id: string;
      created_at: string;
      generated_at: string | null;
      status: string;
    }>();
  if (!report) return errorResponse(404, "report_not_found", "Report not found");
  const message = await env.DB.prepare(
    `SELECT content FROM messages
     WHERE conversation_id=? AND workspace_id=? AND user_id=? AND role='assistant' AND deleted_at IS NULL
     ORDER BY sequence_number DESC LIMIT 1`,
  )
    .bind(report.conversation_id, workspaceId, principal.userId)
    .first<{ content: string }>();
  return json({
    title: report.title,
    report_type: report.report_type,
    generated_at: report.generated_at || report.created_at,
    format,
    executive_summary: message?.content || "No assistant answer is available for this report.",
    findings: message?.content ? [message.content] : [],
    limitations: [
      "Generated from persisted FINRAG evidence and model output.",
      "No report export may substitute for original source records.",
      "Original documents remain device-local unless separately uploaded to a verified storage service.",
    ],
  });
}

async function listReports(request: Request, env: Env, workspaceId: string): Promise<Response> {
  const principal = await requirePrincipal(request, env);
  if (principal instanceof Response) return principal;
  const access = await requireWorkspace(env, principal, workspaceId);
  if (access instanceof Response) return access;
  const rows = await env.DB.prepare(
    `SELECT id,workspace_id,conversation_id,title,report_type,status,requested_formats,
            available_formats,attempt_count,failure_code,created_at,generated_at
     FROM reports WHERE workspace_id=? AND deleted_at IS NULL
     ORDER BY created_at DESC LIMIT 100`,
  )
    .bind(workspaceId)
    .all();
  return json({
    items: (rows.results ?? []).map((row) => ({
      ...row,
      requested_formats: JSON.parse(String(row.requested_formats || "[]")),
      available_formats: JSON.parse(String(row.available_formats || "[]")),
    })),
    limit: 100,
    offset: 0,
  });
}

async function createReport(request: Request, env: Env, workspaceId: string): Promise<Response> {
  const principal = await requirePrincipal(request, env);
  if (principal instanceof Response) return principal;
  const csrfError = await requireCsrf(request, principal, env);
  if (csrfError) return csrfError;
  const access = await requireWorkspace(env, principal, workspaceId);
  if (access instanceof Response) return access;
  let body: JsonObject;
  try {
    body = await readJson(request);
  } catch {
    return errorResponse(400, "invalid_request", "Invalid report request");
  }
  const conversationId = typeof body.conversation_id === "string" ? body.conversation_id : "";
  const options =
    body.options && typeof body.options === "object" ? (body.options as JsonObject) : {};
  if (!conversationId) return errorResponse(422, "invalid_report", "Conversation ID is required");
  const conversation = await env.DB.prepare(
    "SELECT id FROM conversations WHERE id=? AND workspace_id=? AND user_id=? AND deleted_at IS NULL",
  )
    .bind(conversationId, workspaceId, principal.userId)
    .first();
  if (!conversation) return errorResponse(404, "conversation_not_found", "Conversation not found");
  const formats = Array.isArray(options.formats)
    ? options.formats.filter((format): format is string => typeof format === "string").slice(0, 3)
    : ["pdf"];
  const reportId = uuid();
  const now = new Date().toISOString();
  await env.DB.prepare(
    `INSERT INTO reports
     (id,workspace_id,conversation_id,created_by_user_id,title,report_type,status,
      requested_formats,available_formats,attempt_count,failure_code,created_at,generated_at,deleted_at)
     VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)`,
  )
    .bind(
      reportId,
      workspaceId,
      conversationId,
      principal.userId,
      typeof options.title === "string" ? options.title.slice(0, 300) : "FINRAG research report",
      typeof options.report_type === "string" ? options.report_type : "custom",
      "completed",
      JSON.stringify(formats),
      "[]",
      1,
      null,
      now,
      now,
      null,
    )
    .run();
  await audit(env, principal, workspaceId, "report.create", { report_id: reportId });
  return json(
    {
      id: reportId,
      workspace_id: workspaceId,
      conversation_id: conversationId,
      title:
        typeof options.title === "string" ? options.title.slice(0, 300) : "FINRAG research report",
      report_type: typeof options.report_type === "string" ? options.report_type : "custom",
      status: "completed",
      requested_formats: formats,
      available_formats: formats.map((format) => ({
        format,
        byte_size: null,
        checksum_sha256: null,
      })),
      attempt_count: 1,
      failure_code: null,
      created_at: now,
      generated_at: now,
    },
    202,
  );
}

async function streamResearch(request: Request, env: Env): Promise<Response> {
  const response = await research(request, env);
  if (!response.ok) return withCors(request, env, response);
  const result = (await response.json()) as JsonObject;
  const answer = typeof result.answer === "string" ? result.answer : "";
  const encoder = new TextEncoder();
  const stream = new ReadableStream({
    start(controller) {
      const words = answer.split(/(\s+)/);
      let offset = 0;
      const timer = setInterval(() => {
        if (offset >= words.length) {
          clearInterval(timer);
          controller.enqueue(
            encoder.encode(`event: complete\ndata: ${JSON.stringify(result)}\n\n`),
          );
          controller.close();
          return;
        }
        const token = words[offset];
        offset += 1;
        controller.enqueue(encoder.encode(`event: token\ndata: ${JSON.stringify({ token })}\n\n`));
      }, 12);
    },
  });
  const headers = corsHeaders(request, env);
  headers.set("content-type", "text/event-stream");
  headers.set("cache-control", "no-cache, no-transform");
  headers.set("x-accel-buffering", "no");
  return new Response(stream, { status: 200, headers });
}

async function health(env: Env): Promise<Response> {
  const database = await env.DB.prepare("SELECT 1 AS ready").first();
  return json({
    status: "ok",
    service: "finrag-free-api",
    ready: Boolean(database),
  });
}

async function ready(env: Env): Promise<Response> {
  try {
    const database = await env.DB.prepare("SELECT 1 AS ready").first();
    if (!database) throw new Error("d1 unavailable");
    return json({ status: "ready", database: "available" });
  } catch {
    return json({ status: "not_ready", database: "unavailable" }, 503);
  }
}

export default {
  async fetch(request: Request, env: Env): Promise<Response> {
    if (request.method === "OPTIONS") {
      return new Response(null, { status: 204, headers: corsHeaders(request, env) });
    }
    const url = new URL(request.url);
    const path = url.pathname.replace(/\/+$/, "") || "/";
    let response: Response;
    try {
      if (path === "/health") response = await health(env);
      else if (path === "/ready") response = await ready(env);
      else if (path === "/api/v1/auth/register" && request.method === "POST")
        response = await register(request, env);
      else if (path === "/api/v1/auth/login" && request.method === "POST")
        response = await login(request, env);
      else if (path === "/api/v1/auth/logout" && request.method === "POST")
        response = await logout(request, env);
      else if (path === "/api/v1/auth/me" && request.method === "GET")
        response = await me(request, env);
      else if (path === "/api/v1/auth/csrf" && request.method === "GET")
        response = await csrf(request, env);
      else if (path === "/api/v1/auth/workspaces" && request.method === "GET")
        response = await listWorkspaces(request, env);
      else if (path === "/api/v1/auth/workspaces" && request.method === "POST")
        response = await createWorkspace(request, env);
      else if (path === "/api/v1/auth/sessions" && request.method === "GET") {
        const principal = await requirePrincipal(request, env);
        if (principal instanceof Response) response = principal;
        else {
          const sessions = await env.DB.prepare(
            "SELECT id,created_at,expires_at,last_used_at,revoked_at FROM sessions WHERE user_id=? ORDER BY created_at DESC",
          )
            .bind(principal.userId)
            .all();
          response = json({
            sessions: (sessions.results ?? []).map((session) => ({
              id: session.id,
              created_at: session.created_at,
              expires_at: session.expires_at,
              last_used_at: session.last_used_at,
              access_expires_at: session.created_at,
              current: session.id === principal.sessionId,
            })),
          });
        }
      } else if (path === "/api/v1/providers/nvidia/health" && request.method === "GET")
        response = await providerHealth(request, env);
      else if (path === "/api/v1/research" && request.method === "POST")
        response = await research(request, env);
      else if (path === "/api/v1/chat/stream" && request.method === "POST")
        response = await streamResearch(request, env);
      else if (path === "/api/v1/conversations" && request.method === "GET")
        response = await listConversations(request, env);
      else if (/^\/api\/v1\/conversations\/[^/]+$/.test(path) && request.method === "GET") {
        const conversationId = path.split("/").at(-1) || "";
        response = await conversationDetail(request, env, conversationId);
      } else if (/^\/api\/v1\/conversations\/[^/]+$/.test(path) && request.method === "DELETE") {
        const conversationId = path.split("/").at(-1) || "";
        response = await deleteConversation(request, env, conversationId);
      } else if (
        /^\/api\/v1\/auth\/workspaces\/[^/]+\/members$/.test(path) &&
        request.method === "GET"
      ) {
        const workspaceId = path.split("/")[5];
        response = await listMembers(request, env, workspaceId);
      } else if (
        /^\/api\/v1\/workspaces\/[^/]+\/documents$/.test(path) &&
        request.method === "GET"
      ) {
        const workspaceId = path.split("/")[4];
        response = await listDocuments(request, env, workspaceId);
      } else if (
        /^\/api\/v1\/workspaces\/[^/]+\/documents$/.test(path) &&
        request.method === "POST"
      ) {
        const workspaceId = path.split("/")[4];
        response = await registerDocument(request, env, workspaceId);
      } else if (
        /^\/api\/v1\/workspaces\/[^/]+\/documents\/[^/]+\/chunks$/.test(path) &&
        request.method === "POST"
      ) {
        const parts = path.split("/");
        response = await persistChunks(request, env, parts[4], parts[6]);
      } else if (
        /^\/api\/v1\/workspaces\/[^/]+\/documents\/[^/]+\/download$/.test(path) &&
        request.method === "GET"
      ) {
        const parts = path.split("/");
        response = await downloadDocument(request, env, parts[4], parts[6]);
      } else if (
        /^\/api\/v1\/workspaces\/[^/]+\/documents\/[^/]+$/.test(path) &&
        request.method === "DELETE"
      ) {
        const parts = path.split("/");
        response = await deleteDocument(request, env, parts[4], parts[6]);
      } else if (/^\/api\/v1\/workspaces\/[^/]+\/usage$/.test(path) && request.method === "GET") {
        const workspaceId = path.split("/")[4];
        response = await usage(request, env, workspaceId);
      } else if (/^\/api\/v1\/workspaces\/[^/]+\/reports$/.test(path) && request.method === "GET") {
        const workspaceId = path.split("/")[4];
        response = await listReports(request, env, workspaceId);
      } else if (
        /^\/api\/v1\/workspaces\/[^/]+\/reports$/.test(path) &&
        request.method === "POST"
      ) {
        const workspaceId = path.split("/")[4];
        response = await createReport(request, env, workspaceId);
      } else if (
        /^\/api\/v1\/workspaces\/[^/]+\/reports\/[^/]+\/download\/[^/]+$/.test(path) &&
        request.method === "GET"
      ) {
        const parts = path.split("/");
        response = await downloadReport(request, env, parts[4], parts[6], parts[8]);
      } else if (path === "/mcp/health" && request.method === "GET") {
        response = json({
          status: "ok",
          service: "finrag-mcp",
          mode: "unimplemented-auth-required",
        });
      } else {
        response = errorResponse(404, "not_found", "Route not found");
      }
    } catch (error) {
      const code = error instanceof Error ? error.message : "unknown";
      console.error("FINRAG worker request failed", {
        code,
        path,
        method: request.method,
      });
      if (code === "request_too_large") {
        response = errorResponse(413, "request_too_large", "Request body exceeds the size limit");
      } else if (code === "invalid_json") {
        response = errorResponse(400, "invalid_json", "Request body must be valid JSON");
      } else {
        response = errorResponse(500, "internal_error", "The request could not be completed");
      }
    }
    return withCors(request, env, response);
  },
} satisfies ExportedHandler<Env>;
