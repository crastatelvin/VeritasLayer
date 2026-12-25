import type { HTMLAttributes } from "react";

import { cn } from "../../lib/cn";

export function Skeleton({ className, ...rest }: HTMLAttributes<HTMLSpanElement>) {
  return (
    <span
      aria-hidden="true"
      className={cn("vl-skeleton block rounded-md bg-raised", className)}
      {...rest}
    />
  );
}

export interface SkeletonListProps {
  /** Screen-reader status text announced while loading. */
  label: string;
  rows?: number;
  className?: string;
}

/** Layout-matching loading placeholder for stacked card lists (DESIGN §10.4). */
export function SkeletonList({ label, rows = 4, className }: SkeletonListProps) {
  return (
    <div role="status" aria-live="polite" className={cn("flex flex-col gap-2", className)}>
      <span className="sr-only">{label}</span>
      {Array.from({ length: rows }, (_, index) => (
        <div
          key={index}
          aria-hidden="true"
          className="rounded-md border border-hairline bg-surface px-4 py-3"
        >
          <div className="flex items-center gap-2">
            <Skeleton className="h-4 w-28" />
            <Skeleton className="h-4 w-16" />
          </div>
          <Skeleton className="mt-2 h-3 w-2/3" />
        </div>
      ))}
    </div>
  );
}

export function SkeletonTable({ label, rows = 5 }: { label: string; rows?: number }) {
  return (
    <div
      role="status"
      aria-live="polite"
      className="rounded-lg border border-hairline bg-surface p-4 shadow-elev-1"
    >
      <span className="sr-only">{label}</span>
      {Array.from({ length: rows }, (_, index) => (
        <div
          key={index}
          aria-hidden="true"
          className="flex items-center gap-4 border-b border-hairline py-2.5 last:border-b-0"
        >
          <Skeleton className="h-3 w-24" />
          <Skeleton className="h-3 flex-1" />
          <Skeleton className="h-3 w-16" />
        </div>
      ))}
    </div>
  );
}
