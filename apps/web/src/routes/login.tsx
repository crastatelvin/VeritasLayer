import { useQueryClient } from "@tanstack/react-query";
import { Link, useSearch } from "@tanstack/react-router";
import { AlertTriangle } from "lucide-react";
import { useState, type FormEvent } from "react";

import { BrandMark } from "../components/BrandMark";
import { ThemeToggle } from "../components/ThemeToggle";
import { Button } from "../components/ui/Button";
import { Input } from "../components/ui/Input";
import { ProvenanceChip } from "../components/ui/ProvenanceChip";
import { ApiError } from "../lib/api";
import { login, sessionQueryOptions } from "../lib/session";
import { startSso } from "../lib/sso";

export function LoginPage() {
  const search = useSearch({ from: "/login" });
  const queryClient = useQueryClient();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [requestId, setRequestId] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [orgSlug, setOrgSlug] = useState("");
  const [ssoError, setSsoError] = useState<string | null>(null);
  const [ssoSubmitting, setSsoSubmitting] = useState(false);

  async function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setSubmitting(true);
    setError(null);
    setRequestId(null);
    try {
      const session = await login(email, password);
      queryClient.setQueryData(sessionQueryOptions().queryKey, session);
      // Full navigation keeps the redirect target (which may be any route) trusted.
      window.location.assign(search.redirect ?? "/");
    } catch (caught) {
      if (caught instanceof ApiError) {
        setError(caught.message);
        setRequestId(caught.requestId ?? null);
      } else {
        setError("Unexpected error while signing in.");
      }
      setSubmitting(false);
    }
  }

  async function onSso() {
    setSsoSubmitting(true);
    setSsoError(null);
    try {
      const started = await startSso(orgSlug.trim());
      window.location.assign(started.authorization_url);
    } catch (caught) {
      setSsoError(
        caught instanceof ApiError ? caught.message : "Unexpected error starting SSO.",
      );
      setSsoSubmitting(false);
    }
  }

  return (
    <div className="flex min-h-screen flex-col bg-paper">
      <header className="flex h-14 shrink-0 items-center justify-between border-b border-hairline px-4 sm:px-6">
        <Link to="/" className="flex items-center gap-2.5 rounded-md" aria-label="VeritasLayer home">
          <BrandMark className="size-7" />
          <span className="text-[15px] font-semibold tracking-tight text-ink">VeritasLayer</span>
        </Link>
        <ThemeToggle />
      </header>

      <main id="main-content" className="flex flex-1 items-center justify-center px-4 py-10">
        <div className="grid w-full max-w-4xl gap-8 lg:grid-cols-[1.1fr_1fr] lg:items-center">
          <section className="hidden flex-col gap-5 lg:flex">
            <p className="text-xs font-medium tracking-wide text-muted uppercase">
              Verifiable evidence layer
            </p>
            <p className="font-editorial text-4xl leading-tight text-ink">
              Evidence an auditor can verify offline.
            </p>
            <p className="max-w-md text-sm text-muted">
              VeritasLayer records AI decisions in a hash-chained, signed ledger and explains them
              with citations — or abstains when the evidence is insufficient.
            </p>
            <div className="flex flex-wrap gap-2">
              <ProvenanceChip kind="observed" />
              <ProvenanceChip kind="inferred" />
              <ProvenanceChip kind="attested" />
            </div>
          </section>

          <section className="rounded-lg border border-hairline bg-surface p-6 shadow-elev-1">
            <p className="text-xs font-medium tracking-wide text-muted uppercase">Console access</p>
            <h1 className="mt-1 text-xl font-semibold tracking-tight text-ink">Sign in</h1>
            <p className="mt-1.5 text-[13px] text-muted">
              Use your workspace email and password. Sessions are stored in an HttpOnly cookie.
            </p>

            <form className="mt-5 flex flex-col gap-4" onSubmit={(event) => void onSubmit(event)}>
              <Input
                label="Work email"
                type="email"
                name="email"
                autoComplete="email"
                placeholder="you@company.com"
                value={email}
                onChange={(event) => setEmail(event.target.value)}
                required
              />
              <Input
                label="Password"
                type="password"
                name="password"
                autoComplete="current-password"
                value={password}
                onChange={(event) => setPassword(event.target.value)}
                required
              />
              <Button type="submit" className="mt-1 w-full" disabled={submitting}>
                {submitting ? "Signing in…" : "Sign in"}
              </Button>
              {error !== null ? (
                <div
                  role="alert"
                  className="flex items-start gap-2 rounded-md border border-warning/30 bg-warning-bg px-3 py-2 text-xs text-warning-strong"
                >
                  <AlertTriangle className="mt-0.5 size-3.5 shrink-0" aria-hidden="true" />
                  <div>
                    <p>{error}</p>
                    {requestId !== null ? (
                      <p className="mt-0.5 font-mono">request_id: {requestId}</p>
                    ) : null}
                  </div>
                </div>
              ) : null}
            </form>

            <div className="mt-5 border-t border-hairline pt-4">
              <p className="text-xs font-medium tracking-wide text-muted uppercase">
                Single sign-on
              </p>
              <div className="mt-2 flex items-end gap-2">
                <div className="flex-1">
                  <Input
                    label="Organization slug"
                    value={orgSlug}
                    placeholder="acme-ai"
                    onChange={(event) => setOrgSlug(event.target.value)}
                  />
                </div>
                <Button
                  variant="secondary"
                  onClick={() => void onSso()}
                  disabled={ssoSubmitting || orgSlug.trim() === ""}
                >
                  {ssoSubmitting ? "Redirecting…" : "Continue with SSO"}
                </Button>
              </div>
              {ssoError !== null ? (
                <p role="alert" className="mt-2 text-xs font-medium text-blocked">
                  {ssoError}
                </p>
              ) : null}
            </div>

            <div className="mt-4 flex flex-col gap-1.5 border-t border-hairline pt-4 text-xs text-muted">
              <p>
                New to VeritasLayer?{" "}
                <Link to="/register" className="text-verdict underline underline-offset-2">
                  Create a workspace
                </Link>
              </p>
              <p>
                <Link to="/forgot-password" className="text-verdict underline underline-offset-2">
                  Forgot password?
                </Link>
              </p>
            </div>
          </section>
        </div>
      </main>
    </div>
  );
}
