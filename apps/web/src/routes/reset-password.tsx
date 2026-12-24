import { useSearch } from "@tanstack/react-router";
import { Link } from "@tanstack/react-router";
import { useState, type FormEvent } from "react";

import { AuthShell } from "../components/AuthShell";
import { Alert } from "../components/ui/Alert";
import { Button, buttonClassName } from "../components/ui/Button";
import { Input } from "../components/ui/Input";
import { describeApiError, type DescribedError } from "../lib/errors";
import { resetPassword } from "../lib/identity";

export function ResetPasswordPage() {
  const search = useSearch({ from: "/reset-password" });
  const token = search.token ?? null;
  const [password, setPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [error, setError] = useState<DescribedError | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [updated, setUpdated] = useState(false);

  async function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (token === null) {
      return;
    }
    setError(null);
    if (password !== confirmPassword) {
      setError({ message: "Passwords do not match.", requestId: null });
      return;
    }
    setSubmitting(true);
    try {
      await resetPassword(token, password);
      setUpdated(true);
      setSubmitting(false);
    } catch (caught) {
      setError(describeApiError(caught));
      setSubmitting(false);
    }
  }

  if (token === null) {
    return (
      <AuthShell
        eyebrow="Account recovery"
        title="Reset your password"
        description="Choose a new password from the link in your reset email."
      >
        <Alert tone="warning" title="Missing reset link">
          This page needs the single-use token from your reset email. Request a new link to
          continue.
        </Alert>
        <Link
          to="/forgot-password"
          className={buttonClassName({ className: "mt-4 w-full" })}
        >
          Request a new link
        </Link>
        <p className="mt-5 border-t border-hairline pt-4 text-xs text-muted">
          <Link to="/login" className="text-verdict underline underline-offset-2">
            Back to sign in
          </Link>
        </p>
      </AuthShell>
    );
  }

  return (
    <AuthShell
      eyebrow="Account recovery"
      title="Choose a new password"
      description="Setting a new password signs out every existing session for your account."
    >
      {updated ? (
        <div className="flex flex-col gap-4">
          <Alert tone="success" title="Password updated">
            All existing sessions were signed out. Sign in with your new password.
          </Alert>
          <Link to="/login" className={buttonClassName({ className: "w-full" })}>
            Sign in
          </Link>
        </div>
      ) : (
        <form className="flex flex-col gap-4" onSubmit={(event) => void onSubmit(event)}>
          <Input
            label="New password"
            type="password"
            name="new-password"
            autoComplete="new-password"
            minLength={12}
            hint="At least 12 characters."
            value={password}
            onChange={(event) => setPassword(event.target.value)}
            required
          />
          <Input
            label="Confirm new password"
            type="password"
            name="confirm-password"
            autoComplete="new-password"
            minLength={12}
            value={confirmPassword}
            onChange={(event) => setConfirmPassword(event.target.value)}
            required
          />
          <Button type="submit" className="mt-1 w-full" disabled={submitting}>
            {submitting ? "Updating password…" : "Set new password"}
          </Button>
          {error !== null ? (
            <Alert tone="error">
              <p>{error.message}</p>
              {error.requestId !== null ? (
                <p className="mt-0.5 font-mono">request_id: {error.requestId}</p>
              ) : null}
            </Alert>
          ) : null}
        </form>
      )}
      {!updated ? (
        <p className="mt-5 border-t border-hairline pt-4 text-xs text-muted">
          Link expired?{" "}
          <Link to="/forgot-password" className="text-verdict underline underline-offset-2">
            Request a new one
          </Link>
        </p>
      ) : null}
    </AuthShell>
  );
}
