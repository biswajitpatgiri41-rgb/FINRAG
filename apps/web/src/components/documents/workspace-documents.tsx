"use client";

import { Eye, FileClock, FileText, RotateCcw, Search, Trash2, UploadCloud, X } from "lucide-react";
import { useCallback, useEffect, useRef, useState, type DragEvent } from "react";

import { useWorkspace } from "@/components/app-shell";
import { Button } from "@/components/ui/button";
import { TextField } from "@/components/ui/field";
import { StatusBadge } from "@/components/ui/status-badge";
import { api, getErrorMessage, type DocumentRecord, type DocumentVersion } from "@/lib/api";
import { formatBytes, formatDate } from "@/lib/format";

interface UploadEntry {
  id: string;
  filename: string;
  progress: number;
  state: "uploading" | "uploaded" | "error";
  error?: string;
}

const activeStatuses = new Set(["UPLOADED", "VALIDATING", "QUEUED", "PROCESSING", "INDEXING"]);

export function WorkspaceDocuments() {
  const { activeWorkspace } = useWorkspace();
  const inputRef = useRef<HTMLInputElement>(null);
  const [documents, setDocuments] = useState<DocumentRecord[]>([]);
  const [total, setTotal] = useState(0);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [query, setQuery] = useState("");
  const [statusFilter, setStatusFilter] = useState("all");
  const [uploads, setUploads] = useState<UploadEntry[]>([]);
  const [versionsFor, setVersionsFor] = useState<string | null>(null);
  const [versions, setVersions] = useState<DocumentVersion[]>([]);
  const [versionError, setVersionError] = useState("");
  const [busyDocument, setBusyDocument] = useState("");
  const [preview, setPreview] = useState<{ url: string; filename: string } | null>(null);
  const previewDialogRef = useRef<HTMLDialogElement>(null);
  const previewTriggerRef = useRef<HTMLElement | null>(null);
  const activeWorkspaceIdRef = useRef<string | null>(activeWorkspace?.id ?? null);
  activeWorkspaceIdRef.current = activeWorkspace?.id ?? null;

  const loadDocuments = useCallback(async () => {
    if (!activeWorkspace) {
      setDocuments([]);
      setTotal(0);
      setLoading(false);
      return;
    }
    const workspaceId = activeWorkspace.id;
    setError("");
    try {
      const result = await api.documents.list(workspaceId, 100);
      if (activeWorkspaceIdRef.current !== workspaceId) return;
      setDocuments(result.items);
      setTotal(result.total);
    } catch (requestError) {
      if (activeWorkspaceIdRef.current === workspaceId) setError(getErrorMessage(requestError));
    } finally {
      if (activeWorkspaceIdRef.current === workspaceId) setLoading(false);
    }
  }, [activeWorkspace]);

  useEffect(() => {
    setDocuments([]);
    setTotal(0);
    setLoading(true);
    void loadDocuments();
  }, [loadDocuments]);

  useEffect(() => {
    setUploads([]);
    setVersionsFor(null);
    setVersions([]);
    setPreview(null);
  }, [activeWorkspace?.id]);

  const isProcessing = documents.some((document) => activeStatuses.has(document.status));
  useEffect(() => {
    if (!isProcessing) return;
    const timer = window.setInterval(() => void loadDocuments(), 5000);
    return () => window.clearInterval(timer);
  }, [isProcessing, loadDocuments]);

  useEffect(() => {
    const dialog = previewDialogRef.current;
    if (preview && dialog && !dialog.open) dialog.showModal();
    else if (!preview && dialog?.open) dialog.close();
  }, [preview]);

  useEffect(() => {
    return () => {
      if (preview?.url) URL.revokeObjectURL(preview.url);
    };
  }, [preview]);

  async function uploadFiles(files: FileList | File[]) {
    if (!activeWorkspace) return;
    setError("");
    for (const file of Array.from(files)) {
      const id = crypto.randomUUID();
      setUploads((current) => [
        { id, filename: file.name, progress: 0, state: "uploading" },
        ...current,
      ]);
      try {
        await api.documents.upload(activeWorkspace.id, file, (progress) => {
          setUploads((current) =>
            current.map((entry) => (entry.id === id ? { ...entry, progress } : entry)),
          );
        });
        setUploads((current) =>
          current.map((entry) =>
            entry.id === id ? { ...entry, progress: 100, state: "uploaded" } : entry,
          ),
        );
      } catch (uploadError) {
        setUploads((current) =>
          current.map((entry) =>
            entry.id === id
              ? { ...entry, state: "error", error: getErrorMessage(uploadError) }
              : entry,
          ),
        );
      }
    }
    await loadDocuments();
  }

  function onDrop(event: DragEvent<HTMLDivElement>) {
    event.preventDefault();
    event.currentTarget.classList.remove("upload-zone--dragging");
    if (event.dataTransfer.files.length > 0) void uploadFiles(event.dataTransfer.files);
  }

  async function showVersions(document: DocumentRecord) {
    if (!activeWorkspace) return;
    const workspaceId = activeWorkspace.id;
    if (versionsFor === document.id) {
      setVersionsFor(null);
      return;
    }
    setVersionsFor(document.id);
    setVersions([]);
    setVersionError("");
    try {
      const response = await api.documents.versions(workspaceId, document.id);
      if (activeWorkspaceIdRef.current !== workspaceId) return;
      setVersions(response.items);
    } catch (versionRequestError) {
      if (activeWorkspaceIdRef.current === workspaceId) {
        setVersionError(getErrorMessage(versionRequestError));
      }
    }
  }

  async function retryDocument(document: DocumentRecord) {
    if (!activeWorkspace) return;
    const workspaceId = activeWorkspace.id;
    setBusyDocument(document.id);
    setError("");
    try {
      await api.documents.retry(workspaceId, document.id);
      await loadDocuments();
    } catch (retryError) {
      if (activeWorkspaceIdRef.current === workspaceId) setError(getErrorMessage(retryError));
    } finally {
      if (activeWorkspaceIdRef.current === workspaceId) setBusyDocument("");
    }
  }

  async function previewDocument(document: DocumentRecord, trigger: HTMLElement) {
    if (!activeWorkspace) return;
    const workspaceId = activeWorkspace.id;
    setError("");
    setBusyDocument(document.id);
    try {
      const blob = await api.documents.download(workspaceId, document.id);
      if (activeWorkspaceIdRef.current !== workspaceId) return;
      if (
        document.media_type === "application/pdf" ||
        document.original_filename.toLowerCase().endsWith(".pdf")
      ) {
        previewTriggerRef.current = trigger;
        setPreview({ url: URL.createObjectURL(blob), filename: document.original_filename });
      } else {
        const url = URL.createObjectURL(blob);
        const link = window.document.createElement("a");
        link.href = url;
        link.download = document.original_filename;
        link.click();
        window.setTimeout(() => URL.revokeObjectURL(url), 1000);
      }
    } catch (requestError) {
      if (activeWorkspaceIdRef.current === workspaceId) setError(getErrorMessage(requestError));
    } finally {
      if (activeWorkspaceIdRef.current === workspaceId) setBusyDocument("");
    }
  }

  function closePreview() {
    const url = preview?.url;
    setPreview(null);
    if (url) window.setTimeout(() => URL.revokeObjectURL(url), 1000);
    previewTriggerRef.current?.focus();
  }

  async function deleteDocument(document: DocumentRecord) {
    if (!activeWorkspace || !window.confirm(`Delete “${document.original_filename}”?`)) return;
    const workspaceId = activeWorkspace.id;
    setBusyDocument(document.id);
    setError("");
    try {
      await api.documents.remove(workspaceId, document.id);
      await loadDocuments();
    } catch (deleteError) {
      if (activeWorkspaceIdRef.current === workspaceId) setError(getErrorMessage(deleteError));
    } finally {
      if (activeWorkspaceIdRef.current === workspaceId) setBusyDocument("");
    }
  }

  const visibleDocuments = documents.filter((document) => {
    const matchesQuery = document.original_filename.toLowerCase().includes(query.toLowerCase());
    return matchesQuery && (statusFilter === "all" || document.status === statusFilter);
  });

  if (!activeWorkspace) {
    return (
      <section className="state-panel state-panel--unavailable">
        <div>
          <h2>Create a workspace first</h2>
          <p>
            Documents are private to a workspace. Create one in Settings before uploading files.
          </p>
        </div>
      </section>
    );
  }

  return (
    <div className="page-stack">
      <div className="page-heading">
        <div>
          <p className="page-kicker">Source library</p>
          <h1>Documents</h1>
          <p className="page-description">
            Upload filings and working papers. Processing status comes directly from the API.
          </p>
        </div>
        <span className="heading-count">
          <strong>{total}</strong> {total === 1 ? "document" : "documents"}
        </span>
      </div>

      <div
        className="upload-zone"
        onDragOver={(event) => {
          event.preventDefault();
          event.currentTarget.classList.add("upload-zone--dragging");
        }}
        onDragLeave={(event) => event.currentTarget.classList.remove("upload-zone--dragging")}
        onDrop={onDrop}
      >
        <input
          ref={inputRef}
          className="visually-hidden"
          type="file"
          multiple
          accept=".pdf,.csv,.xlsx,.docx,.txt,.md,.markdown"
          onChange={(event) => {
            if (event.currentTarget.files) void uploadFiles(event.currentTarget.files);
            event.currentTarget.value = "";
          }}
        />
        <span className="upload-zone__icon" aria-hidden="true">
          <UploadCloud size={21} />
        </span>
        <div className="upload-zone__copy">
          <strong>Drop documents here</strong>
          <span>PDF, CSV, XLSX, DOCX, TXT or Markdown. The API validates file signatures.</span>
        </div>
        <Button variant="secondary" onClick={() => inputRef.current?.click()}>
          Choose files
        </Button>
      </div>

      {uploads.length > 0 ? (
        <section className="upload-queue" aria-label="Recent uploads" aria-live="polite">
          {uploads.slice(0, 4).map((upload) => (
            <div className="upload-queue__item" key={upload.id}>
              <FileText size={16} aria-hidden="true" />
              <span className="upload-queue__name">{upload.filename}</span>
              {upload.state === "uploading" ? (
                <progress
                  value={upload.progress}
                  max={100}
                  aria-label={`Uploading ${upload.filename}`}
                >
                  {upload.progress}%
                </progress>
              ) : (
                <span
                  className={
                    upload.state === "error" ? "upload-queue__error" : "upload-queue__done"
                  }
                >
                  {upload.error ?? "Uploaded"}
                </span>
              )}
            </div>
          ))}
        </section>
      ) : null}

      <section className="data-section" aria-labelledby="document-list-title">
        <div className="section-heading">
          <div>
            <h2 id="document-list-title">Workspace files</h2>
            <p>Versions and processing state are attached to each source.</p>
          </div>
          <Button variant="quiet" onClick={() => void loadDocuments()} disabled={loading}>
            Refresh
          </Button>
        </div>

        <div className="table-controls">
          <div className="search-field">
            <Search size={16} aria-hidden="true" />
            <label className="visually-hidden" htmlFor="document-search">
              Search documents by filename
            </label>
            <TextField
              id="document-search"
              type="search"
              placeholder="Search filenames"
              value={query}
              onChange={(event) => setQuery(event.target.value)}
            />
          </div>
          <label className="visually-hidden" htmlFor="document-status-filter">
            Filter documents by processing status
          </label>
          <select
            id="document-status-filter"
            className="text-field status-filter"
            value={statusFilter}
            onChange={(event) => setStatusFilter(event.target.value)}
          >
            <option value="all">All states</option>
            {["UPLOADED", "VALIDATING", "QUEUED", "PROCESSING", "INDEXING", "READY", "FAILED"].map(
              (status) => (
                <option key={status} value={status}>
                  {status.replaceAll("_", " ")}
                </option>
              ),
            )}
          </select>
        </div>

        {error ? (
          <div className="inline-alert inline-alert--error" role="alert">
            {error}
          </div>
        ) : null}
        {loading ? (
          <div className="table-state" role="status">
            <span className="spinner" aria-hidden="true" />
            Loading documents
          </div>
        ) : visibleDocuments.length === 0 ? (
          <div className="table-state table-state--empty">
            <FileText size={21} aria-hidden="true" />
            <strong>
              {documents.length === 0 ? "No documents yet" : "No files match this filter"}
            </strong>
            <span>
              {documents.length === 0
                ? "Upload a source document to begin building your workspace library."
                : "Change the search or status filter to see other files."}
            </span>
          </div>
        ) : (
          <div className="document-table-wrap">
            <table className="document-table">
              <thead>
                <tr>
                  <th scope="col">Document</th>
                  <th scope="col">Status</th>
                  <th scope="col">Version</th>
                  <th scope="col">Size</th>
                  <th scope="col">Updated</th>
                  <th scope="col">
                    <span className="visually-hidden">Actions</span>
                  </th>
                </tr>
              </thead>
              <tbody>
                {visibleDocuments.map((document) => (
                  <DocumentRow
                    key={document.id}
                    document={document}
                    versions={versionsFor === document.id ? versions : null}
                    versionError={versionsFor === document.id ? versionError : ""}
                    busy={busyDocument === document.id}
                    onVersions={() => void showVersions(document)}
                    onPreview={(trigger) => void previewDocument(document, trigger)}
                    onRetry={() => void retryDocument(document)}
                    onDelete={() => void deleteDocument(document)}
                  />
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
      <dialog
        ref={previewDialogRef}
        className="source-preview-dialog document-preview-dialog"
        aria-label={preview ? `Document preview: ${preview.filename}` : "Document preview"}
        onCancel={(event) => {
          event.preventDefault();
          closePreview();
        }}
      >
        {preview ? (
          <>
            <header className="source-preview-dialog__header">
              <strong>{preview.filename}</strong>
              <Button
                type="button"
                variant="quiet"
                aria-label="Close document preview"
                onClick={closePreview}
              >
                <X size={17} aria-hidden="true" />
              </Button>
            </header>
            <iframe title={`Document preview: ${preview.filename}`} src={preview.url} />
          </>
        ) : null}
      </dialog>
    </div>
  );
}

function DocumentRow({
  document,
  versions,
  versionError,
  busy,
  onPreview,
  onVersions,
  onRetry,
  onDelete,
}: {
  document: DocumentRecord;
  versions: DocumentVersion[] | null;
  versionError: string;
  busy: boolean;
  onPreview: (trigger: HTMLElement) => void;
  onVersions: () => void;
  onRetry: () => void;
  onDelete: () => void;
}) {
  return (
    <>
      <tr>
        <td>
          <div className="document-name-cell">
            <FileText size={17} aria-hidden="true" />
            <div>
              <strong>{document.original_filename}</strong>
              <span>
                {document.media_type} · {formatBytes(document.byte_size)}
              </span>
              <span className="mono-text">{document.id.slice(0, 8)}</span>
            </div>
          </div>
          {document.failure_reason ? (
            <p className="document-failure">Processing failed: {document.failure_reason}</p>
          ) : null}
        </td>
        <td>
          <StatusBadge value={document.status} />
          {document.processing_job_status ? (
            <span className="job-state">{document.processing_job_status.replaceAll("_", " ")}</span>
          ) : null}
        </td>
        <td>{document.version_number ? `v${document.version_number}` : "—"}</td>
        <td className="mono-text">{formatBytes(document.byte_size)}</td>
        <td>{formatDate(document.updated_at)}</td>
        <td>
          <div className="row-actions">
            <Button
              variant="quiet"
              className="icon-button"
              aria-label={
                document.media_type === "application/pdf"
                  ? `Preview ${document.original_filename}`
                  : `Download ${document.original_filename}`
              }
              onClick={(event) => onPreview(event.currentTarget)}
              busy={busy}
            >
              <Eye size={16} aria-hidden="true" />
            </Button>
            <Button
              variant="quiet"
              className="icon-button"
              aria-label={`Show version history for ${document.original_filename}`}
              onClick={onVersions}
            >
              <FileClock size={16} aria-hidden="true" />
            </Button>
            {document.status === "FAILED" ? (
              <Button
                variant="quiet"
                className="icon-button"
                aria-label={`Retry processing ${document.original_filename}`}
                onClick={onRetry}
                busy={busy}
              >
                <RotateCcw size={16} aria-hidden="true" />
              </Button>
            ) : null}
            <Button
              variant="quiet"
              className="icon-button icon-button--danger"
              aria-label={`Delete ${document.original_filename}`}
              onClick={onDelete}
              busy={busy}
            >
              <Trash2 size={16} aria-hidden="true" />
            </Button>
          </div>
        </td>
      </tr>
      {versions ? (
        <tr className="version-row">
          <td colSpan={6}>
            {versionError ? (
              <p className="field__error" role="alert">
                {versionError}
              </p>
            ) : versions.length === 0 ? (
              <p>No version records are available.</p>
            ) : (
              <ul className="version-list">
                {versions.map((version) => (
                  <li key={version.id}>
                    <strong>Version {version.version_number}</strong>
                    <span className="mono-text">{version.checksum_sha256.slice(0, 16)}…</span>
                    <span>{formatBytes(version.byte_size)}</span>
                    <time dateTime={version.created_at}>{formatDate(version.created_at)}</time>
                  </li>
                ))}
              </ul>
            )}
          </td>
        </tr>
      ) : null}
    </>
  );
}
