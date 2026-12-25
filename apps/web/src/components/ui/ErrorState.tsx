import { AlertTriangle, RotateCw } from "lucide-react";

import { cn } from "../../lib/cn";
import { ApiError } from "../../lib/api";
import { Button } from "./Button";

export function errorMessage(error: unknown): string {
  if (error instanceof ApiError || error instanceof Error) {
    return error.message;
  }
  return "Unexpected error.";
}

export function errorRequestId(error: unknown): string | undefined {
  return error instanceof ApiError ? error.requestId : undefined;
}

export interface ErrorStateProps {
  title: string;
  error?: unknown;
  onRetry?: () => void;
  className?: string;
  compact?: boolean;
}

/**
 * Human-readable failure notice with the request ID (when the API supplied one)
 * and a retry action (DESIGN §10.4). Status is never colour-only: icon + text.
 */
export function ErrorState({ title, error, onRetry, className, compact = false }: ErrorStateProps) {
  const requestId = errorRequestId(error);
  return (
    <div
      role="alert"
      className={cn(
        "flex items-start gap-2.5 rounded-lg border border-warning/30 bg-warning-bg text-sm",
        compact ? "px-3 py-2" : "px-4 py-3",
        className,
      )}
    >
      <AlertTriangle className="mt-0.5 size-4 shrink-0 text-warning" aria-hidden="true" />
      <div className="min-w-0">
        <p className="font-medium text-ink">{title}</p>
        {error !== undefined ? (
          <p className="text-[13px] break-words text-muted">{errorMessage(error)}</p>
        ) : null}
        {requestId !== undefined && requestId !== "" ? (
          <p className="mt-1 font-mono text-xs break-all text-muted">Request ID: {requestId}</p>
        ) : null}
        {onRetry !== undefined ? (
          <div className="mt-2">
            <Button variant="secondary" size="sm" onClick={onRetry}>
              <RotateCw className="size-3.5" aria-hidden="true" />
              Retry
            </Button>
          </div>
        ) : null}
      </div>
    </div>
  );
}
