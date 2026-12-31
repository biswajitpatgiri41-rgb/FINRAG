"use client";

import { MessageSquareText, Plus, Search, Trash2 } from "lucide-react";
import Link from "next/link";
import { useCallback, useEffect, useRef, useState } from "react";

import { useWorkspace } from "@/components/app-shell";
import { Button } from "@/components/ui/button";
import { TextField } from "@/components/ui/field";
import { api, getErrorMessage, type ConversationSummary } from "@/lib/api";
import { formatDate } from "@/lib/format";

export function ResearchHistory() {
  const { activeWorkspace } = useWorkspace();
  const [items, setItems] = useState<ConversationSummary[]>([]);
  const [query, setQuery] = useState("");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [busyId, setBusyId] = useState("");
  const activeWorkspaceIdRef = useRef<string | null>(activeWorkspace?.id ?? null);
  activeWorkspaceIdRef.current = activeWorkspace?.id ?? null;

  const load = useCallback(async () => {
    if (!activeWorkspace) {
      setItems([]);
      setLoading(false);
      return;
    }
    const workspaceId = activeWorkspace.id;
    setLoading(true);
    setError("");
    try {
      const result = await api.research.conversations(workspaceId, 100);
      if (activeWorkspaceIdRef.current !== workspaceId) return;
      setItems(result.items);
    } catch (requestError) {
      if (activeWorkspaceIdRef.current === workspaceId) setError(getErrorMessage(requestError));
    } finally {
      if (activeWorkspaceIdRef.current === workspaceId) setLoading(false);
    }
  }, [activeWorkspace]);

  useEffect(() => {
    void load();
  }, [load]);

  async function removeConversation(item: ConversationSummary): Promise<void> {
    if (!activeWorkspace || !window.confirm(`Delete “${item.title}” from research history?`)) {
      return;
    }
    setBusyId(item.id);
    setError("");
    try {
      await api.research.deleteConversation(activeWorkspace.id, item.id);
      setItems((current) => current.filter((entry) => entry.id !== item.id));
    } catch (requestError) {
      setError(getErrorMessage(requestError));
    } finally {
      setBusyId("");
    }
  }

  const visibleItems = items.filter((item) =>
    item.title.toLocaleLowerCase().includes(query.trim().toLocaleLowerCase()),
  );

  if (!activeWorkspace) {
    return <p className="muted-row">Select a workspace to view its research history.</p>;
  }

  return (
    <div className="page-stack">
      <header className="page-heading">
        <div>
          <p className="page-kicker">Past work</p>
          <h1>Research history</h1>
          <p className="page-description">
            Saved conversations from {activeWorkspace.name}. Search titles or resume a conversation.
          </p>
        </div>
        <Link className="button button--primary button-link" href="/research">
          <Plus size={15} aria-hidden="true" />
          New research
        </Link>
      </header>

      <section className="data-section" aria-labelledby="history-list-title">
        <div className="section-heading">
          <div>
            <h2 id="history-list-title">Conversations</h2>
            <p>{items.length} most recent conversations</p>
          </div>
          <Button type="button" variant="quiet" onClick={() => void load()} disabled={loading}>
            Refresh
          </Button>
        </div>
        <label className="history-search" htmlFor="conversation-search">
          <Search size={16} aria-hidden="true" />
          <span className="visually-hidden">Search conversation titles</span>
          <TextField
            id="conversation-search"
            type="search"
            placeholder="Search conversations"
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
            Loading conversation history…
          </p>
        ) : visibleItems.length === 0 ? (
          <div className="table-state table-state--empty">
            <MessageSquareText size={22} aria-hidden="true" />
            <strong>{items.length ? "No conversations match" : "No saved research yet"}</strong>
            <span>
              {items.length
                ? "Try a different search term."
                : "Start a research conversation to have it appear here."}
            </span>
            {!items.length ? (
              <Link className="text-link" href="/research">
                Start research
              </Link>
            ) : null}
          </div>
        ) : (
          <ul className="conversation-list">
            {visibleItems.map((item) => (
              <li key={item.id}>
                <Link
                  href={`/chat/${encodeURIComponent(item.id)}`}
                  className="conversation-list__open"
                >
                  <MessageSquareText size={18} aria-hidden="true" />
                  <span>
                    <strong>{item.title}</strong>
                    <small>Updated {formatDate(item.updated_at)}</small>
                  </span>
                </Link>
                <Button
                  type="button"
                  variant="quiet"
                  className="icon-button icon-button--danger"
                  aria-label={`Delete conversation: ${item.title}`}
                  onClick={() => void removeConversation(item)}
                  busy={busyId === item.id}
                >
                  <Trash2 size={15} aria-hidden="true" />
                </Button>
              </li>
            ))}
          </ul>
        )}
      </section>
    </div>
  );
}
