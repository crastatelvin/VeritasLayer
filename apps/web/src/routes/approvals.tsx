import { useInfiniteQuery } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import { CheckCircle2, ChevronRight, Inbox } from "lucide-react";

import { SlaCountdown } from "../components/SlaCountdown";
import { Badge, type BadgeTone } from "../components/ui/Badge";
import { Button } from "../components/ui/Button";
import { EmptyState } from "../components/ui/EmptyState";
import { ErrorState } from "../components/ui/ErrorState";
import { PageHeader } from "../components/ui/PageHeader";
import { SkeletonList } from "../components/ui/Skeleton";
import { fetchApprovals, type Approval } from "../lib/approvals";
import { formatRelative } from "../lib/format";
import { useState } from "react";

const STATUS_TONE: Record<string, BadgeTone> = {
  pending: "warning",
  approved: "verified",
  denied: "blocked",
  expired: "neutral",
  cancelled: "neutral",
};

function ApprovalRow({ approval }: { approval: Approval }) {
  return (
    <Link
      to="/approvals/$approvalId"
      params={{ approvalId: approval.id }}
      className="vl-transition block rounded-md border border-hairline bg-surface px-4 py-3 hover:border-hairline-strong hover:bg-raised"
    >
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-2">
            <span className="truncate text-sm font-medium text-ink">{approval.title}</span>
            <Badge tone={STATUS_TONE[approval.status] ?? "neutral"}>{approval.status}</Badge>
            <Badge tone="info">role {approval.required_role}</Badge>
            {approval.required_approvals > 1 ? (
              <Badge tone="neutral">
                {approval.approval_count}/{approval.required_approvals} approvals
              </Badge>
            ) : null}
          </div>
          <p className="mt-1 line-clamp-2 text-[13px] text-muted">
            {approval.summary ?? "No summary provided."}
          </p>
        </div>
        <div className="flex shrink-0 items-center gap-2 text-xs">
          {approval.status === "pending" ? (
            <SlaCountdown dueAt={approval.due_at} />
          ) : (
            <span className="text-muted">
              {approval.decided_at === null
                ? formatRelative(approval.updated_at)
                : formatRelative(approval.decided_at)}
            </span>
          )}
          <ChevronRight className="size-4 text-muted" aria-hidden="true" />
        </div>
      </div>
      {approval.decision_id !== null ? (
        <p className="mt-2 truncate font-mono text-xs text-muted">{approval.decision_id}</p>
      ) : null}
    </Link>
  );
}

export function ApprovalsPage() {
  const [status, setStatus] = useState("pending");
  const approvals = useInfiniteQuery({
    queryKey: ["approvals", status],
    queryFn: ({ pageParam, signal }) =>
      fetchApprovals({ status: status === "" ? undefined : status }, pageParam, signal),
    initialPageParam: null as string | null,
    getNextPageParam: (lastPage) => lastPage.next_cursor,
  });
  const items = approvals.data?.pages.flatMap((page) => page.items) ?? [];

  return (
    <div className="flex flex-col gap-5">
      <PageHeader
        eyebrow="Oversight"
        title="Approvals"
        description="Human oversight queue. Decisions require a written reason and are attested with the organization's signing key; SLA timers escalate and expire requests."
      />

      <label className="flex w-fit flex-col gap-1 text-xs text-muted">
        Status
        <select
          className="h-9 rounded-md border border-hairline bg-surface px-2 text-sm text-ink"
          value={status}
          onChange={(event) => setStatus(event.target.value)}
        >
          <option value="pending">Pending</option>
          <option value="approved">Approved</option>
          <option value="denied">Denied</option>
          <option value="expired">Expired</option>
          <option value="cancelled">Cancelled</option>
          <option value="">All</option>
        </select>
      </label>

      {approvals.isError ? (
        <ErrorState
          title="Could not load approvals"
          error={approvals.error}
          onRetry={() => void approvals.refetch()}
        />
      ) : null}

      {approvals.isPending ? (
        <SkeletonList label="Loading approvals…" rows={4} />
      ) : approvals.isError ? null : items.length === 0 ? (
        <EmptyState
          icon={status === "pending" ? <Inbox className="size-5" /> : <CheckCircle2 className="size-5" />}
          title={status === "pending" ? "Nothing waiting for review" : "No approvals in this state"}
          description="Approval requests appear here when a policy returns require_approval or an API client requests one."
        />
      ) : (
        <ul className="flex flex-col gap-2">
          {items.map((approval) => (
            <li key={approval.id}>
              <ApprovalRow approval={approval} />
            </li>
          ))}
        </ul>
      )}

      {approvals.hasNextPage ? (
        <div>
          <Button
            variant="secondary"
            size="sm"
            onClick={() => void approvals.fetchNextPage()}
            disabled={approvals.isFetchingNextPage}
          >
            {approvals.isFetchingNextPage ? "Loading…" : "Load more"}
          </Button>
        </div>
      ) : null}
    </div>
  );
}
