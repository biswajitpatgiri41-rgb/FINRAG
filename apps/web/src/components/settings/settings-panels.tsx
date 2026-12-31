"use client";

import { useCallback, useEffect, useState, type FormEvent } from "react";

import { useWorkspace } from "@/components/app-shell";
import { Button } from "@/components/ui/button";
import { FieldFrame, SelectField, TextField } from "@/components/ui/field";
import { StatusBadge } from "@/components/ui/status-badge";
import {
  api,
  getErrorMessage,
  type AuthSession,
  type WorkspaceMember,
  type WorkspaceRole,
} from "@/lib/api";
import { formatDate, workspaceSlug } from "@/lib/format";

const memberRoles: WorkspaceRole[] = ["ADMIN", "RESEARCHER", "VIEWER"];

export function WorkspaceSettingsPanel() {
  const { activeWorkspace, workspaces, reloadWorkspaces } = useWorkspace();
  const [members, setMembers] = useState<WorkspaceMember[]>([]);
  const [loadingMembers, setLoadingMembers] = useState(false);
  const [memberError, setMemberError] = useState("");
  const [message, setMessage] = useState("");
  const [name, setName] = useState("");
  const [inviteEmail, setInviteEmail] = useState("");
  const [inviteRole, setInviteRole] = useState<WorkspaceRole>("RESEARCHER");
  const [busy, setBusy] = useState(false);
  const canManage = activeWorkspace?.role === "OWNER" || activeWorkspace?.role === "ADMIN";

  const loadMembers = useCallback(async () => {
    if (!activeWorkspace) {
      setMembers([]);
      return;
    }
    setLoadingMembers(true);
    setMemberError("");
    try {
      const result = await api.auth.members(activeWorkspace.id);
      setMembers(result.members);
    } catch (error) {
      setMemberError(getErrorMessage(error));
    } finally {
      setLoadingMembers(false);
    }
  }, [activeWorkspace]);

  useEffect(() => {
    void loadMembers();
  }, [loadMembers]);

  async function createWorkspace(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const slug = workspaceSlug(name);
    if (!slug) {
      setMessage("Enter a workspace name containing letters or numbers.");
      return;
    }
    setBusy(true);
    setMessage("");
    try {
      const created = await api.auth.createWorkspace(name, slug);
      await reloadWorkspaces();
      setName("");
      setMessage(`${created.name} is ready.`);
    } catch (error) {
      setMessage(getErrorMessage(error));
    } finally {
      setBusy(false);
    }
  }

  async function inviteMember(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!activeWorkspace) return;
    setBusy(true);
    setMessage("");
    try {
      const invitation = await api.auth.inviteMember(activeWorkspace.id, inviteEmail, inviteRole);
      setInviteEmail("");
      setMessage(
        `Invitation sent to ${invitation.email}. It expires ${formatDate(invitation.expires_at)}.`,
      );
    } catch (error) {
      setMessage(getErrorMessage(error));
    } finally {
      setBusy(false);
    }
  }

  async function changeRole(member: WorkspaceMember, role: WorkspaceRole) {
    if (!activeWorkspace) return;
    setBusy(true);
    setMessage("");
    try {
      await api.auth.changeMemberRole(activeWorkspace.id, member.user_id, role);
      await loadMembers();
      setMessage(`Updated ${member.display_name}'s role.`);
    } catch (error) {
      setMessage(getErrorMessage(error));
    } finally {
      setBusy(false);
    }
  }

  async function removeMember(member: WorkspaceMember) {
    if (!activeWorkspace || !window.confirm(`Remove ${member.display_name} from this workspace?`)) {
      return;
    }
    setBusy(true);
    setMessage("");
    try {
      await api.auth.removeMember(activeWorkspace.id, member.user_id);
      await loadMembers();
      setMessage(`${member.display_name} no longer has workspace access.`);
    } catch (error) {
      setMessage(getErrorMessage(error));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="settings-stack">
      <section className="settings-section">
        <div className="section-heading">
          <div>
            <h2>Workspaces</h2>
            <p>Each workspace has separate documents and membership.</p>
          </div>
        </div>
        {workspaces.length > 0 ? (
          <ul className="workspace-list">
            {workspaces.map((workspace) => (
              <li key={workspace.id}>
                <span className="workspace-list__name">{workspace.name}</span>
                <span className="workspace-list__slug">{workspace.slug}</span>
                <StatusBadge value={workspace.role} />
              </li>
            ))}
          </ul>
        ) : (
          <p className="muted-row">No workspaces are connected to your account.</p>
        )}
        <form
          className="inline-form workspace-create-form"
          onSubmit={(event) => void createWorkspace(event)}
        >
          <FieldFrame
            id="new-workspace-name"
            label="Create a workspace"
            hint="A unique URL-safe slug is generated from the name."
          >
            <TextField
              id="new-workspace-name"
              value={name}
              onChange={(event) => setName(event.target.value)}
              placeholder="e.g. Northstar Research"
              maxLength={200}
              required
            />
          </FieldFrame>
          <Button type="submit" busy={busy}>
            Create workspace
          </Button>
        </form>
      </section>

      <section className="settings-section">
        <div className="section-heading">
          <div>
            <h2>Members</h2>
            <p>
              {activeWorkspace
                ? `People with access to ${activeWorkspace.name}.`
                : "Select or create a workspace to manage its members."}
            </p>
          </div>
        </div>
        {memberError ? (
          <p className="inline-alert inline-alert--error" role="alert">
            {memberError}
          </p>
        ) : loadingMembers ? (
          <p className="muted-row" role="status">
            Loading members…
          </p>
        ) : members.length === 0 ? (
          <p className="muted-row">No member records are available.</p>
        ) : (
          <div className="settings-table-wrap">
            <table className="settings-table">
              <thead>
                <tr>
                  <th scope="col">Member</th>
                  <th scope="col">Role</th>
                  {canManage ? <th scope="col">Access</th> : null}
                </tr>
              </thead>
              <tbody>
                {members.map((member) => (
                  <tr key={member.user_id}>
                    <td>
                      <strong>{member.display_name}</strong>
                      <span className="member-email">{member.email}</span>
                    </td>
                    <td>{member.role}</td>
                    {canManage ? (
                      <td>
                        <div className="row-actions">
                          <label className="visually-hidden" htmlFor={`role-${member.user_id}`}>
                            Change {member.display_name}&apos;s role
                          </label>
                          <SelectField
                            id={`role-${member.user_id}`}
                            value={member.role}
                            disabled={busy || member.role === "OWNER"}
                            onChange={(event) =>
                              void changeRole(member, event.target.value as WorkspaceRole)
                            }
                          >
                            {[
                              ...memberRoles,
                              ...(member.role === "OWNER" ? ["OWNER" as const] : []),
                            ].map((role) => (
                              <option key={role} value={role}>
                                {role}
                              </option>
                            ))}
                          </SelectField>
                          {member.role !== "OWNER" ? (
                            <Button
                              variant="quiet"
                              className="icon-button icon-button--danger"
                              aria-label={`Remove ${member.display_name}`}
                              disabled={busy}
                              onClick={() => void removeMember(member)}
                            >
                              Remove
                            </Button>
                          ) : null}
                        </div>
                      </td>
                    ) : null}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        {canManage && activeWorkspace ? (
          <form className="inline-form invite-form" onSubmit={(event) => void inviteMember(event)}>
            <FieldFrame id="invite-email" label="Invite by email">
              <TextField
                id="invite-email"
                type="email"
                value={inviteEmail}
                onChange={(event) => setInviteEmail(event.target.value)}
                autoComplete="email"
                required
              />
            </FieldFrame>
            <FieldFrame id="invite-role" label="Role">
              <SelectField
                id="invite-role"
                value={inviteRole}
                onChange={(event) => setInviteRole(event.target.value as WorkspaceRole)}
              >
                {memberRoles.map((role) => (
                  <option key={role} value={role}>
                    {role}
                  </option>
                ))}
              </SelectField>
            </FieldFrame>
            <Button type="submit" busy={busy}>
              Send invitation
            </Button>
          </form>
        ) : null}
        {message ? (
          <p className="form-message" role="status">
            {message}
          </p>
        ) : null}
      </section>
    </div>
  );
}

export function AccountSettingsPanel() {
  const { user } = useWorkspace();
  const [sessions, setSessions] = useState<AuthSession[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [busySession, setBusySession] = useState("");
  const [message, setMessage] = useState("");

  const reload = useCallback(async () => {
    setLoading(true);
    setError("");
    try {
      const response = await api.auth.sessions();
      setSessions(response.sessions);
    } catch (requestError) {
      setError(getErrorMessage(requestError));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void reload();
  }, [reload]);

  async function revoke(session: AuthSession) {
    setBusySession(session.id);
    setError("");
    setMessage("");
    try {
      await api.auth.revokeSession(session.id);
      await reload();
      setMessage("Session revoked.");
    } catch (requestError) {
      setError(getErrorMessage(requestError));
    } finally {
      setBusySession("");
    }
  }

  return (
    <div className="settings-stack">
      <section className="settings-section">
        <div className="section-heading">
          <div>
            <h2>Profile</h2>
            <p>Identity information from your authenticated FINRAG account.</p>
          </div>
        </div>
        <dl className="details-grid">
          <div>
            <dt>Name</dt>
            <dd>{user?.display_name ?? "Unavailable"}</dd>
          </div>
          <div>
            <dt>Email</dt>
            <dd>{user?.email ?? "Unavailable"}</dd>
          </div>
        </dl>
        <p className="settings-callout">
          Profile editing is not exposed by the current account API.
        </p>
      </section>
      <section className="settings-section">
        <div className="section-heading">
          <div>
            <h2>Signed-in sessions</h2>
            <p>Review and revoke sessions using the account API.</p>
          </div>
          <Button variant="quiet" onClick={() => void reload()} disabled={loading}>
            Refresh
          </Button>
        </div>
        {error ? (
          <p className="inline-alert inline-alert--error" role="alert">
            {error}
          </p>
        ) : loading ? (
          <p className="muted-row" role="status">
            Loading sessions…
          </p>
        ) : sessions.length === 0 ? (
          <p className="muted-row">No session records were returned.</p>
        ) : (
          <ul className="session-list">
            {sessions.map((session) => (
              <li key={session.id}>
                <div>
                  <strong>{session.current ? "This session" : "Other session"}</strong>
                  <span>Created {formatDate(session.created_at)}</span>
                  <span>Access expires {formatDate(session.access_expires_at)}</span>
                </div>
                {session.current ? (
                  <StatusBadge value="current" />
                ) : (
                  <Button
                    variant="quiet"
                    className="icon-button icon-button--danger"
                    onClick={() => void revoke(session)}
                    busy={busySession === session.id}
                  >
                    Revoke
                  </Button>
                )}
              </li>
            ))}
          </ul>
        )}
        {message ? (
          <p className="form-message" role="status">
            {message}
          </p>
        ) : null}
        <div className="settings-callout">
          <h3>Password reset</h3>
          <p>Use the account recovery flow to request a reset email.</p>
          <a className="text-link" href="/reset-password">
            Open password reset
          </a>
        </div>
      </section>
    </div>
  );
}
