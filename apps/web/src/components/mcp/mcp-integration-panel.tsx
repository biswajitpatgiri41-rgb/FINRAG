"use client";

import { useEffect, useState } from "react";
import { Check, Copy, Server } from "lucide-react";

import { Button } from "@/components/ui/button";
import { StatusBadge } from "@/components/ui/status-badge";
import { UnavailablePanel } from "@/components/unavailable-panel";
import { api, apiBaseUrl, getErrorMessage, type MCPHealth } from "@/lib/api";
import { formatDate } from "@/lib/format";

const declaredTools = [
  "search_financial_documents",
  "retrieve_evidence",
  "calculate_financial_metrics",
  "compare_companies",
  "generate_research_report",
  "verify_citations",
  "get_document_metadata",
];

export function MCPIntegrationPanel() {
  const [health, setHealth] = useState<MCPHealth | null>(null);
  const [checkedAt, setCheckedAt] = useState("");
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);
  const [copied, setCopied] = useState(false);
  const endpoint = `${apiBaseUrl()}/mcp`;

  async function refresh() {
    setLoading(true);
    setError("");
    try {
      setHealth(await api.mcp.health());
      setCheckedAt(new Date().toISOString());
    } catch (requestError) {
      setHealth(null);
      setError(getErrorMessage(requestError));
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    void refresh();
  }, []);

  async function copyEndpoint() {
    try {
      await navigator.clipboard.writeText(endpoint);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1800);
    } catch {
      setError("Clipboard access was denied. Select and copy the endpoint manually.");
    }
  }

  return (
    <div className="page-stack">
      <section className="settings-section">
        <div className="section-heading">
          <div>
            <p className="page-kicker">External tools</p>
            <h1>MCP integrations</h1>
            <p className="page-description">
              FINRAG exposes an authenticated Streamable HTTP endpoint for supported MCP clients.
            </p>
          </div>
          <Button variant="secondary" onClick={() => void refresh()} disabled={loading}>
            Check connection
          </Button>
        </div>
        <div className="mcp-endpoint">
          <span className="mcp-endpoint__icon" aria-hidden="true">
            <Server size={18} />
          </span>
          <div className="mcp-endpoint__value">
            <span>Server endpoint</span>
            <code>{endpoint}</code>
          </div>
          <Button
            variant="quiet"
            className="icon-button"
            onClick={() => void copyEndpoint()}
            aria-label="Copy MCP endpoint"
          >
            {copied ? (
              <Check size={16} aria-hidden="true" />
            ) : (
              <Copy size={16} aria-hidden="true" />
            )}
          </Button>
        </div>
        <dl className="details-grid mcp-status">
          <div>
            <dt>Last check</dt>
            <dd>{checkedAt ? formatDate(checkedAt) : "Not checked"}</dd>
          </div>
          <div>
            <dt>Connection</dt>
            <dd>
              {loading ? (
                "Checking"
              ) : error ? (
                <StatusBadge value="unhealthy" />
              ) : (
                <StatusBadge value={health?.status ?? "unavailable"} />
              )}
            </dd>
          </div>
        </dl>
        {error ? (
          <p className="inline-alert inline-alert--error" role="alert">
            {error}
          </p>
        ) : null}
      </section>

      <section className="settings-section">
        <div className="section-heading">
          <div>
            <h2>Declared tools</h2>
            <p>
              These names are part of the current server contract; access still requires
              authorization.
            </p>
          </div>
        </div>
        <ul className="tool-list">
          {declaredTools.map((tool) => (
            <li key={tool}>
              <span className="tool-list__marker" aria-hidden="true" />
              <code>{tool}</code>
            </li>
          ))}
        </ul>
      </section>

      <UnavailablePanel
        title="Client credentials are not managed here yet"
        description="The current server accepts FINRAG user-session bearer tokens. OAuth client onboarding, scoped credentials, credential revocation, and client-specific connection history are not available in the backend yet. Do not paste a provider key or session token into this page."
      />
    </div>
  );
}
