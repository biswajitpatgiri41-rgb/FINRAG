"use client";

import { useEffect, useState } from "react";

import { Button } from "@/components/ui/button";
import { StatusBadge } from "@/components/ui/status-badge";
import { api, getErrorMessage, type ProviderHealth } from "@/lib/api";
import { formatDate } from "@/lib/format";

export function ModelSettingsPanel() {
  const [health, setHealth] = useState<ProviderHealth | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  async function refresh() {
    setLoading(true);
    setError("");
    try {
      setHealth(await api.providers.nvidiaHealth());
    } catch (requestError) {
      setError(getErrorMessage(requestError));
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    void refresh();
  }, []);

  return (
    <section className="settings-section">
      <div className="section-heading">
        <div>
          <h2>Model provider</h2>
          <p>Provider health is live. Model configuration is server-managed in this API version.</p>
        </div>
        <Button variant="quiet" onClick={() => void refresh()} disabled={loading}>
          Check again
        </Button>
      </div>
      {error ? (
        <p className="inline-alert inline-alert--error" role="alert">
          {error}
        </p>
      ) : loading ? (
        <p className="muted-row" role="status">
          Checking provider status…
        </p>
      ) : health ? (
        <div className="provider-settings">
          <div className="provider-settings__header">
            <div>
              <span className="provider-settings__name">{health.provider}</span>
              <p>{health.model ?? "No model identifier returned"}</p>
            </div>
            <StatusBadge
              value={health.healthy ? "healthy" : health.configured ? "unhealthy" : "unavailable"}
            />
          </div>
          <dl className="details-grid">
            <div>
              <dt>Configured</dt>
              <dd>{health.configured ? "Yes" : "No"}</dd>
            </div>
            <div>
              <dt>Response latency</dt>
              <dd>
                {health.latency_ms === null
                  ? "Not reported"
                  : `${Math.round(health.latency_ms)} ms`}
              </dd>
            </div>
            <div>
              <dt>Last check</dt>
              <dd>{formatDate(health.checked_at)}</dd>
            </div>
            <div>
              <dt>Provider error code</dt>
              <dd>{health.error_code ?? "None"}</dd>
            </div>
          </dl>
        </div>
      ) : null}
      <div className="settings-callout">
        <h3>Credentials stay on the server</h3>
        <p>
          This interface does not accept or return provider API keys. The current backend exposes
          health checks only; administrator model configuration is not available yet.
        </p>
      </div>
    </section>
  );
}
