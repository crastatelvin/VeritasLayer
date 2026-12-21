import { cn } from "../lib/cn";

/**
 * VeritasLayer mark: three stacked translucent-edged layers forming a "V"
 * seal — Observed, Inferred, Attested.
 */
export function BrandMark({ className }: { className?: string }) {
  return (
    <svg
      viewBox="0 0 32 32"
      className={cn("size-8", className)}
      aria-hidden="true"
      focusable="false"
    >
      <rect x="0.75" y="0.75" width="30.5" height="30.5" rx="6.25" className="fill-ink" />
      <path
        d="M6 8.5h20l-9.2 16h-1.6L6 8.5Z"
        fill="none"
        stroke="var(--vl-surface)"
        strokeWidth="1.3"
        strokeLinejoin="round"
        opacity="0.5"
      />
      <path
        d="M8.5 8.5h15L16 20.5 8.5 8.5Z"
        fill="none"
        stroke="var(--vl-surface)"
        strokeWidth="1.3"
        strokeLinejoin="round"
        opacity="0.8"
      />
      <path d="M11 8.5h10L16 16 11 8.5Z" fill="var(--vl-verdict)" />
    </svg>
  );
}
