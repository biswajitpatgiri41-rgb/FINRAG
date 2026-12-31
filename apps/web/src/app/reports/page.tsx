"use client";

import { Download, FileOutput, Search } from "lucide-react";
import Link from "next/link";
import { FormEvent, useCallback, useEffect, useRef, useState } from "react";

import { AppShell, useWorkspace } from "@/components/app-shell";
import { Button } from "@/components/ui/button";
import { TextField } from "@/components/ui/field";
import {
  APIError,
  api,
  getErrorMessage,
  type ConversationSummary,
  type ReportFormat,
  type ReportRecord,
  type ReportType,
  type ResearchRead,
} from "@/lib/api";
import { formatDate } from "@/lib/format";

interface SourceConversation {
  conversation: ConversationSummary;
  research: ResearchRead;
}

const REPORT_TYPES: { value: ReportType; label: string }[] = [
  { value: "company_overview", label: "Company financial overview" },
  { value: "annual_performance", label: "Annual performance" },
  { value: "quarterly_performance", label: "Quarterly performance" },
  { value: "ratio_analysis", label: "Financial ratio analysis" },
  { value: "profitability", label: "Profitability analysis" },
  { value: "cash_flow", label: "Cash-flow analysis" },
  { value: "balance_sheet", label: "Balance-sheet analysis" },
  { value: "peer_comparison", label: "Peer comparison" },
  { value: "earnings_call", label: "Earnings-call analysis" },
  { value: "risk_assessment", label: "Risk assessment" },
  { value: "custom", label: "Custom research report" },
];
const REPORT_FORMATS: ReportFormat[] = ["pdf", "docx", "xlsx"];

function ReportsContent() {
  const { activeWorkspace } = useWorkspace();
  const [reports, setReports] = useState<ReportRecord[]>([]);
  const [sources, setSources] = useState<SourceConversation[]>([]);
  const [query, setQuery] = useState("");
  const [selectedConversationId, setSelectedConversationId] = useState("");
  const [title, setTitle] = useState("");
  const [reportType, setReportType] = useState<ReportType>("company_overview");
  const [customFocus, setCustomFocus] = useState("");
  const [formats, setFormats] = useState<ReportFormat[]>(["pdf", "docx", "xlsx"]);
  const [loading, setLoading] = useState(true);
  const [creating, setCreating] = useState(false);
  const [downloadingId, setDownloadingId] = useState<string | null>(null);
  const [error, setError] = useState("");
  const [actionError, setActionError] = useState("");
  const activeWorkspaceIdRef = useRef<string | null>(activeWorkspace?.id ?? null);
  activeWorkspaceIdRef.current = activeWorkspace?.id ?? null;

  const load = useCallback(
    async (showLoading = true) => {
      if (!activeWorkspace) {
        setReports([]);
        setSources([]);
        setLoading(false);
        return;
      }
      const workspaceId = activeWorkspace.id;
      if (showLoading) setLoading(true);
      setError("");
      try {
        const [reportList, conversations] = await Promise.all([
          api.reports.list(workspaceId),
          api.research.conversations(workspaceId, 50),
        ]);
        const results = await Promise.all(
          conversations.items.map(async (conversation) => {
            try {
              const research = await api.research.result(workspaceId, conversation.id);
              return research.answer && research.verified_citations.length
                ? { conversation, research }
                : null;
            } catch (requestError) {
              if (requestError instanceof APIError && requestError.status === 404) return null;
              throw requestError;
            }
          }),
        );
        if (activeWorkspaceIdRef.current !== workspaceId) return;
        setReports(reportList.items);
        setSources(results.filter((item): item is SourceConversation => item !== null));
      } catch (requestError) {
        if (activeWorkspaceIdRef.current === workspaceId) setError(getErrorMessage(requestError));
      } finally {
        if (activeWorkspaceIdRef.current === workspaceId && showLoading) setLoading(false);
      }
    },
    [activeWorkspace],
  );

  useEffect(() => {
    void load();
  }, [load]);

  const hasPending = reports.some(
    (report) => report.status === "queued" || report.status === "running",
  );
  useEffect(() => {
    if (!hasPending) return undefined;
    const timer = window.setInterval(() => void load(false), 4000);
    return () => window.clearInterval(timer);
  }, [hasPending, load]);

  useEffect(() => {
    const source = sources.find((item) => item.conversation.id === selectedConversationId);
    if (source && !title) setTitle(`${source.conversation.title} — Financial research`);
  }, [selectedConversationId, sources, title]);

  const normalizedQuery = query.trim().toLocaleLowerCase();
  const visible = reports.filter((report) =>
    report.title.toLocaleLowerCase().includes(normalizedQuery),
  );

  function toggleFormat(format: ReportFormat) {
    setFormats((current) =>
      current.includes(format) ? current.filter((value) => value !== format) : [...current, format],
    );
  }

  async function createReport(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!activeWorkspace || creating) return;
    setCreating(true);
    setActionError("");
    try {
      const report = await api.reports.create(activeWorkspace.id, selectedConversationId, {
        title,
        report_type: reportType,
        formats,
        custom_focus: reportType === "custom" ? customFocus : null,
      });
      setReports((current) => [report, ...current]);
    } catch (requestError) {
      setActionError(getErrorMessage(requestError));
    } finally {
      setCreating(false);
    }
  }

  async function retryReport(reportId: string) {
    if (!activeWorkspace) return;
    setActionError("");
    try {
      const updated = await api.reports.retry(activeWorkspace.id, reportId);
      setReports((current) => current.map((item) => (item.id === reportId ? updated : item)));
    } catch (requestError) {
      setActionError(getErrorMessage(requestError));
    }
  }

  async function downloadReport(report: ReportRecord, format: ReportFormat) {
    if (!activeWorkspace || downloadingId) return;
    setDownloadingId(report.id);
    setActionError("");
    try {
      const blob = await api.reports.download(activeWorkspace.id, report.id, format);
      const objectUrl = URL.createObjectURL(blob);
      const anchor = document.createElement("a");
      anchor.href = objectUrl;
      anchor.download = `${report.title}.${format}`;
      document.body.appendChild(anchor);
      anchor.click();
      anchor.remove();
      window.setTimeout(() => URL.revokeObjectURL(objectUrl), 1000);
    } catch (requestError) {
      setActionError(getErrorMessage(requestError));
    } finally {
      setDownloadingId(null);
    }
  }

  return (
    <div className="page-stack">
      <header className="page-heading">
        <div>
          <p className="page-kicker">Evidence-backed exports</p>
          <h1>Research reports</h1>
          <p className="page-description">
            Generate durable PDF, DOCX, and XLSX reports from a completed, cited research
            conversation in {activeWorkspace?.name ?? "this workspace"}.
          </p>
        </div>
        <Link className="button button--primary button-link" href="/research">
          New research
        </Link>
      </header>
      {!activeWorkspace ? (
        <p className="muted-row">Select a workspace to view and create reports.</p>
      ) : (
        <>
          <section className="data-section" aria-labelledby="create-report-title">
            <div className="section-heading">
              <div>
                <h2 id="create-report-title">Create a report</h2>
                <p>
                  Source conversations are limited to completed answers with verified citations.
                </p>
              </div>
            </div>
            <form className="report-create-form" onSubmit={(event) => void createReport(event)}>
              <label>
                Source conversation
                <select
                  required
                  value={selectedConversationId}
                  onChange={(event) => {
                    setSelectedConversationId(event.target.value);
                    setTitle("");
                  }}
                >
                  <option value="">Choose a cited research conversation</option>
                  {sources.map(({ conversation }) => (
                    <option key={conversation.id} value={conversation.id}>
                      {conversation.title} · {formatDate(conversation.updated_at)}
                    </option>
                  ))}
                </select>
              </label>
              <label>
                Report title
                <TextField
                  required
                  minLength={1}
                  maxLength={300}
                  value={title}
                  onChange={(event) => setTitle(event.target.value)}
                />
              </label>
              <label>
                Report type
                <select
                  value={reportType}
                  onChange={(event) => setReportType(event.target.value as ReportType)}
                >
                  {REPORT_TYPES.map((item) => (
                    <option key={item.value} value={item.value}>
                      {item.label}
                    </option>
                  ))}
                </select>
              </label>
              {reportType === "custom" ? (
                <label>
                  Custom focus
                  <TextField
                    required
                    maxLength={2000}
                    value={customFocus}
                    onChange={(event) => setCustomFocus(event.target.value)}
                  />
                </label>
              ) : null}
              <fieldset>
                <legend>Export formats</legend>
                {REPORT_FORMATS.map((format) => (
                  <label key={format}>
                    <input
                      type="checkbox"
                      checked={formats.includes(format)}
                      onChange={() => toggleFormat(format)}
                    />
                    {format.toUpperCase()}
                  </label>
                ))}
              </fieldset>
              {actionError ? (
                <p className="inline-alert inline-alert--error" role="alert">
                  {actionError}
                </p>
              ) : null}
              <Button
                type="submit"
                variant="primary"
                disabled={
                  creating ||
                  !selectedConversationId ||
                  !title.trim() ||
                  formats.length === 0 ||
                  (reportType === "custom" && !customFocus.trim())
                }
              >
                {creating ? "Queueing report…" : "Generate report"}
              </Button>
            </form>
          </section>

          <section className="data-section" aria-labelledby="reports-title">
            <div className="section-heading">
              <div>
                <h2 id="reports-title">Report jobs</h2>
                <p>
                  {reports.length} saved report{reports.length === 1 ? "" : "s"}
                </p>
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
                placeholder="Search report titles"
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
                Loading report jobs…
              </p>
            ) : visible.length === 0 ? (
              <div className="table-state table-state--empty">
                <FileOutput size={22} aria-hidden="true" />
                <strong>{reports.length ? "No reports match" : "No reports yet"}</strong>
                <span>
                  {reports.length
                    ? "Try another search term."
                    : sources.length
                      ? "Choose a cited conversation above to create a report."
                      : "Complete research with verified citations before creating a report."}
                </span>
              </div>
            ) : (
              <ul className="report-list">
                {visible.map((report) => (
                  <li key={report.id}>
                    <div className="report-list__content">
                      <div className="report-list__heading">
                        <Link href={`/chat/${encodeURIComponent(report.conversation_id)}`}>
                          <h3>{report.title}</h3>
                        </Link>
                        <span>
                          {report.report_type.replaceAll("_", " ")} ·{" "}
                          {formatDate(report.created_at)}
                        </span>
                      </div>
                      <p>
                        Status: <strong>{report.status}</strong>
                        {report.status === "running" || report.status === "queued"
                          ? ` · attempt ${report.attempt_count}`
                          : ""}
                      </p>
                      {report.failure_code ? (
                        <p className="inline-alert inline-alert--error">
                          Generation failed ({report.failure_code}).
                        </p>
                      ) : null}
                    </div>
                    <div className="report-list__actions">
                      {report.status === "completed"
                        ? report.available_formats.map(({ format }) => (
                            <Button
                              key={format}
                              type="button"
                              variant="secondary"
                              disabled={downloadingId === report.id}
                              onClick={() => void downloadReport(report, format)}
                            >
                              <Download size={15} aria-hidden="true" />
                              {downloadingId === report.id ? "Preparing…" : format.toUpperCase()}
                            </Button>
                          ))
                        : null}
                      {report.status === "failed" ? (
                        <Button
                          type="button"
                          variant="secondary"
                          onClick={() => void retryReport(report.id)}
                        >
                          Retry report
                        </Button>
                      ) : null}
                    </div>
                  </li>
                ))}
              </ul>
            )}
          </section>
        </>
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
