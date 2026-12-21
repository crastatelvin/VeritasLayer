import type { ReactNode } from "react";

import { cn } from "../../lib/cn";

export type BadgeTone = "neutral" | "info" | "verified" | "warning" | "blocked" | "inferred";

const TONE_CLASSES: Record<BadgeTone, string> = {
  neutral: "border-hairline bg-raised text-muted",
  info: "border-verdict/30 bg-verdict-bg text-verdict",
  verified: "border-verified/30 bg-verified-bg text-verified",
  warning: "border-warning/30 bg-warning-bg text-warning-strong",
  blocked: "border-blocked/30 bg-blocked-bg text-blocked",
  inferred: "border-inferred/30 bg-inferred-bg text-inferred-strong",
};

export interface BadgeProps {
  tone?: BadgeTone;
  icon?: ReactNode;
  children: ReactNode;
  className?: string;
  title?: string;
}

/**
 * Status badge. Always render an icon or explicit text label alongside colour
 * so status is never conveyed by colour alone.
 */
export function Badge({ tone = "neutral", icon, children, className, title }: BadgeProps) {
  return (
    <span
      className={cn(
        "inline-flex items-center gap-1.5 rounded-md border px-2 py-0.5 text-xs font-medium",
        TONE_CLASSES[tone],
        className,
      )}
      title={title}
    >
      {icon ? (
        <span className="inline-flex shrink-0" aria-hidden="true">
          {icon}
        </span>
      ) : null}
      {children}
    </span>
  );
}
