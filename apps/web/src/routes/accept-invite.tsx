import { useQueryClient } from "@tanstack/react-query";
import { Link, useSearch } from "@tanstack/react-router";
import { useState, type FormEvent } from "react";

import { AuthShell } from "../components/AuthShell";
import { Alert } from "../components/ui/Alert";
import { Button, buttonClassName } from "../components/ui/Button";
import { Input } from "../components/ui/Input";
import { describeApiError, type DescribedError } from "../lib/errors";
import { acceptInvitation } from "../lib/identity";
import { sessionQueryOptions } from "../lib/session";

export function AcceptInvitePage() {
  const search = useSearch({ from: "/accept-invite" });
  const token = search.token ?? null;
  const queryClient = useQueryClient();
  const [name, setName] = useState("");
  const [password, setPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [error, setError] = useState<DescribedError | null>(null);
  const [submitting, setSubmitting] = useState(false);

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
      const session = await acceptInvitation({
        token,
        password,
        name: name.trim(),
      });
      queryClient.setQueryData(sessionQueryOptions().queryKey, session);
      window.location.assign("/");
    } catch (caught) {
      setError(describeApiError(caught));
      setSubmitting(false);
    }
  }

  if (token === null) {
    return (
      <AuthShell
        eyebrow="Team invitation"
        title="Accept your invitation"
        description="Open the link from your invitation email to join a workspace."
      >
        <Alert tone="warning" title="Missing invitation link">
          This page needs the single-use token from your invitation email. Ask a workspace admin
          to invite you again if the link has expired.
        </Alert>
        <Link to="/login" className={buttonClassName({ className: "mt-4 w-full" })}>
          Back to sign in
        </Link>
      </AuthShell>
    );
  }

  return (
    <AuthShell
      eyebrow="Team invitation"
      title="Join your workspace"
      description="Set your name and a password to accept the invitation. If you already have an account, use its existing password."
    >
      <form className="flex flex-col gap-4" onSubmit={(event) => void onSubmit(event)}>
        <Input
          label="Full name"
          name="name"
          autoComplete="name"
          placeholder="Ada Lovelace"
          value={name}
          onChange={(event) => setName(event.target.value)}
          required
        />
        <Input
          label="Password"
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
          label="Confirm password"
          type="password"
          name="confirm-password"
          autoComplete="new-password"
          minLength={12}
          value={confirmPassword}
          onChange={(event) => setConfirmPassword(event.target.value)}
          required
        />
        <Button type="submit" className="mt-1 w-full" disabled={submitting}>
          {submitting ? "Accepting invitation…" : "Accept invitation"}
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
      <p className="mt-5 border-t border-hairline pt-4 text-xs text-muted">
        Already joined?{" "}
        <Link to="/login" className="text-verdict underline underline-offset-2">
          Sign in
        </Link>
      </p>
    </AuthShell>
  );
}
