import { Check, Copy } from "lucide-react";
import { useEffect, useState } from "react";

import { cn } from "../../lib/cn";

type CopyStatus = "idle" | "copied" | "failed";

export interface HashCopyProps {
  value: string;
  label?: string;
  className?: string;
}

/**
 * Monospace hash/ID display with a copy control. Hash text is rendered as
 * plain text (never HTML) and wraps inside narrow columns.
 */
export function HashCopy({ value, label = "hash", className }: HashCopyProps) {
  const [status, setStatus] = useState<CopyStatus>("idle");

  useEffect(() => {
    if (status === "idle") {
      return;
    }
    const timer = window.setTimeout(() => setStatus("idle"), 1600);
    return () => window.clearTimeout(timer);
  }, [status]);

  async function copy() {
    try {
      await navigator.clipboard.writeText(value);
      setStatus("copied");
    } catch {
      setStatus("failed");
    }
  }

  return (
    <div
      className={cn(
        "flex items-start gap-2 rounded-md border border-hairline bg-surface px-3 py-2",
        className,
      )}
    >
      <code className="min-w-0 flex-1 font-mono text-[13px] leading-5 break-all text-ink">
        {value}
      </code>
      <button
        type="button"
        onClick={() => void copy()}
        className="vl-transition inline-flex size-7 shrink-0 items-center justify-center rounded-sm text-muted hover:bg-raised hover:text-ink"
        aria-label={`Copy ${label}`}
        title={`Copy ${label}`}
      >
        {status === "copied" ? (
          <Check className="size-4 text-verified" aria-hidden="true" />
        ) : (
          <Copy className="size-4" aria-hidden="true" />
        )}
      </button>
      <span className="sr-only" role="status" aria-live="polite">
        {status === "copied" ? "Copied to clipboard" : status === "failed" ? "Copy failed" : ""}
      </span>
    </div>
  );
}
