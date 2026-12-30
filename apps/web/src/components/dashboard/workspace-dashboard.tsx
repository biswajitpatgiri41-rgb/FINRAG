"use client";

import { Activity, ArrowUpRight, FileText, ShieldCheck } from "lucide-react";
import Link from "next/link";
import { useEffect, useState } from "react";

import { useWorkspace } from "@/components/app-shell";
import { StatusBadge } from "@/components/ui/status-badge";
import { UnavailablePanel } from "@/components/unavailable-panel";
import { api, getErrorMessage, type DocumentRecord, type ProviderHealth } from "@/lib/api";
import { formatDate } from "@/lib/format";

export function WorkspaceDashboard() {
  const { activeWorkspace } = useWorkspace();
  const [documents, setDocuments] = useState<DocumentRecord[]>([]);
  const [totalDocuments, setTotalDocuments] = useState(0);
  const [provider, setProvider] = useState<ProviderHealth | null>(null);
  const [documentsLoading, setDocumentsLoading] = useState(true);
  const [providerLoading, setProviderLoading] = useState(true);
  const [documentsError, setDocumentsError] = useState("");
  const [providerError, setProviderError] = useState("");

  useEffect(() => {
    let active = true;
    setDocuments([]);
    setTotalDocuments(0);
    setProvider(null);
    setDocumentsError("");
    setProviderError("");
    if (!activeWorkspace) {
      setDocumentsLoading(false);
      setProviderLoading(false);
      return () => {
        active = false;
      };
    }

    setDocumentsLoading(true);
    setProviderLoading(true);
    void api.documents
      .list(activeWorkspace.id, 100)
      .then((response) => {
        if (!active) return;
        setDocuments(response.items);
        setTotalDocuments(response.total);
      })
      .catch((error: unknown) => {
        if (active) setDocumentsError(getErrorMessage(error));
      })
      .finally(() => {
        if (active) setDocumentsLoading(false);
      });
    void api.providers
      .nvidiaHealth()
      .then((health) => {
        if (active) setProvider(health);
      })
      .catch((error: unknown) => {
        if (active) setProviderError(getErrorMessage(error));
      })
      .finally(() => {
        if (active) setProviderLoading(false);
      });
    return () => {
      active = false;
    };
  }, [activeWorkspace]);

  if (!activeWorkspace) {
    return (
      <div className="page-stack">
        <div className="page-heading">
          <div>
            <p className="page-kicker">Workspace overview</p>
            <h1>Start with a workspace</h1>
            <p className="page-description">
              A workspace keeps source documents and research access separate.
            </p>
          </div>
        </div>
        <UnavailablePanel
          title="No workspace is available"
          description="Create a workspace in Settings before uploading documents or reviewing activity."
        />
        <Link className="button button--primary button-link" href="/settings?tab=workspace">
          Create workspace <ArrowUpRight size={15} aria-hidden="true" />
        </Link>
      </div>
    );
  }

  const processingCount = documents.filter((document) =>
    ["UPLOADED", "VALIDATING", "QUEUED", "PROCESSING", "INDEXING"].includes(document.status),
  ).length;
  const recentDocuments = documents.slice(0, 5);

  return (
    <div className="page-stack">
      <div className="page-heading dashboard-heading">
        <div>
          <p className="page-kicker">Workspace overview</p>
          <h1>{activeWorkspace.name}</h1>
          <p className="page-description">
            Source readiness and service status for this research workspace.
          </p>
        </div>
        <Link className="button button--primary button-link" href="/documents">
          <FileText size={16} aria-hidden="true" />
          Manage documents
        </Link>
      </div>

      <div className="summary-strip" aria-label="Workspace summary">
        <div className="summary-stat">
          <span>Documents</span>
          <strong>{documentsLoading ? "—" : totalDocuments}</strong>
          <small>in this workspace</small>
        </div>
        <div className="summary-stat">
          <span>Processing</span>
          <strong>{documentsLoading ? "—" : processingCount}</strong>
          <small>currently active</small>
        </div>
        <div className="summary-stat">
          <span>Model gateway</span>
          <strong className="summary-stat__status">
            {providerLoading ? "Checking" : provider?.healthy ? "Available" : "Unavailable"}
          </strong>
          <small>{provider?.model ?? "NVIDIA provider health"}</small>
        </div>
        <div className="summary-stat">
          <span>Workspace role</span>
          <strong className="summary-stat__role">{activeWorkspace.role}</strong>
          <small>access level</small>
        </div>
      </div>

      <div className="dashboard-columns">
        <section className="data-section dashboard-recent" aria-labelledby="recent-documents-title">
          <div className="section-heading">
            <div>
              <h2 id="recent-documents-title">Recent documents</h2>
              <p>Latest sources registered in this workspace.</p>
            </div>
            <Link className="text-link" href="/documents">
              View library <ArrowUpRight size={14} aria-hidden="true" />
            </Link>
          </div>
          {documentsError ? (
            <div className="inline-alert inline-alert--error" role="alert">
              {documentsError}
            </div>
          ) : documentsLoading ? (
            <div className="table-state" role="status">
              <span className="spinner" aria-hidden="true" />
              Loading workspace documents
            </div>
          ) : recentDocuments.length === 0 ? (
            <div className="table-state table-state--empty">
              <FileText size={21} aria-hidden="true" />
              <strong>No source documents yet</strong>
              <span>Upload a filing to establish the evidence base for this workspace.</span>
              <Link className="text-link" href="/documents">
                Upload a document <ArrowUpRight size={14} aria-hidden="true" />
              </Link>
            </div>
          ) : (
            <ul className="recent-list">
              {recentDocuments.map((document) => (
                <li key={document.id}>
                  <span className="recent-list__file" aria-hidden="true">
                    <FileText size={17} />
                  </span>
                  <div className="recent-list__name">
                    <strong>{document.original_filename}</strong>
                    <span>{formatDate(document.updated_at)}</span>
                  </div>
                  <StatusBadge value={document.status} />
                </li>
              ))}
            </ul>
          )}
        </section>

        <div className="dashboard-side">
          <section className="data-section service-panel" aria-labelledby="provider-title">
            <div className="section-heading">
              <div>
                <h2 id="provider-title">Model gateway</h2>
                <p>Live status from the provider health endpoint.</p>
              </div>
              <Activity size={18} aria-hidden="true" />
            </div>
            {providerError ? (
              <p className="inline-alert inline-alert--error" role="alert">
                {providerError}
              </p>
            ) : providerLoading ? (
              <p className="muted-row">Checking the configured provider…</p>
            ) : provider ? (
              <div className="provider-health">
                <div>
                  <span className="provider-health__label">NVIDIA</span>
                  <StatusBadge value={provider.healthy ? "healthy" : "unhealthy"} />
                </div>
                <p>{provider.model ?? "No model identifier returned"}</p>
                <small>
                  {provider.configured
                    ? `Checked ${formatDate(provider.checked_at)}`
                    : "Provider credentials are not configured on the server."}
                </small>
              </div>
            ) : null}
            <Link className="text-link" href="/settings?tab=models">
              Model settings <ArrowUpRight size={14} aria-hidden="true" />
            </Link>
          </section>

          <section className="evidence-note" aria-labelledby="evidence-note-title">
            <span className="evidence-note__icon" aria-hidden="true">
              <ShieldCheck size={18} />
            </span>
            <div>
              <h2 id="evidence-note-title">Evidence stays attached</h2>
              <p>
                Uploaded files remain private to this workspace. Research and report activity will
                appear here when the corresponding API is available.
              </p>
            </div>
          </section>
        </div>
      </div>
    </div>
  );
}
