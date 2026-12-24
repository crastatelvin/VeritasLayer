import { Link } from "@tanstack/react-router";
import type { ReactNode } from "react";

import { BrandMark } from "./BrandMark";
import { ThemeToggle } from "./ThemeToggle";
import { ProvenanceChip } from "./ui/ProvenanceChip";

export interface AuthShellProps {
  eyebrow?: string;
  title: string;
  description?: string;
  children: ReactNode;
}

/** Bare, navigable shell for public account pages (register, reset, invite). */
export function AuthShell({ eyebrow = "Console access", title, description, children }: AuthShellProps) {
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
            <p className="text-xs font-medium tracking-wide text-muted uppercase">{eyebrow}</p>
            <h1 className="mt-1 text-xl font-semibold tracking-tight text-ink">{title}</h1>
            {description !== undefined ? (
              <p className="mt-1.5 text-[13px] text-muted">{description}</p>
            ) : null}
            <div className="mt-5">{children}</div>
          </section>
        </div>
      </main>
    </div>
  );
}
