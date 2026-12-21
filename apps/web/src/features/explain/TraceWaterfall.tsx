import { useState } from "react";

import { Badge } from "../../components/ui/Badge";
import { cn } from "../../lib/cn";
import { formatDateTime, formatDuration, prettyJson } from "../../lib/format";
import type { DecisionTrace } from "../../lib/decisions";

function durationMs(startedAt: string, endedAt: string | null): number {
  if (!endedAt) {
    return 0;
  }
  return Math.max(0, new Date(endedAt).getTime() - new Date(startedAt).getTime());
}

/** Span waterfall with a keyboard-accessible inspector. */
export function TraceWaterfall({ trace }: { trace: DecisionTrace }) {
  const [selected, setSelected] = useState<string | null>(null);
  const maxDuration = Math.max(1, ...trace.spans.map((span) => durationMs(span.started_at, span.ended_at)));
  const selectedSpan = trace.spans.find((span) => span.span_id === selected);

  return (
    <div className="grid gap-3 lg:grid-cols-[minmax(0,1.4fr)_minmax(0,1fr)]">
      <ul className="flex flex-col gap-1" aria-label="Span waterfall">
        {trace.spans.map((span) => {
          const ms = durationMs(span.started_at, span.ended_at);
          const width = Math.max(2, Math.round((ms / maxDuration) * 100));
          const isSelected = selected === span.span_id;
          return (
            <li key={span.span_id}>
              <button
                type="button"
                onClick={() => setSelected(span.span_id)}
                aria-pressed={isSelected}
                className={cn(
                  "vl-transition w-full rounded-md border px-2.5 py-2 text-left",
                  isSelected
                    ? "border-verdict bg-verdict-bg"
                    : "border-hairline bg-paper hover:border-hairline-strong",
                )}
              >
                <span className="flex items-center justify-between gap-2">
                  <span className="flex min-w-0 items-center gap-2">
                    <Badge tone="neutral">{span.kind}</Badge>
                    <span className="truncate text-[13px] font-medium text-ink">
                      {span.name ?? span.span_id}
                    </span>
                  </span>
                  <span className="shrink-0 text-xs text-muted">
                    {formatDuration(span.started_at, span.ended_at)}
                  </span>
                </span>
                <span className="mt-1.5 flex h-2 w-full overflow-hidden rounded-sm bg-raised" aria-hidden="true">
                  <span
                    className={cn(
                      "h-full rounded-sm",
                      span.status === "error"
                        ? "bg-blocked"
                        : span.status === "running"
                          ? "bg-verdict"
                          : "bg-verified",
                    )}
                    style={{ width: `${width}%` }}
                  />
                </span>
              </button>
            </li>
          );
        })}
      </ul>

      <aside className="rounded-md border border-hairline bg-paper p-3" aria-live="polite">
        <h3 className="text-xs font-medium tracking-wide text-muted uppercase">Span inspector</h3>
        {selectedSpan === undefined ? (
          <p className="mt-2 text-[13px] text-muted">Select a span to inspect it.</p>
        ) : (
          <div className="mt-2 flex flex-col gap-1.5 text-[13px]">
            <p className="font-medium text-ink">{selectedSpan.name ?? selectedSpan.span_id}</p>
            <p className="text-xs text-muted">
              {selectedSpan.span_id}
              {selectedSpan.parent_span_id ? ` · parent ${selectedSpan.parent_span_id}` : ""}
            </p>
            <p className="text-xs text-muted">
              started {formatDateTime(selectedSpan.started_at)} ·{" "}
              {formatDuration(selectedSpan.started_at, selectedSpan.ended_at)}
            </p>
            <Badge tone={selectedSpan.status === "error" ? "blocked" : "verified"}>
              {selectedSpan.status}
            </Badge>
            {Object.keys(selectedSpan.attributes).length > 0 ? (
              <pre className="vl-scrollbar mt-1 max-h-64 overflow-auto rounded-sm bg-surface p-2 font-mono text-xs text-ink">
                {prettyJson(selectedSpan.attributes)}
              </pre>
            ) : (
              <p className="text-xs text-muted">No attributes recorded.</p>
            )}
          </div>
        )}
      </aside>
    </div>
  );
}
