"use client";

import { Activity, ArrowUpRight, FileText, MessageSquareText, ShieldCheck } from "lucide-react";
import Link from "next/link";
import { useEffect, useState } from "react";

import { useWorkspace } from "@/components/app-shell";
import { StatusBadge } from "@/components/ui/status-badge";
import { UnavailablePanel } from "@/components/unavailable-panel";
import {
  APIError,
  api,
  getErrorMessage,
  type ConversationSummary,
  type DocumentRecord,
  type WorkspaceUsageSummary,
} from "@/lib/api";
import { formatDate } from "@/lib/format";

export function WorkspaceDashboard() {
  const { activeWorkspace, providerHealth, providerLoading, providerError } = useWorkspace();
  const [documents, setDocuments] = useState<DocumentRecord[]>([]);
  const [totalDocuments, setTotalDocuments] = useState(0);
  const [documentsLoading, setDocumentsLoading] = useState(true);
  const [documentsError, setDocumentsError] = useState("");
  const [conversations, setConversations] = useState<ConversationSummary[]>([]);
  const [conversationsLoading, setConversationsLoading] = useState(true);
  const [conversationsError, setConversationsError] = useState("");
  const [usage, setUsage] = useState<WorkspaceUsageSummary | null>(null);
  const [usageError, setUsageError] = useState("");

  useEffect(() => {
    let active = true;
    setDocuments([]);
    setTotalDocuments(0);
    setDocumentsError("");
    if (!activeWorkspace) {
      setDocumentsLoading(false);
      return () => {
        active = false;
      };
    }

    setDocumentsLoading(true);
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
    return () => {
      active = false;
    };
  }, [activeWorkspace]);

  useEffect(() => {
    let active = true;
    setConversations([]);
    setConversationsError("");
    setUsage(null);
    setUsageError("");
    if (!activeWorkspace) {
      setConversationsLoading(false);
      return () => {
        active = false;
      };
    }

    setConversationsLoading(true);
    void api.research
      .conversations(activeWorkspace.id, 5)
      .then((result) => {
        if (active) setConversations(result.items);
      })
      .catch((error: unknown) => {
        if (active) setConversationsError(getErrorMessage(error));
      })
      .finally(() => {
        if (active) setConversationsLoading(false);
      });

    if (activeWorkspace.role === "OWNER" || activeWorkspace.role === "ADMIN") {
      void api.usage
        .workspace(activeWorkspace.id)
        .then((summary) => {
          if (active) setUsage(summary);
        })
        .catch((error: unknown) => {
          if (active && !(error instanceof APIError && error.status === 403)) {
            setUsageError(getErrorMessage(error));
          }
        });
    }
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
            {providerLoading
              ? "Checking"
              : providerError
                ? "Status error"
                : providerHealth?.healthy
                  ? "Available"
                  : "Unavailable"}
          </strong>
          <small>{providerHealth?.model ?? "NVIDIA provider health"}</small>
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
            ) : providerHealth ? (
              <div className="provider-health">
                <div>
                  <span className="provider-health__label">NVIDIA</span>
                  <StatusBadge value={providerHealth.healthy ? "healthy" : "unhealthy"} />
                </div>
                <p>{providerHealth.model ?? "No model identifier returned"}</p>
                <small>
                  {providerHealth.configured
                    ? `Checked ${formatDate(providerHealth.checked_at)}`
                    : "Provider credentials are not configured on the server."}
                </small>
              </div>
            ) : (
              <p className="muted-row" role="status">
                No provider status was returned.
              </p>
            )}
            <Link className="text-link" href="/settings?tab=models">
              Model settings <ArrowUpRight size={14} aria-hidden="true" />
            </Link>
          </section>

          <section
            className="data-section dashboard-activity"
            aria-labelledby="recent-research-title"
          >
            <div className="section-heading">
              <div>
                <h2 id="recent-research-title">Recent research</h2>
                <p>Saved workspace conversations.</p>
              </div>
              <MessageSquareText size={17} aria-hidden="true" />
            </div>
            {conversationsError ? (
              <p className="inline-alert inline-alert--error" role="alert">
                {conversationsError}
              </p>
            ) : conversationsLoading ? (
              <p className="muted-row" role="status">
                Loading recent research…
              </p>
            ) : conversations.length ? (
              <ul className="dashboard-conversations">
                {conversations.map((conversation) => (
                  <li key={conversation.id}>
                    <Link href={`/chat/${encodeURIComponent(conversation.id)}`}>
                      <strong>{conversation.title}</strong>
                      <span>{formatDate(conversation.updated_at)}</span>
                    </Link>
                  </li>
                ))}
              </ul>
            ) : (
              <p className="muted-row">No research conversations yet.</p>
            )}
            <Link className="text-link" href="/research/history">
              View history <ArrowUpRight size={14} aria-hidden="true" />
            </Link>
          </section>

          {activeWorkspace.role === "OWNER" || activeWorkspace.role === "ADMIN" ? (
            <section className="data-section usage-panel" aria-labelledby="usage-title">
              <div className="section-heading">
                <div>
                  <h2 id="usage-title">Model usage · 30 days</h2>
                  <p>Workspace usage summary from the API.</p>
                </div>
              </div>
              {usageError ? (
                <p className="inline-alert inline-alert--error" role="alert">
                  {usageError}
                </p>
              ) : usage ? (
                <>
                  <dl className="usage-summary">
                    <div>
                      <dt>Requests</dt>
                      <dd>{usage.request_count}</dd>
                    </div>
                    <div>
                      <dt>Tokens</dt>
                      <dd>{usage.total_tokens.toLocaleString()}</dd>
                    </div>
                    <div>
                      <dt>Cost</dt>
                      <dd>
                        {usage.cost_total === null
                          ? "Unknown"
                          : `${usage.cost_total} ${usage.currency ?? ""} (${usage.pricing_status})`}
                      </dd>
                    </div>
                  </dl>
                  {usage.pricing_status === "unknown" || usage.pricing_status === "partial" ? (
                    <p className="usage-note">
                      Cost is unavailable for some requests because pricing metadata is missing.
                    </p>
                  ) : null}
                </>
              ) : (
                <p className="muted-row" role="status">
                  No usage data is available yet.
                </p>
              )}
            </section>
          ) : null}

          <section className="evidence-note" aria-labelledby="evidence-note-title">
            <span className="evidence-note__icon" aria-hidden="true">
              <ShieldCheck size={18} />
            </span>
            <div>
              <h2 id="evidence-note-title">Evidence stays attached</h2>
              <p>Research answers retain verified source references from this workspace.</p>
            </div>
          </section>
        </div>
      </div>
    </div>
  );
}
