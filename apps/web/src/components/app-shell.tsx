"use client";

import {
  Cable,
  Clock3,
  FileOutput,
  Files,
  LayoutDashboard,
  LogOut,
  Menu,
  PanelLeftClose,
  PanelLeftOpen,
  Search,
  Settings2,
  X,
} from "lucide-react";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
  type ReactNode,
} from "react";

import {
  APIError,
  api,
  getErrorMessage,
  type AuthenticatedUser,
  type ProviderHealth,
  type Workspace,
} from "@/lib/api";
import { Button } from "@/components/ui/button";

export type AppSection =
  "dashboard" | "research" | "documents" | "history" | "reports" | "integrations" | "settings";

interface WorkspaceContextValue {
  user: AuthenticatedUser | null;
  workspaces: Workspace[];
  activeWorkspace: Workspace | null;
  setActiveWorkspaceId: (id: string) => void;
  reloadWorkspaces: () => Promise<void>;
  providerHealth: ProviderHealth | null;
  providerLoading: boolean;
  providerError: string;
  loading: boolean;
}

const WorkspaceContext = createContext<WorkspaceContextValue | null>(null);
const ACTIVE_WORKSPACE_STORAGE_KEY = "finrag.activeWorkspaceId";

export function useWorkspace(): WorkspaceContextValue {
  const value = useContext(WorkspaceContext);
  if (!value) throw new Error("useWorkspace must be used inside AppShell.");
  return value;
}

const navigation: {
  section: AppSection;
  href: string;
  label: string;
  icon: typeof LayoutDashboard;
}[] = [
  { section: "dashboard", href: "/dashboard", label: "Dashboard", icon: LayoutDashboard },
  { section: "research", href: "/research", label: "Research", icon: Search },
  { section: "documents", href: "/documents", label: "Documents", icon: Files },
  { section: "history", href: "/research/history", label: "History", icon: Clock3 },
  { section: "reports", href: "/reports", label: "Reports", icon: FileOutput },
];

const secondaryNavigation: {
  section: AppSection;
  href: string;
  label: string;
  icon: typeof Cable;
}[] = [
  { section: "integrations", href: "/integrations/mcp", label: "MCP integrations", icon: Cable },
  { section: "settings", href: "/settings", label: "Settings", icon: Settings2 },
];

export function AppShell({ active, children }: { active: AppSection; children: ReactNode }) {
  const pathname = usePathname();
  const router = useRouter();
  const [user, setUser] = useState<AuthenticatedUser | null>(null);
  const [workspaces, setWorkspaces] = useState<Workspace[]>([]);
  const [activeWorkspaceId, setActiveWorkspaceId] = useState("");
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState("");
  const [actionError, setActionError] = useState("");
  const [sidebarCollapsed, setSidebarCollapsed] = useState(false);
  const [mobileNavigationOpen, setMobileNavigationOpen] = useState(false);
  const [providerHealth, setProviderHealth] = useState<ProviderHealth | null>(null);
  const [providerLoading, setProviderLoading] = useState(true);
  const [providerError, setProviderError] = useState("");

  const resolveWorkspaceSelection = useCallback((currentWorkspaces: Workspace[]): string => {
    let savedWorkspaceId: string | null = null;
    try {
      savedWorkspaceId = window.sessionStorage.getItem(ACTIVE_WORKSPACE_STORAGE_KEY);
    } catch {
      setActionError("Workspace selection could not be restored for this browser session.");
    }

    return (
      currentWorkspaces.find((workspace) => workspace.id === savedWorkspaceId)?.id ??
      currentWorkspaces[0]?.id ??
      ""
    );
  }, []);

  const persistWorkspaceSelection = useCallback((workspaceId: string) => {
    try {
      window.sessionStorage.setItem(ACTIVE_WORKSPACE_STORAGE_KEY, workspaceId);
    } catch {
      setActionError("Workspace selection could not be saved for this browser session.");
    }
  }, []);

  const selectWorkspace = useCallback(
    (workspaceId: string) => {
      setActiveWorkspaceId(workspaceId);
      persistWorkspaceSelection(workspaceId);
      setMobileNavigationOpen(false);
    },
    [persistWorkspaceSelection],
  );

  const reloadWorkspaces = useCallback(async () => {
    const currentWorkspaces = await api.auth.workspaces();
    const selectedWorkspaceId = resolveWorkspaceSelection(currentWorkspaces);
    setWorkspaces(currentWorkspaces);
    setActiveWorkspaceId(selectedWorkspaceId);
    persistWorkspaceSelection(selectedWorkspaceId);
  }, [persistWorkspaceSelection, resolveWorkspaceSelection]);

  const loadIdentity = useCallback(async () => {
    setLoadError("");
    setLoading(true);
    try {
      const currentUser = await api.auth.me();
      const currentWorkspaces = await api.auth.workspaces();
      const selectedWorkspaceId = resolveWorkspaceSelection(currentWorkspaces);
      setUser(currentUser);
      setWorkspaces(currentWorkspaces);
      setActiveWorkspaceId(selectedWorkspaceId);
      persistWorkspaceSelection(selectedWorkspaceId);
    } catch (error) {
      if (error instanceof APIError && error.status === 401) {
        const next = encodeURIComponent(pathname || "/dashboard");
        router.replace(`/login?next=${next}`);
        return;
      }
      setLoadError(getErrorMessage(error));
    } finally {
      setLoading(false);
    }
  }, [pathname, persistWorkspaceSelection, resolveWorkspaceSelection, router]);

  useEffect(() => {
    void loadIdentity();
  }, [loadIdentity]);

  useEffect(() => {
    let active = true;
    void api.providers
      .nvidiaHealth()
      .then((health) => {
        if (active) setProviderHealth(health);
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
  }, []);

  useEffect(() => {
    if (!mobileNavigationOpen) return;

    function handleEscape(event: KeyboardEvent) {
      if (event.key !== "Escape") return;
      setMobileNavigationOpen(false);
      document.getElementById("mobile-navigation-toggle")?.focus();
    }

    window.addEventListener("keydown", handleEscape);
    return () => window.removeEventListener("keydown", handleEscape);
  }, [mobileNavigationOpen]);

  useEffect(() => {
    setMobileNavigationOpen(false);
  }, [pathname]);

  const activeWorkspace =
    workspaces.find((workspace) => workspace.id === activeWorkspaceId) ?? null;
  const contextValue = useMemo(
    () => ({
      user,
      workspaces,
      activeWorkspace,
      setActiveWorkspaceId,
      reloadWorkspaces,
      providerHealth,
      providerLoading,
      providerError,
      loading,
    }),
    [
      user,
      workspaces,
      activeWorkspace,
      reloadWorkspaces,
      providerHealth,
      providerLoading,
      providerError,
      loading,
    ],
  );
  const providerStatus = providerLoading
    ? "checking"
    : providerError
      ? "error"
      : providerHealth?.healthy
        ? "available"
        : "unavailable";
  const providerStatusLabel =
    providerStatus === "checking"
      ? "Checking"
      : providerStatus === "available"
        ? "Available"
        : providerStatus === "error"
          ? "Status error"
          : "Unavailable";

  async function signOut() {
    setActionError("");
    try {
      await api.auth.logout();
      router.replace("/login");
    } catch (error) {
      if (error instanceof APIError && error.status === 401) {
        router.replace("/login");
        return;
      }
      setActionError(getErrorMessage(error));
    }
  }

  return (
    <WorkspaceContext.Provider value={contextValue}>
      <a className="skip-link visually-hidden" href="#main-content">
        Skip to main content
      </a>
      <div className={`app-frame${sidebarCollapsed ? " app-frame--collapsed" : ""}`}>
        <aside
          className={`sidebar${mobileNavigationOpen ? " sidebar--mobile-open" : ""}`}
          aria-label="Main navigation"
        >
          <div className="sidebar__header">
            <Link className="brand" href="/dashboard" aria-label="FINRAG dashboard">
              <span className="brand__mark" aria-hidden="true">
                F
              </span>
              <span className="brand__word">FINRAG</span>
            </Link>
            <Button
              type="button"
              variant="quiet"
              className="sidebar-collapse-toggle"
              aria-label={sidebarCollapsed ? "Expand sidebar" : "Collapse sidebar"}
              aria-pressed={sidebarCollapsed}
              onClick={() => setSidebarCollapsed((current) => !current)}
            >
              {sidebarCollapsed ? (
                <PanelLeftOpen size={17} aria-hidden="true" />
              ) : (
                <PanelLeftClose size={17} aria-hidden="true" />
              )}
            </Button>
            <Button
              id="mobile-navigation-toggle"
              type="button"
              variant="quiet"
              className="sidebar-mobile-toggle"
              aria-label={mobileNavigationOpen ? "Close navigation" : "Open navigation"}
              aria-expanded={mobileNavigationOpen}
              aria-controls="primary-navigation"
              onClick={() => setMobileNavigationOpen((current) => !current)}
            >
              {mobileNavigationOpen ? (
                <X size={18} aria-hidden="true" />
              ) : (
                <Menu size={18} aria-hidden="true" />
              )}
            </Button>
          </div>

          <div className="sidebar__content" id="primary-navigation">
            <div className="workspace-switcher">
              <label htmlFor="active-workspace">Workspace</label>
              <select
                id="active-workspace"
                value={activeWorkspaceId}
                onChange={(event) => selectWorkspace(event.target.value)}
                disabled={loading || workspaces.length === 0}
                aria-label="Select workspace"
              >
                {workspaces.length === 0 ? <option value="">No workspace yet</option> : null}
                {workspaces.map((workspace) => (
                  <option key={workspace.id} value={workspace.id}>
                    {workspace.name}
                  </option>
                ))}
              </select>
            </div>

            <nav className="nav-list" aria-label="Workspace">
              <p className="nav-caption">Workspace</p>
              {navigation.map((item) => {
                const Icon = item.icon;
                return (
                  <Link
                    key={item.section}
                    href={item.href}
                    className={`nav-link ${active === item.section ? "nav-link--active" : ""}`}
                    aria-label={sidebarCollapsed ? item.label : undefined}
                    aria-current={active === item.section ? "page" : undefined}
                    onClick={() => setMobileNavigationOpen(false)}
                  >
                    <Icon size={17} strokeWidth={1.8} aria-hidden="true" />
                    <span>{item.label}</span>
                  </Link>
                );
              })}
            </nav>

            <nav className="nav-list nav-list--bottom" aria-label="Configuration">
              <p className="nav-caption">Configuration</p>
              {secondaryNavigation.map((item) => {
                const Icon = item.icon;
                return (
                  <Link
                    key={item.section}
                    href={item.href}
                    className={`nav-link ${active === item.section ? "nav-link--active" : ""}`}
                    aria-label={sidebarCollapsed ? item.label : undefined}
                    aria-current={active === item.section ? "page" : undefined}
                    onClick={() => setMobileNavigationOpen(false)}
                  >
                    <Icon size={17} strokeWidth={1.8} aria-hidden="true" />
                    <span>{item.label}</span>
                  </Link>
                );
              })}
            </nav>

            <div className="sidebar__footer">
              <span className="connection-dot" aria-hidden="true" />
              <span>Private workspace</span>
            </div>
          </div>
        </aside>

        <div className="app-main">
          <header className="topbar">
            <div className="topbar__context">
              <span className="topbar__workspace">{activeWorkspace?.name ?? "FINRAG"}</span>
              <span className="topbar__divider" aria-hidden="true">
                /
              </span>
              <span className="topbar__section">
                {navigation.find((item) => item.section === active)?.label ??
                  secondaryNavigation.find((item) => item.section === active)?.label}
              </span>
            </div>
            <div
              className={`model-status model-status--${providerStatus}`}
              role="status"
              aria-label={`NVIDIA model status: ${providerStatusLabel}`}
            >
              <span className="model-status__dot" aria-hidden="true" />
              <span className="model-status__label">{providerStatusLabel}</span>
              {providerHealth?.model ? (
                <span className="model-status__model">{providerHealth.model}</span>
              ) : null}
            </div>
            <div className="topbar__user">
              {user ? (
                <>
                  <span className="topbar__identity">
                    <span className="avatar" aria-hidden="true">
                      {user.display_name.trim().charAt(0).toUpperCase()}
                    </span>
                    <span className="topbar__name">{user.display_name}</span>
                  </span>
                  <Button variant="quiet" className="signout-button" onClick={signOut}>
                    <LogOut size={15} aria-hidden="true" />
                    Sign out
                  </Button>
                </>
              ) : null}
            </div>
          </header>

          <main className="page-content" id="main-content" tabIndex={-1}>
            {actionError ? (
              <div className="inline-alert inline-alert--error" role="alert">
                {actionError}
              </div>
            ) : null}
            {loading ? (
              <div className="page-loading" role="status">
                <span className="spinner" aria-hidden="true" />
                Loading your workspace
              </div>
            ) : loadError ? (
              <section className="state-panel state-panel--error">
                <h1>Workspace unavailable</h1>
                <p>{loadError}</p>
                <Button variant="secondary" onClick={() => void loadIdentity()}>
                  Try again
                </Button>
              </section>
            ) : (
              children
            )}
          </main>
        </div>
      </div>
    </WorkspaceContext.Provider>
  );
}
