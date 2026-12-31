"use client";

import { BookOpen, Copy, Download, FileText, RotateCcw, Send, Square, X } from "lucide-react";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useRef, useState, type FormEvent } from "react";

import { useWorkspace } from "@/components/app-shell";
import { Button } from "@/components/ui/button";
import {
  APIError,
  api,
  getErrorMessage,
  type DocumentRecord,
  type EvidenceCitation,
} from "@/lib/api";
import { downloadResearchMarkdown } from "@/lib/research-export";

interface ResearchMessage {
  id: string;
  role: "user" | "assistant";
  content: string;
  citations: EvidenceCitation[];
  status?: "completed" | "insufficient_evidence" | "interrupted" | "error";
}

const promptSuggestions = [
  "Summarize the latest reported revenue and its fiscal period.",
  "What risks does management identify in the available filings?",
  "Compare the evidence for the company’s operating performance.",
];

function isRecord(value: unknown): value is Record<string, unknown> {
  return Boolean(value && typeof value === "object" && !Array.isArray(value));
}

function evidenceForChunk(executions: Array<{ result: unknown }>, chunkId: string): string | null {
  for (const execution of executions) {
    if (!isRecord(execution.result)) continue;
    const result = "result" in execution.result ? execution.result.result : execution.result;
    if (!isRecord(result) || !isRecord(result.data)) continue;
    const evidence = result.data.evidence;
    if (!Array.isArray(evidence)) continue;
    for (const item of evidence) {
      if (!isRecord(item) || !isRecord(item.citation)) continue;
      if (item.citation.chunk_id === chunkId && typeof item.text === "string") {
        return item.text;
      }
    }
  }
  return null;
}

function saveBlob(blob: Blob, filename: string): void {
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  link.click();
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}

export function ResearchWorkspace({ conversationId }: { conversationId?: string }) {
  const router = useRouter();
  const { activeWorkspace } = useWorkspace();
  const [documents, setDocuments] = useState<DocumentRecord[]>([]);
  const [documentError, setDocumentError] = useState("");
  const [messages, setMessages] = useState<ResearchMessage[]>([]);
  const [executions, setExecutions] = useState<Array<{ result: unknown }>>([]);
  const [query, setQuery] = useState("");
  const [selectedDocumentIds, setSelectedDocumentIds] = useState<string[]>([]);
  const [loadingConversation, setLoadingConversation] = useState(Boolean(conversationId));
  const [loadingDocuments, setLoadingDocuments] = useState(true);
  const [generating, setGenerating] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [preview, setPreview] = useState<{ url: string; title: string; page: number } | null>(null);
  const [copiedMessageId, setCopiedMessageId] = useState("");
  const controllerRef = useRef<AbortController | null>(null);
  const previewDialogRef = useRef<HTMLDialogElement>(null);
  const previewTriggerRef = useRef<HTMLElement | null>(null);
  const lastSubmittedQueryRef = useRef("");
  const activeWorkspaceIdRef = useRef<string | null>(activeWorkspace?.id ?? null);
  activeWorkspaceIdRef.current = activeWorkspace?.id ?? null;

  const loadDocuments = useCallback(async () => {
    if (!activeWorkspace) {
      setDocuments([]);
      setLoadingDocuments(false);
      return;
    }
    const workspaceId = activeWorkspace.id;
    setLoadingDocuments(true);
    setDocumentError("");
    try {
      const result = await api.documents.list(workspaceId, 500);
      if (activeWorkspaceIdRef.current !== workspaceId) return;
      setDocuments(result.items.filter((document) => document.status === "READY"));
    } catch (requestError) {
      if (activeWorkspaceIdRef.current === workspaceId) {
        setDocumentError(getErrorMessage(requestError));
      }
    } finally {
      if (activeWorkspaceIdRef.current === workspaceId) setLoadingDocuments(false);
    }
  }, [activeWorkspace]);

  useEffect(() => {
    void loadDocuments();
  }, [loadDocuments]);

  useEffect(() => {
    if (!conversationId || !activeWorkspace) {
      setMessages([]);
      setExecutions([]);
      setLoadingConversation(false);
      return;
    }
    let active = true;
    setMessages([]);
    setExecutions([]);
    setLoadingConversation(true);
    setError("");
    void api.research
      .conversation(activeWorkspace.id, conversationId)
      .then(async (conversation) => {
        if (!active) return;
        const existingMessages: ResearchMessage[] = conversation.messages
          .filter(
            (message): message is typeof message & { role: "user" | "assistant" } =>
              message.role === "user" || message.role === "assistant",
          )
          .map((message) => ({
            id: message.id,
            role: message.role,
            content: message.content,
            citations: [],
          }));
        const toolHistory = conversation.tool_executions.map((execution) => ({
          result: execution.result,
        }));
        const latestAssistant = [...existingMessages]
          .reverse()
          .find((item) => item.role === "assistant");
        let citations: EvidenceCitation[] = [];
        let status: ResearchMessage["status"] = "completed";
        if (latestAssistant) {
          try {
            const result = await api.research.result(activeWorkspace.id, conversationId);
            citations = result.verified_citations;
            status =
              result.status === "insufficient_evidence" ? "insufficient_evidence" : "completed";
          } catch (resultError) {
            if (!(resultError instanceof APIError && resultError.status === 404)) throw resultError;
          }
        }
        if (!active) return;
        if (latestAssistant) {
          existingMessages[existingMessages.indexOf(latestAssistant)] = {
            ...latestAssistant,
            citations,
            status,
          };
        }
        setMessages(existingMessages);
        setExecutions(toolHistory);
      })
      .catch((requestError: unknown) => {
        if (active) setError(getErrorMessage(requestError));
      })
      .finally(() => {
        if (active) setLoadingConversation(false);
      });
    return () => {
      active = false;
    };
  }, [activeWorkspace, conversationId]);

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

  useEffect(() => {
    return () => controllerRef.current?.abort();
  }, []);

  useEffect(() => {
    controllerRef.current?.abort();
    setPreview(null);
  }, [activeWorkspace?.id]);

  const readyDocuments = documents;
  const allDocumentsSelected = selectedDocumentIds.length === 0;
  const latestAssistant = [...messages].reverse().find((message) => message.role === "assistant");
  const lastUserMessage = [...messages].reverse().find((message) => message.role === "user");

  async function runQuery(text: string): Promise<void> {
    const normalized = text.trim();
    if (!activeWorkspace || !normalized || controllerRef.current) return;
    const workspaceId = activeWorkspace.id;

    setError("");
    setNotice("");
    setQuery("");
    lastSubmittedQueryRef.current = normalized;
    const userMessage: ResearchMessage = {
      id: crypto.randomUUID(),
      role: "user",
      content: normalized,
      citations: [],
    };
    const assistantMessage: ResearchMessage = {
      id: crypto.randomUUID(),
      role: "assistant",
      content: "",
      citations: [],
    };
    setMessages((current) => [...current, userMessage, assistantMessage]);
    setGenerating(true);
    const controller = new AbortController();
    controllerRef.current = controller;
    try {
      await api.research.stream(
        {
          workspace_id: workspaceId,
          query: normalized,
          conversation_id: conversationId ?? null,
          document_ids: selectedDocumentIds.length ? selectedDocumentIds : [],
        },
        {
          signal: controller.signal,
          onToken: (token) => {
            if (activeWorkspaceIdRef.current !== workspaceId) return;
            setMessages((current) =>
              current.map((message) =>
                message.id === assistantMessage.id
                  ? { ...message, content: message.content + token }
                  : message,
              ),
            );
          },
          onComplete: (result) => {
            if (activeWorkspaceIdRef.current !== workspaceId) return;
            const answer = result.answer ?? "The research workflow returned no answer.";
            setMessages((current) =>
              current.map((message) =>
                message.id === assistantMessage.id
                  ? {
                      ...message,
                      content: answer,
                      citations: result.verified_citations,
                      status: result.status,
                    }
                  : message,
              ),
            );
            setExecutions(result.tool_history);
            if (!conversationId) router.replace(`/chat/${result.conversation_id}`);
          },
        },
      );
    } catch (streamError) {
      if (controller.signal.aborted) {
        setMessages((current) =>
          current.map((message) =>
            message.id === assistantMessage.id ? { ...message, status: "interrupted" } : message,
          ),
        );
        setNotice("Generation stopped. Retry the question to start a new research turn.");
      } else {
        const message = getErrorMessage(streamError);
        setError(message);
        setMessages((current) =>
          current.map((item) =>
            item.id === assistantMessage.id ? { ...item, status: "error" } : item,
          ),
        );
      }
    } finally {
      if (controllerRef.current === controller) controllerRef.current = null;
      setGenerating(false);
    }
  }

  function submit(event: FormEvent<HTMLFormElement>): void {
    event.preventDefault();
    void runQuery(query);
  }

  function stopGeneration(): void {
    controllerRef.current?.abort();
  }

  async function copyAnswer(message: ResearchMessage): Promise<void> {
    try {
      await navigator.clipboard.writeText(message.content);
      setCopiedMessageId(message.id);
      window.setTimeout(() => setCopiedMessageId(""), 1500);
    } catch {
      setError("Clipboard access was denied. Select and copy the answer text.");
    }
  }

  async function openCitation(citation: EvidenceCitation, trigger: HTMLElement): Promise<void> {
    if (!activeWorkspace) return;
    const workspaceId = activeWorkspace.id;
    setError("");
    try {
      const blob = await api.documents.download(workspaceId, citation.document_id);
      if (activeWorkspaceIdRef.current !== workspaceId) return;
      if (citation.filename.toLowerCase().endsWith(".pdf") || blob.type === "application/pdf") {
        previewTriggerRef.current = trigger;
        setPreview({
          url: URL.createObjectURL(blob),
          title: citation.document_title,
          page: citation.page_number,
        });
      } else {
        saveBlob(blob, citation.filename);
      }
    } catch (requestError) {
      setError(getErrorMessage(requestError));
    }
  }

  function closePreview(): void {
    const url = preview?.url;
    setPreview(null);
    if (url) window.setTimeout(() => URL.revokeObjectURL(url), 1000);
    previewTriggerRef.current?.focus();
  }

  function downloadAnswer(message: ResearchMessage): void {
    downloadResearchMarkdown("FINRAG research", message.content, message.citations);
  }

  if (!activeWorkspace) {
    return (
      <section className="state-panel state-panel--unavailable">
        <div>
          <h2>Select a workspace to research</h2>
          <p>Research is scoped to the active workspace and its authorized documents.</p>
        </div>
      </section>
    );
  }

  return (
    <div className="page-stack research-page">
      <header className="page-heading research-heading">
        <div>
          <p className="page-kicker">Evidence-backed analysis</p>
          <h1>{conversationId ? "Research conversation" : "Research"}</h1>
          <p className="page-description">
            Ask a question. Findings stream from the research workflow, with verified sources
            attached.
          </p>
        </div>
        <span className="research-workspace-label">{activeWorkspace.name}</span>
      </header>

      <div className="research-layout">
        <section className="research-main" aria-label="Research conversation">
          {loadingConversation ? (
            <div className="table-state" role="status">
              <span className="spinner" aria-hidden="true" />
              Loading conversation
            </div>
          ) : messages.length === 0 ? (
            <div className="research-empty">
              <BookOpen size={23} strokeWidth={1.6} aria-hidden="true" />
              <h2>Start with a source-backed question</h2>
              <p>
                Answers use documents in this workspace. If the evidence is not sufficient, FINRAG
                will say so.
              </p>
              <div className="prompt-suggestions" aria-label="Suggested questions">
                {promptSuggestions.map((prompt) => (
                  <button
                    className="prompt-suggestion"
                    key={prompt}
                    type="button"
                    onClick={() => setQuery(prompt)}
                  >
                    {prompt}
                  </button>
                ))}
              </div>
            </div>
          ) : (
            <ol className="chat-transcript" aria-label="Conversation messages">
              {messages.map((message) => (
                <li className={`chat-message chat-message--${message.role}`} key={message.id}>
                  <div className="chat-message__meta">
                    <span>{message.role === "user" ? "You" : "FINRAG"}</span>
                    {message.status === "insufficient_evidence" ? (
                      <span className="evidence-status">Insufficient evidence</span>
                    ) : null}
                    {message.status === "interrupted" ? (
                      <span className="evidence-status">Generation stopped</span>
                    ) : null}
                  </div>
                  {message.content ? (
                    <div className="chat-message__content">{message.content}</div>
                  ) : message.role === "assistant" && generating ? (
                    <p className="chat-typing" role="status">
                      <span className="spinner" aria-hidden="true" />
                      Researching sources and preparing a cited response
                    </p>
                  ) : message.status === "error" ? (
                    <p className="chat-message__error">The response was not completed.</p>
                  ) : null}

                  {message.role === "assistant" && message.citations.length > 0 ? (
                    <section className="citation-list" aria-label="Verified sources">
                      <h3>Verified sources</h3>
                      <ul>
                        {message.citations.map((citation) => {
                          const excerpt = evidenceForChunk(executions, citation.chunk_id);
                          return (
                            <li key={citation.chunk_id}>
                              <div className="citation-list__details">
                                <strong>{citation.document_title}</strong>
                                <span>
                                  Page {citation.page_number}
                                  {citation.section ? ` · ${citation.section}` : ""}
                                  {citation.source_type === "table" ? " · Table evidence" : ""}
                                </span>
                                {excerpt ? <p>{excerpt}</p> : null}
                              </div>
                              <Button
                                type="button"
                                variant="quiet"
                                className="citation-open"
                                onClick={(event) =>
                                  void openCitation(citation, event.currentTarget)
                                }
                              >
                                {citation.filename.toLowerCase().endsWith(".pdf")
                                  ? "Open page"
                                  : "Download source"}
                              </Button>
                            </li>
                          );
                        })}
                      </ul>
                    </section>
                  ) : null}
                  {message.role === "assistant" && message.content && message.status !== "error" ? (
                    <div className="chat-actions">
                      <Button
                        type="button"
                        variant="quiet"
                        className="chat-action"
                        onClick={() => void copyAnswer(message)}
                      >
                        <Copy size={14} aria-hidden="true" />
                        {copiedMessageId === message.id ? "Copied" : "Copy"}
                      </Button>
                      <Button
                        type="button"
                        variant="quiet"
                        className="chat-action"
                        onClick={() => downloadAnswer(message)}
                      >
                        <Download size={14} aria-hidden="true" />
                        Download
                      </Button>
                      {!generating && message.id === latestAssistant?.id && lastUserMessage ? (
                        <Button
                          type="button"
                          variant="quiet"
                          className="chat-action"
                          onClick={() => void runQuery(lastUserMessage.content)}
                        >
                          <RotateCcw size={14} aria-hidden="true" />
                          Regenerate
                        </Button>
                      ) : null}
                    </div>
                  ) : null}
                </li>
              ))}
            </ol>
          )}

          <p className="visually-hidden" role="status" aria-live="polite">
            {generating ? "Research response is streaming." : ""}
          </p>
          {error ? (
            <div className="inline-alert inline-alert--error" role="alert">
              <span>{error}</span>
              {!generating && lastSubmittedQueryRef.current ? (
                <Button
                  type="button"
                  variant="quiet"
                  className="chat-action"
                  onClick={() => void runQuery(lastSubmittedQueryRef.current)}
                >
                  <RotateCcw size={14} aria-hidden="true" />
                  Try again
                </Button>
              ) : null}
            </div>
          ) : null}
          {notice ? (
            <p className="form-message" role="status">
              {notice}
            </p>
          ) : null}

          <form className="research-composer" onSubmit={submit}>
            <label htmlFor="research-question">Research question</label>
            <textarea
              id="research-question"
              className="research-composer__input"
              value={query}
              onChange={(event) => setQuery(event.target.value)}
              placeholder="Ask a question about the documents in this workspace…"
              maxLength={4000}
              rows={3}
              disabled={generating}
              required
            />
            <div className="research-composer__footer">
              <span>Answers are limited to verified workspace evidence.</span>
              {generating ? (
                <Button type="button" variant="danger" onClick={stopGeneration}>
                  <Square size={14} aria-hidden="true" />
                  Stop
                </Button>
              ) : (
                <Button type="submit" disabled={!query.trim()}>
                  <Send size={14} aria-hidden="true" />
                  Ask FINRAG
                </Button>
              )}
            </div>
          </form>
        </section>

        <aside className="research-sources" aria-label="Research source scope">
          <div className="research-sources__heading">
            <FileText size={17} aria-hidden="true" />
            <div>
              <h2>Source scope</h2>
              <p>
                {allDocumentsSelected
                  ? "All ready documents"
                  : `${selectedDocumentIds.length} selected`}
              </p>
            </div>
          </div>
          <p className="research-sources__hint">
            Select specific files or leave all unchecked to search every ready document in this
            workspace.
          </p>
          {documentError ? (
            <p className="inline-alert inline-alert--error" role="alert">
              {documentError}
            </p>
          ) : loadingDocuments ? (
            <p className="muted-row" role="status">
              Loading ready documents…
            </p>
          ) : readyDocuments.length === 0 ? (
            <p className="muted-row">No indexed documents are ready for research yet.</p>
          ) : (
            <fieldset className="source-scope-list" disabled={generating}>
              <legend className="visually-hidden">Limit research to selected documents</legend>
              {readyDocuments.map((document) => (
                <label key={document.id} className="source-scope-item">
                  <input
                    type="checkbox"
                    checked={selectedDocumentIds.includes(document.id)}
                    onChange={(event) => {
                      setSelectedDocumentIds((current) =>
                        event.target.checked
                          ? [...current, document.id]
                          : current.filter((id) => id !== document.id),
                      );
                    }}
                  />
                  <span>{document.original_filename}</span>
                </label>
              ))}
            </fieldset>
          )}
        </aside>
      </div>

      <dialog
        ref={previewDialogRef}
        className="source-preview-dialog"
        aria-label={preview ? `Source preview: ${preview.title}` : "Source preview"}
        onCancel={(event) => {
          event.preventDefault();
          closePreview();
        }}
      >
        {preview ? (
          <>
            <header className="source-preview-dialog__header">
              <div>
                <strong>{preview.title}</strong>
                <span>Page {preview.page}</span>
              </div>
              <Button
                type="button"
                variant="quiet"
                aria-label="Close source preview"
                onClick={closePreview}
              >
                <X size={17} aria-hidden="true" />
              </Button>
            </header>
            <iframe
              title={`${preview.title}, page ${preview.page}`}
              src={`${preview.url}#page=${preview.page}`}
            />
          </>
        ) : null}
      </dialog>
    </div>
  );
}
