"use client";

import { ArrowRight, FileText } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useRef, useState, type FormEvent } from "react";

import { api, getErrorMessage } from "@/lib/api";
import { Button } from "@/components/ui/button";
import { FieldFrame, TextField } from "@/components/ui/field";

function safeReturnPath(value: string | null): string {
  if (!value) return "/dashboard";
  try {
    const destination = new URL(value, window.location.origin);
    if (destination.origin !== window.location.origin) return "/dashboard";
    return `${destination.pathname}${destination.search}${destination.hash}`;
  } catch {
    return "/dashboard";
  }
}

export function AuthForm({ mode }: { mode: "login" | "register" }) {
  const router = useRouter();
  const [email, setEmail] = useState("");
  const [displayName, setDisplayName] = useState("");
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const submitting = useRef(false);
  const isRegister = mode === "register";

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (submitting.current) return;
    submitting.current = true;
    setError("");
    setNotice("");
    setBusy(true);
    try {
      if (isRegister) {
        await api.auth.register(email, displayName, password);
        setNotice("Registration request received. You can try signing in now.");
        return;
      }
      await api.auth.login(email, password);
      const next = new URLSearchParams(window.location.search).get("next");
      router.replace(safeReturnPath(next));
    } catch (requestError) {
      setError(getErrorMessage(requestError));
    } finally {
      submitting.current = false;
      setBusy(false);
    }
  }

  return (
    <main className="auth-page">
      <section className="auth-story" aria-label="FINRAG purpose">
        <Link className="brand brand--auth" href="/" aria-label="FINRAG home">
          <span className="brand__mark" aria-hidden="true">
            F
          </span>
          <span className="brand__word">FINRAG</span>
        </Link>
        <div className="auth-story__body">
          <div className="auth-trace" aria-hidden="true">
            <span />
            <span />
            <span />
          </div>
          <h1>Every finding, tied to its source.</h1>
          <p>Bring filings, financial analysis and evidence into one careful research workspace.</p>
        </div>
        <p className="auth-story__foot">Financial research with provenance built in.</p>
      </section>

      <section className="auth-form-side">
        <div className="auth-form-wrap">
          <span className="auth-form__icon" aria-hidden="true">
            <FileText size={19} />
          </span>
          <p className="auth-kicker">
            {isRegister ? "Create your workspace access" : "Welcome back"}
          </p>
          <h2>{isRegister ? "Create an account" : "Sign in"}</h2>
          <p className="auth-form__sub">
            {isRegister
              ? "Use a work email and a password of at least 12 characters."
              : "Sign in to continue to your financial research."}
          </p>

          <form className="form-stack" onSubmit={(event) => void submit(event)}>
            {isRegister ? (
              <FieldFrame id="display-name" label="Full name">
                <TextField
                  id="display-name"
                  name="name"
                  autoComplete="name"
                  value={displayName}
                  onChange={(event) => setDisplayName(event.target.value)}
                  minLength={1}
                  maxLength={200}
                  required
                />
              </FieldFrame>
            ) : null}
            <FieldFrame id="email" label="Email">
              <TextField
                id="email"
                name="email"
                type="email"
                autoComplete="email"
                value={email}
                onChange={(event) => setEmail(event.target.value)}
                required
              />
            </FieldFrame>
            <FieldFrame
              id="password"
              label="Password"
              hint={isRegister ? "At least 12 characters." : undefined}
            >
              <TextField
                id="password"
                name="password"
                type="password"
                autoComplete={isRegister ? "new-password" : "current-password"}
                value={password}
                onChange={(event) => setPassword(event.target.value)}
                minLength={isRegister ? 12 : undefined}
                required
              />
            </FieldFrame>
            {error ? (
              <div className="inline-alert inline-alert--error" role="alert">
                {error}
              </div>
            ) : null}
            {notice ? (
              <div className="inline-alert inline-alert--success" role="status">
                {notice}
              </div>
            ) : null}
            <Button type="submit" busy={busy} className="auth-submit">
              {isRegister ? "Create account" : "Sign in"}
              {!busy ? <ArrowRight size={16} aria-hidden="true" /> : null}
            </Button>
          </form>

          <p className="auth-switch">
            {isRegister ? "Already have an account?" : "New to FINRAG?"}{" "}
            <Link href={isRegister ? "/login" : "/register"}>
              {isRegister ? "Sign in" : "Create an account"}
            </Link>
          </p>
          {!isRegister ? (
            <p className="auth-switch auth-switch--secondary">
              <Link href="/reset-password">Reset your password</Link>
            </p>
          ) : null}
        </div>
      </section>
    </main>
  );
}

export function ResetPasswordForm() {
  const router = useRouter();
  const [token, setToken] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const submitting = useRef(false);

  useEffect(() => {
    const resetToken = new URLSearchParams(window.location.hash.slice(1)).get("token");
    if (resetToken) setToken(resetToken);
  }, []);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (submitting.current) return;
    submitting.current = true;
    setBusy(true);
    setError("");
    setNotice("");
    try {
      if (token) {
        await api.auth.applyPasswordReset(token, password);
        setNotice("Password updated. Sign in with your new password.");
        window.setTimeout(() => router.replace("/login"), 900);
      } else {
        await api.auth.requestPasswordReset(email);
        setNotice("If the account exists, password reset instructions have been sent.");
      }
    } catch (requestError) {
      setError(getErrorMessage(requestError));
    } finally {
      submitting.current = false;
      setBusy(false);
    }
  }

  return (
    <main className="auth-page">
      <section className="auth-story" aria-label="FINRAG purpose">
        <Link className="brand brand--auth" href="/login">
          <span className="brand__mark" aria-hidden="true">
            F
          </span>
          <span className="brand__word">FINRAG</span>
        </Link>
        <div className="auth-story__body">
          <div className="auth-trace" aria-hidden="true">
            <span />
            <span />
            <span />
          </div>
          <h1>Protect your research access.</h1>
          <p>Reset links expire. Your existing sessions are revoked when your password changes.</p>
        </div>
        <p className="auth-story__foot">Financial research with provenance built in.</p>
      </section>
      <section className="auth-form-side">
        <div className="auth-form-wrap">
          <p className="auth-kicker">Account recovery</p>
          <h2>{token ? "Choose a new password" : "Reset your password"}</h2>
          <p className="auth-form__sub">
            {token
              ? "Set a new password for your FINRAG account."
              : "We’ll send a reset link if this email belongs to an account."}
          </p>
          <form className="form-stack" onSubmit={(event) => void submit(event)}>
            {token ? (
              <>
                <FieldFrame id="reset-token" label="Reset token">
                  <TextField
                    id="reset-token"
                    value={token}
                    onChange={(event) => setToken(event.target.value)}
                    maxLength={128}
                    required
                  />
                </FieldFrame>
                <FieldFrame id="new-password" label="New password" hint="At least 12 characters.">
                  <TextField
                    id="new-password"
                    type="password"
                    autoComplete="new-password"
                    value={password}
                    onChange={(event) => setPassword(event.target.value)}
                    minLength={12}
                    required
                  />
                </FieldFrame>
              </>
            ) : (
              <FieldFrame id="reset-email" label="Email">
                <TextField
                  id="reset-email"
                  type="email"
                  autoComplete="email"
                  value={email}
                  onChange={(event) => setEmail(event.target.value)}
                  required
                />
              </FieldFrame>
            )}
            {error ? (
              <div className="inline-alert inline-alert--error" role="alert">
                {error}
              </div>
            ) : null}
            {notice ? (
              <div className="inline-alert inline-alert--success" role="status">
                {notice}
              </div>
            ) : null}
            <Button type="submit" busy={busy} className="auth-submit">
              {token ? "Update password" : "Send reset link"}
            </Button>
          </form>
          <p className="auth-switch">
            <Link href="/login">Back to sign in</Link>
          </p>
        </div>
      </section>
    </main>
  );
}
