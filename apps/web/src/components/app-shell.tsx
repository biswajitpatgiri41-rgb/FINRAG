"use client";

import {
  Cable,
  Clock3,
  FileOutput,
  Files,
  LayoutDashboard,
  LogOut,
  Search,
  Settings2,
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

import { APIError, api, getErrorMessage, type AuthenticatedUser, type Workspace } from "@/lib/api";
import { Button } from "@/components/ui/button";

export type AppSection =
  "dashboard" | "research" | "documents" | "history" | "reports" | "integrations" | "settings";

interface WorkspaceContextValue {
  user: AuthenticatedUser | null;
  workspaces: Workspace[];
  activeWorkspace: Workspace | null;
  setActiveWorkspaceId: (id: string) => void;
  reloadWorkspaces: () => Promise<void>;
  loading: boolean;
}

const WorkspaceContext = createContext<WorkspaceContextValue | null>(null);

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

  const reloadWorkspaces = useCallback(async () => {
    const currentWorkspaces = await api.auth.workspaces();
    setWorkspaces(currentWorkspaces);
    setActiveWorkspaceId((current) =>
      currentWorkspaces.some((workspace) => workspace.id === current)
        ? current
        : (currentWorkspaces[0]?.id ?? ""),
    );
  }, []);

  const loadIdentity = useCallback(async () => {
    setLoadError("");
    setLoading(true);
    try {
      const currentUser = await api.auth.me();
      const currentWorkspaces = await api.auth.workspaces();
      setUser(currentUser);
      setWorkspaces(currentWorkspaces);
      setActiveWorkspaceId((current) =>
        currentWorkspaces.some((workspace) => workspace.id === current)
          ? current
          : (currentWorkspaces[0]?.id ?? ""),
      );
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
  }, [pathname, router]);

  useEffect(() => {
    void loadIdentity();
  }, [loadIdentity]);

  const activeWorkspace =
    workspaces.find((workspace) => workspace.id === activeWorkspaceId) ?? null;
  const contextValue = useMemo(
    () => ({
      user,
      workspaces,
      activeWorkspace,
      setActiveWorkspaceId,
      reloadWorkspaces,
      loading,
    }),
    [user, workspaces, activeWorkspace, reloadWorkspaces, loading],
  );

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
      <div className="app-frame">
        <aside className="sidebar" aria-label="Main navigation">
          <Link className="brand" href="/dashboard" aria-label="FINRAG dashboard">
            <span className="brand__mark" aria-hidden="true">
              F
            </span>
            <span className="brand__word">FINRAG</span>
          </Link>

          <div className="workspace-switcher">
            <label htmlFor="active-workspace">Workspace</label>
            <select
              id="active-workspace"
              value={activeWorkspaceId}
              onChange={(event) => setActiveWorkspaceId(event.target.value)}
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
                  aria-current={active === item.section ? "page" : undefined}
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
                  aria-current={active === item.section ? "page" : undefined}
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

          <main className="page-content">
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
