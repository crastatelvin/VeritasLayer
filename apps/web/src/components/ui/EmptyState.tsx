import type { ReactNode } from "react";

export interface EmptyStateProps {
  icon?: ReactNode;
  title: string;
  description: string;
  action?: ReactNode;
  className?: string;
}

export function EmptyState({ icon, title, description, action, className }: EmptyStateProps) {
  return (
    <section
      className={
        className ??
        "flex flex-col items-center justify-center rounded-lg border border-dashed border-hairline bg-surface px-6 py-10 text-center"
      }
    >
      {icon !== undefined ? (
        <div
          className="mb-3 flex size-10 items-center justify-center rounded-lg border border-hairline bg-raised text-muted"
          aria-hidden="true"
        >
          {icon}
        </div>
      ) : null}
      <h2 className="text-base font-semibold text-ink">{title}</h2>
      <p className="mt-1.5 max-w-md text-sm text-muted">{description}</p>
      {action !== undefined ? <div className="mt-4">{action}</div> : null}
    </section>
  );
}
