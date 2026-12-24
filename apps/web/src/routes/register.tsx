import { useQueryClient } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import { useState, type FormEvent } from "react";

import { AuthShell } from "../components/AuthShell";
import { Alert } from "../components/ui/Alert";
import { Button } from "../components/ui/Button";
import { Input } from "../components/ui/Input";
import { describeApiError, type DescribedError } from "../lib/errors";
import { registerAccount } from "../lib/identity";
import { sessionQueryOptions } from "../lib/session";

export function RegisterPage() {
  const queryClient = useQueryClient();
  const [email, setEmail] = useState("");
  const [name, setName] = useState("");
  const [orgName, setOrgName] = useState("");
  const [password, setPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [error, setError] = useState<DescribedError | null>(null);
  const [submitting, setSubmitting] = useState(false);

  async function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError(null);
    if (password !== confirmPassword) {
      setError({ message: "Passwords do not match.", requestId: null });
      return;
    }
    setSubmitting(true);
    try {
      const session = await registerAccount({
        email: email.trim(),
        password,
        name: name.trim(),
        orgName: orgName.trim(),
      });
      queryClient.setQueryData(sessionQueryOptions().queryKey, session);
      window.location.assign("/onboarding");
    } catch (caught) {
      setError(describeApiError(caught));
      setSubmitting(false);
    }
  }

  return (
    <AuthShell
      eyebrow="Create workspace"
      title="Start recording verifiable decisions"
      description="Create a workspace, connect an agent and record your first signed decision in a few minutes."
    >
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
          label="Organization name"
          name="organization"
          autoComplete="organization"
          placeholder="Analytical Engines"
          value={orgName}
          onChange={(event) => setOrgName(event.target.value)}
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
          {submitting ? "Creating workspace…" : "Create workspace"}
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
        Already have a workspace?{" "}
        <Link to="/login" className="text-verdict underline underline-offset-2">
          Sign in
        </Link>
      </p>
    </AuthShell>
  );
}
