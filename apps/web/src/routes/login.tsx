import { Link } from "@tanstack/react-router";
import { useState } from "react";

import { BrandMark } from "../components/BrandMark";
import { ThemeToggle } from "../components/ThemeToggle";
import { Button } from "../components/ui/Button";
import { Input } from "../components/ui/Input";
import { ProvenanceChip } from "../components/ui/ProvenanceChip";

export function LoginPage() {
  const [submitted, setSubmitted] = useState(false);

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
              Session authentication is not wired in this skeleton — it lands in M1.4.
            </p>

            <form
              className="mt-5 flex flex-col gap-4"
              onSubmit={(event) => {
                event.preventDefault();
                setSubmitted(true);
              }}
            >
              <Input
                label="Work email"
                type="email"
                name="email"
                autoComplete="email"
                placeholder="you@company.com"
                required
              />
              <Input
                label="Password"
                type="password"
                name="password"
                autoComplete="current-password"
                required
              />
              <Button type="submit" className="mt-1 w-full">
                Sign in
              </Button>
              {submitted ? (
                <p
                  role="status"
                  className="rounded-md border border-warning/30 bg-warning-bg px-3 py-2 text-xs text-warning-strong"
                >
                  Authentication is not enabled in this build. No credentials were sent.
                </p>
              ) : null}
            </form>

            <p className="mt-4 text-xs text-muted">
              Accounts, sessions and API keys arrive in M1.4.{" "}
              <Link to="/" className="text-verdict hover:underline">
                Back to overview
              </Link>
            </p>
          </section>
        </div>
      </main>
    </div>
  );
}
