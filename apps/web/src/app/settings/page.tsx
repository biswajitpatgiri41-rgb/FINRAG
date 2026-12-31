"use client";

import { useEffect, useState } from "react";

import { AppShell } from "@/components/app-shell";
import {
  AccountSettingsPanel,
  WorkspaceSettingsPanel,
} from "@/components/settings/settings-panels";
import { ModelSettingsPanel } from "@/components/settings/model-settings-panel";

type SettingsTab = "workspace" | "models" | "account";

const settingsTabs: { id: SettingsTab; label: string }[] = [
  { id: "workspace", label: "Workspace" },
  { id: "models", label: "Models" },
  { id: "account", label: "Account" },
];

export default function SettingsPage() {
  const [tab, setTab] = useState<SettingsTab>("workspace");

  useEffect(() => {
    const requested = new URLSearchParams(window.location.search).get("tab");
    if (requested === "models" || requested === "account" || requested === "workspace") {
      setTab(requested);
    }
  }, []);

  function selectTab(next: SettingsTab) {
    setTab(next);
    const url = new URL(window.location.href);
    url.searchParams.set("tab", next);
    window.history.replaceState(null, "", url);
  }

  return (
    <AppShell active="settings">
      <div className="page-stack">
        <div className="page-heading">
          <div>
            <p className="page-kicker">Access and preferences</p>
            <h1>Settings</h1>
            <p className="page-description">
              Manage the parts of your account and workspace exposed by the current API.
            </p>
          </div>
        </div>
        <div
          className="settings-tabs"
          role="tablist"
          aria-label="Settings sections"
          onKeyDown={(event) => {
            const currentIndex = settingsTabs.findIndex((item) => item.id === tab);
            const nextIndex =
              event.key === "ArrowRight"
                ? (currentIndex + 1) % settingsTabs.length
                : event.key === "ArrowLeft"
                  ? (currentIndex - 1 + settingsTabs.length) % settingsTabs.length
                  : event.key === "Home"
                    ? 0
                    : event.key === "End"
                      ? settingsTabs.length - 1
                      : -1;
            if (nextIndex < 0) return;
            event.preventDefault();
            const nextTab = settingsTabs[nextIndex];
            setTab(nextTab.id);
            document.getElementById(`settings-tab-${nextTab.id}`)?.focus();
          }}
        >
          {settingsTabs.map((item) => (
            <button
              key={item.id}
              type="button"
              role="tab"
              tabIndex={tab === item.id ? 0 : -1}
              aria-selected={tab === item.id}
              aria-controls={`settings-panel-${item.id}`}
              id={`settings-tab-${item.id}`}
              className={tab === item.id ? "settings-tab settings-tab--active" : "settings-tab"}
              onClick={() => selectTab(item.id)}
            >
              {item.label}
            </button>
          ))}
        </div>
        <div
          id={`settings-panel-${tab}`}
          role="tabpanel"
          aria-labelledby={`settings-tab-${tab}`}
          className="settings-panel"
        >
          {tab === "workspace" ? (
            <WorkspaceSettingsPanel />
          ) : tab === "models" ? (
            <ModelSettingsPanel />
          ) : (
            <AccountSettingsPanel />
          )}
        </div>
      </div>
    </AppShell>
  );
}
