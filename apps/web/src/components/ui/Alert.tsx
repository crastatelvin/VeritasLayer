import { AlertTriangle, CheckCircle2, Info } from "lucide-react";
import type { ReactNode } from "react";

import { cn } from "../../lib/cn";

export type AlertTone = "error" | "warning" | "success" | "info";

const TONE_CLASSES: Record<AlertTone, string> = {
  error: "border-blocked/30 bg-blocked-bg text-blocked",
  warning: "border-warning/30 bg-warning-bg text-warning-strong",
  success: "border-verified/30 bg-verified-bg text-verified",
  info: "border-verdict/30 bg-verdict-bg text-verdict",
};

const TONE_ICONS = {
  error: AlertTriangle,
  warning: AlertTriangle,
  success: CheckCircle2,
  info: Info,
} as const;

export interface AlertProps {
  tone?: AlertTone;
  title?: string;
  children: ReactNode;
  className?: string;
  role?: "alert" | "status" | "note";
}

/** Inline notice with an icon and explicit text (status never colour-only). */
export function Alert({ tone = "info", title, children, className, role }: AlertProps) {
  const Icon = TONE_ICONS[tone];
  return (
    <div
      role={role ?? (tone === "error" ? "alert" : "status")}
      className={cn(
        "flex items-start gap-2 rounded-md border px-3 py-2 text-xs",
        TONE_CLASSES[tone],
        className,
      )}
    >
      <Icon className="mt-0.5 size-3.5 shrink-0" aria-hidden="true" />
      <div className="min-w-0">
        {title !== undefined ? <p className="font-medium">{title}</p> : null}
        <div className={title !== undefined ? "mt-0.5" : undefined}>{children}</div>
      </div>
    </div>
  );
}
