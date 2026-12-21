import { useInfiniteQuery } from "@tanstack/react-query";
import { Link, useNavigate, useSearch } from "@tanstack/react-router";
import { useVirtualizer } from "@tanstack/react-virtual";
import { AlertTriangle, ChevronRight, ScrollText, X } from "lucide-react";
import { useEffect, useRef, useState } from "react";

import { Badge, type BadgeTone } from "../components/ui/Badge";
import { Button } from "../components/ui/Button";
import { EmptyState } from "../components/ui/EmptyState";
import { Input } from "../components/ui/Input";
import { PageHeader } from "../components/ui/PageHeader";
import { ApiError } from "../lib/api";
import { fetchDecisions, type DecisionSummary } from "../lib/decisions";
import { formatRelative } from "../lib/format";

const RISK_TONE: Record<string, BadgeTone> = {
  low: "verified",
  medium: "info",
  high: "warning",
  critical: "blocked",
  unknown: "neutral",
};

const STATUS_TONE: Record<string, BadgeTone> = {
  recorded: "info",
  pending_review: "warning",
  approved: "verified",
  denied: "blocked",
  executed: "verified",
  not_executed: "neutral",
};

const ROW_HEIGHT = 96;

function DecisionRow({ decision }: { decision: DecisionSummary }) {
  return (
    <Link
      to="/decisions/$decisionId"
      params={{ decisionId: decision.decision_id }}
      search={{ tab: "overview" }}
      className="vl-transition block rounded-md border border-hairline bg-surface px-4 py-3 hover:border-hairline-strong hover:bg-raised"
    >
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-2">
            <span className="truncate text-sm font-medium text-ink">
              {decision.decision_type}
            </span>
            {decision.outcome ? <Badge tone="neutral">{decision.outcome}</Badge> : null}
            <Badge tone={RISK_TONE[decision.risk] ?? "neutral"}>risk {decision.risk}</Badge>
            <Badge tone={STATUS_TONE[decision.status] ?? "neutral"}>{decision.status}</Badge>
          </div>
          <p className="mt-1 line-clamp-2 text-[13px] text-muted">
            {decision.summary ?? "No summary recorded."}
          </p>
        </div>
        <div className="flex shrink-0 items-center gap-2 text-xs text-muted">
          <span title={decision.occurred_at}>{formatRelative(decision.occurred_at)}</span>
          <ChevronRight className="size-4" aria-hidden="true" />
        </div>
      </div>
      <p className="mt-2 truncate font-mono text-xs text-muted">{decision.decision_id}</p>
    </Link>
  );
}

export function DecisionsPage() {
  const search = useSearch({ from: "/decisions" });
  const navigate = useNavigate();
  const [typeInput, setTypeInput] = useState(search.type ?? "");
  const parentRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    setTypeInput(search.type ?? "");
  }, [search.type]);

  const query = useInfiniteQuery({
    queryKey: ["decisions", search.risk, search.status, search.type, search.trace],
    queryFn: ({ pageParam, signal }) =>
      fetchDecisions(
        {
          risk: search.risk,
          status: search.status,
          decision_type: search.type,
          trace_id: search.trace,
        },
        pageParam,
        signal,
      ),
    initialPageParam: null as string | null,
    getNextPageParam: (lastPage) => lastPage.next_cursor,
  });

  const items = query.data?.pages.flatMap((page) => page.items) ?? [];
  const virtualizer = useVirtualizer({
    count: items.length,
    getScrollElement: () => parentRef.current,
    estimateSize: () => ROW_HEIGHT,
    overscan: 6,
  });
  const virtualItems = virtualizer.getVirtualItems();
  const lastVirtual = virtualItems[virtualItems.length - 1];

  useEffect(() => {
    if (
      lastVirtual !== undefined &&
      lastVirtual.index >= items.length - 1 &&
      query.hasNextPage &&
      !query.isFetchingNextPage
    ) {
      void query.fetchNextPage();
    }
  }, [lastVirtual, items.length, query]);

  function setFilter(key: "risk" | "status" | "type" | "trace", value: string) {
    const next = { ...search };
    if (value) {
      next[key] = value;
    } else {
      delete next[key];
    }
    void navigate({ to: "/decisions", search: next, replace: true });
  }

  const hasFilters = Boolean(search.risk || search.status || search.type || search.trace);
  const error = query.error;

  return (
    <div className="flex flex-col gap-4">
      <PageHeader
        eyebrow="Ledger"
        title="Decisions"
        description="Every decision recorded in the verifiable ledger, newest first. Filters are kept in the URL."
      />

      <form
        className="flex flex-wrap items-end gap-2"
        onSubmit={(event) => {
          event.preventDefault();
          setFilter("type", typeInput.trim());
        }}
        aria-label="Decision filters"
      >
        <label className="flex flex-col gap-1 text-xs text-muted">
          Risk
          <select
            className="h-9 rounded-md border border-hairline bg-surface px-2 text-sm text-ink"
            value={search.risk ?? ""}
            onChange={(event) => setFilter("risk", event.target.value)}
          >
            <option value="">Any</option>
            <option value="low">low</option>
            <option value="medium">medium</option>
            <option value="high">high</option>
            <option value="critical">critical</option>
            <option value="unknown">unknown</option>
          </select>
        </label>
        <label className="flex flex-col gap-1 text-xs text-muted">
          Status
          <select
            className="h-9 rounded-md border border-hairline bg-surface px-2 text-sm text-ink"
            value={search.status ?? ""}
            onChange={(event) => setFilter("status", event.target.value)}
          >
            <option value="">Any</option>
            <option value="recorded">recorded</option>
            <option value="pending_review">pending_review</option>
            <option value="approved">approved</option>
            <option value="denied">denied</option>
            <option value="executed">executed</option>
            <option value="not_executed">not_executed</option>
          </select>
        </label>
        <div className="w-52">
          <Input
            label="Decision type"
            value={typeInput}
            onChange={(event) => setTypeInput(event.target.value)}
            placeholder="e.g. claim_denial"
            hint="Press Enter to apply."
          />
        </div>
        {hasFilters ? (
          <Button
            variant="ghost"
            size="sm"
            onClick={() => {
              setTypeInput("");
              void navigate({ to: "/decisions", search: {}, replace: true });
            }}
          >
            <X className="size-3.5" aria-hidden="true" />
            Clear
          </Button>
        ) : null}
      </form>

      {query.isPending ? (
        <p role="status" className="text-sm text-muted">
          Loading decisions…
        </p>
      ) : null}

      {error !== null && error !== undefined ? (
        <div className="flex items-start gap-2.5 rounded-lg border border-warning/30 bg-warning-bg px-4 py-3 text-sm">
          <AlertTriangle className="mt-0.5 size-4 shrink-0 text-warning" aria-hidden="true" />
          <div>
            <p className="font-medium text-ink">Could not load decisions</p>
            <p className="text-[13px] text-muted">
              {error instanceof ApiError || error instanceof Error
                ? error.message
                : "Unexpected error."}
            </p>
            <div className="mt-2">
              <Button variant="secondary" size="sm" onClick={() => void query.refetch()}>
                Retry
              </Button>
            </div>
          </div>
        </div>
      ) : null}

      {!query.isPending && error === null && items.length === 0 ? (
        <EmptyState
          icon={<ScrollText className="size-5" />}
          title="No decisions match"
          description={
            hasFilters
              ? "Clear the filters or ingest events for an agent to see decisions here."
              : "No decisions have been recorded yet. Ingest events with the SDK or POST /v1/ingest."
          }
        />
      ) : null}

      {items.length > 0 ? (
        <div
          ref={parentRef}
          className="vl-scrollbar h-[calc(100vh-22rem)] min-h-64 overflow-auto"
          role="list"
          aria-label="Decision feed"
        >
          <div style={{ height: virtualizer.getTotalSize(), position: "relative" }}>
            {virtualItems.map((virtualRow) => {
              const decision = items[virtualRow.index];
              if (decision === undefined) {
                return null;
              }
              return (
                <div
                  key={virtualRow.key}
                  ref={virtualizer.measureElement}
                  data-index={virtualRow.index}
                  role="listitem"
                  style={{
                    position: "absolute",
                    top: 0,
                    left: 0,
                    width: "100%",
                    transform: `translateY(${virtualRow.start}px)`,
                    paddingBottom: 8,
                  }}
                >
                  <DecisionRow decision={decision} />
                </div>
              );
            })}
          </div>
        </div>
      ) : null}

      {query.isFetchingNextPage ? (
        <p role="status" className="text-xs text-muted">
          Loading more…
        </p>
      ) : null}
    </div>
  );
}
