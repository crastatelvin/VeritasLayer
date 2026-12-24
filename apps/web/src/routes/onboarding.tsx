import { Link } from "@tanstack/react-router";

import { BrandMark } from "../components/BrandMark";
import { ThemeToggle } from "../components/ThemeToggle";
import { OnboardingWizard } from "../features/onboarding/OnboardingWizard";

export function OnboardingPage() {
  return (
    <div className="flex min-h-screen flex-col bg-paper">
      <a
        href="#main-content"
        className="sr-only focus:not-sr-only focus:fixed focus:top-3 focus:left-3 focus:z-50 focus:rounded-md focus:bg-surface focus:px-3 focus:py-2 focus:text-sm focus:text-ink focus:shadow-elev-2"
      >
        Skip to content
      </a>
      <header className="flex h-14 shrink-0 items-center justify-between border-b border-hairline bg-paper px-4 sm:px-6">
        <Link
          to="/onboarding"
          className="flex items-center gap-2.5 rounded-md"
          aria-label="VeritasLayer onboarding"
        >
          <BrandMark className="size-7" />
          <span className="text-[15px] font-semibold tracking-tight text-ink">VeritasLayer</span>
        </Link>
        <div className="flex items-center gap-3">
          <Link
            to="/"
            className="vl-transition rounded-sm px-1.5 py-1 text-[13px] text-muted hover:bg-raised hover:text-ink"
          >
            Console
          </Link>
          <ThemeToggle />
        </div>
      </header>
      <main id="main-content" className="mx-auto w-full max-w-4xl flex-1 px-4 py-8 sm:px-6">
        <OnboardingWizard />
      </main>
    </div>
  );
}
