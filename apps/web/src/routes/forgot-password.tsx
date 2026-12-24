import { Link } from "@tanstack/react-router";
import { useState, type FormEvent } from "react";

import { AuthShell } from "../components/AuthShell";
import { Alert } from "../components/ui/Alert";
import { Button } from "../components/ui/Button";
import { Input } from "../components/ui/Input";
import { describeApiError, type DescribedError } from "../lib/errors";
import { requestPasswordReset } from "../lib/identity";

export function ForgotPasswordPage() {
  const [email, setEmail] = useState("");
  const [submittedEmail, setSubmittedEmail] = useState<string | null>(null);
  const [error, setError] = useState<DescribedError | null>(null);
  const [submitting, setSubmitting] = useState(false);

  async function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError(null);
    setSubmitting(true);
    const target = email.trim();
    try {
      await requestPasswordReset(target);
      setSubmittedEmail(target);
      setSubmitting(false);
    } catch (caught) {
      setError(describeApiError(caught));
      setSubmitting(false);
    }
  }

  return (
    <AuthShell
      eyebrow="Account recovery"
      title="Reset your password"
      description="Enter your work email and we will send a single-use reset link if an account exists."
    >
      {submittedEmail !== null ? (
        <div className="flex flex-col gap-4">
          <Alert tone="success" title="Check your inbox">
            If an account exists for {submittedEmail}, a password reset link is on its way. The
            link is single-use and expires shortly.
          </Alert>
          <Button variant="secondary" onClick={() => setSubmittedEmail(null)}>
            Use another email
          </Button>
        </div>
      ) : (
        <form className="flex flex-col gap-4" onSubmit={(event) => void onSubmit(event)}>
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
          <Button type="submit" className="mt-1 w-full" disabled={submitting}>
            {submitting ? "Sending reset link…" : "Send reset link"}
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

      <p className="mt-5 border-t border-hairline pt-4 text-xs text-muted">
        Remembered your password?{" "}
        <Link to="/login" className="text-verdict underline underline-offset-2">
          Sign in
        </Link>
      </p>
    </AuthShell>
  );
}
