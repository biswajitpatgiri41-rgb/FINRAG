"use client";

import { Download, FileOutput, Search } from "lucide-react";
import Link from "next/link";
import { useCallback, useEffect, useRef, useState } from "react";

import { AppShell, useWorkspace } from "@/components/app-shell";
import { Button } from "@/components/ui/button";
import { TextField } from "@/components/ui/field";
import {
  APIError,
  api,
  getErrorMessage,
  type ConversationSummary,
  type ResearchRead,
} from "@/lib/api";
import { formatDate } from "@/lib/format";
import { downloadResearchMarkdown } from "@/lib/research-export";

interface ReportRecord {
  conversation: ConversationSummary;
  research: ResearchRead;
}

function ReportsContent() {
  const { activeWorkspace } = useWorkspace();
  const [reports, setReports] = useState<ReportRecord[]>([]);
  const [query, setQuery] = useState("");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const activeWorkspaceIdRef = useRef<string | null>(activeWorkspace?.id ?? null);
  activeWorkspaceIdRef.current = activeWorkspace?.id ?? null;

  const load = useCallback(async () => {
    if (!activeWorkspace) {
      setReports([]);
      setLoading(false);
      return;
    }
    const workspaceId = activeWorkspace.id;
    setLoading(true);
    setError("");
    try {
      const conversations = await api.research.conversations(workspaceId, 50);
      const results = await Promise.all(
        conversations.items.map(async (conversation) => {
          try {
            const research = await api.research.result(workspaceId, conversation.id);
            return research.answer ? { conversation, research } : null;
          } catch (requestError) {
            if (requestError instanceof APIError && requestError.status === 404) return null;
            throw requestError;
          }
        }),
      );
      if (activeWorkspaceIdRef.current !== workspaceId) return;
      setReports(results.filter((item): item is ReportRecord => item !== null));
    } catch (requestError) {
      if (activeWorkspaceIdRef.current === workspaceId) setError(getErrorMessage(requestError));
    } finally {
      if (activeWorkspaceIdRef.current === workspaceId) setLoading(false);
    }
  }, [activeWorkspace]);

  useEffect(() => {
    void load();
  }, [load]);

  const normalizedQuery = query.trim().toLocaleLowerCase();
  const visible = reports.filter(
    ({ conversation, research }) =>
      conversation.title.toLocaleLowerCase().includes(normalizedQuery) ||
      research.answer?.toLocaleLowerCase().includes(normalizedQuery),
  );

  return (
    <div className="page-stack">
      <header className="page-heading">
        <div>
          <p className="page-kicker">Saved research outputs</p>
          <h1>Reports</h1>
          <p className="page-description">
            Completed answers from persistent conversations in{" "}
            {activeWorkspace?.name ?? "this workspace"}. Download an evidence-linked Markdown copy
            at any time.
          </p>
        </div>
        <Link className="button button--primary button-link" href="/research">
          New research
        </Link>
      </header>
      {!activeWorkspace ? (
        <p className="muted-row">Select a workspace to view its research outputs.</p>
      ) : (
        <section className="data-section" aria-labelledby="reports-title">
          <div className="section-heading">
            <div>
              <h2 id="reports-title">Research outputs</h2>
              <p>{reports.length} completed conversation results</p>
            </div>
            <Button type="button" variant="quiet" onClick={() => void load()} disabled={loading}>
              Refresh
            </Button>
          </div>
          <label className="history-search" htmlFor="report-search">
            <Search size={16} aria-hidden="true" />
            <span className="visually-hidden">Search reports</span>
            <TextField
              id="report-search"
              type="search"
              placeholder="Search report titles and answers"
              value={query}
              onChange={(event) => setQuery(event.target.value)}
            />
          </label>
          {error ? (
            <p className="inline-alert inline-alert--error" role="alert">
              {error}
            </p>
          ) : loading ? (
            <p className="table-state" role="status">
              Loading saved research outputs…
            </p>
          ) : visible.length === 0 ? (
            <div className="table-state table-state--empty">
              <FileOutput size={22} aria-hidden="true" />
              <strong>{reports.length ? "No outputs match" : "No completed reports yet"}</strong>
              <span>
                {reports.length
                  ? "Try another search term."
                  : "Complete a research conversation to create a persistent output."}
              </span>
              {!reports.length ? (
                <Link className="text-link" href="/research">
                  Start research
                </Link>
              ) : null}
            </div>
          ) : (
            <ul className="report-list">
              {visible.map(({ conversation, research }) => (
                <li key={conversation.id}>
                  <div className="report-list__content">
                    <div className="report-list__heading">
                      <Link href={`/chat/${encodeURIComponent(conversation.id)}`}>
                        <h3>{conversation.title}</h3>
                      </Link>
                      <span>
                        {formatDate(conversation.updated_at)} · {research.verified_citations.length}{" "}
                        verified {research.verified_citations.length === 1 ? "source" : "sources"}
                      </span>
                    </div>
                    <p>{research.answer}</p>
                    {research.status === "insufficient_evidence" ? (
                      <span className="evidence-status">Insufficient evidence</span>
                    ) : null}
                  </div>
                  <Button
                    type="button"
                    variant="secondary"
                    onClick={() =>
                      downloadResearchMarkdown(
                        conversation.title,
                        research.answer ?? "",
                        research.verified_citations,
                      )
                    }
                  >
                    <Download size={15} aria-hidden="true" />
                    Download
                  </Button>
                </li>
              ))}
            </ul>
          )}
        </section>
      )}
    </div>
  );
}

export default function ReportsPage() {
  return (
    <AppShell active="reports">
      <ReportsContent />
    </AppShell>
  );
}
