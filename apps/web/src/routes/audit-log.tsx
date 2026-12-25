import { useInfiniteQuery, useQuery } from "@tanstack/react-query";
import { FileClock, X } from "lucide-react";
import { useState } from "react";

import { Badge } from "../components/ui/Badge";
import { Button } from "../components/ui/Button";
import { EmptyState } from "../components/ui/EmptyState";
import { ErrorState } from "../components/ui/ErrorState";
import { Input } from "../components/ui/Input";
import { PageHeader } from "../components/ui/PageHeader";
import { SkeletonList, SkeletonTable } from "../components/ui/Skeleton";
import { fetchAuditEvent, fetchAuditLog } from "../lib/audit";
import { formatDateTime, prettyJson } from "../lib/format";

function actorLabel(actor: Record<string, unknown> | null): string {
  if (actor === null) {
    return "—";
  }
  const type = typeof actor["type"] === "string" ? actor["type"] : "actor";
  const id = typeof actor["id"] === "string" ? actor["id"] : "";
  return id === "" ? type : `${type}:${id}`;
}

export function AuditLogPage() {
  const [stream, setStream] = useState<"" | "access" | "governance">("");
  const [eventTypeDraft, setEventTypeDraft] = useState("");
  const [eventType, setEventType] = useState("");
  const [selected, setSelected] = useState<string | null>(null);

  const events = useInfiniteQuery({
    queryKey: ["audit-log", stream, eventType],
    queryFn: ({ pageParam, signal }) =>
      fetchAuditLog(
        {
          streamId: stream === "" ? undefined : stream,
          eventType: eventType === "" ? undefined : eventType,
        },
        pageParam,
        signal,
      ),
    initialPageParam: null as string | null,
    getNextPageParam: (lastPage) => lastPage.next_cursor,
  });
  const items = events.data?.pages.flatMap((page) => page.items) ?? [];

  const detail = useQuery({
    queryKey: ["audit-event", selected],
    queryFn: ({ signal }) => fetchAuditEvent(selected ?? "", signal),
    enabled: selected !== null,
  });

  return (
    <div className="flex flex-col gap-5">
      <PageHeader
        eyebrow="Trust"
        title="Audit log"
        description="Access and governance events for this organization, chained in the ledger's access stream. Viewing this log and its details is itself recorded as an access event."
      />

      <form
        className="flex flex-wrap items-end gap-3 rounded-lg border border-hairline bg-surface p-4 shadow-elev-1"
        onSubmit={(event) => {
          event.preventDefault();
          setEventType(eventTypeDraft.trim());
        }}
      >
        <label className="flex flex-col gap-1.5 text-[13px] font-medium text-ink">
          Stream
          <select
            className="h-9 rounded-md border border-hairline bg-surface px-2 text-sm text-ink"
            value={stream}
            onChange={(event) => setStream(event.target.value as "" | "access" | "governance")}
          >
            <option value="">All</option>
            <option value="access">access</option>
            <option value="governance">governance</option>
          </select>
        </label>
        <Input
          label="Event type (optional)"
          value={eventTypeDraft}
          placeholder="access.logged"
          onChange={(event) => setEventTypeDraft(event.target.value)}
        />
        <Button type="submit" variant="secondary">
          Apply filters
        </Button>
      </form>

      {events.isError ? (
        <ErrorState
          title="Could not load the audit log"
          error={events.error}
          onRetry={() => void events.refetch()}
        />
      ) : events.isPending ? (
        <SkeletonTable label="Loading audit events…" rows={5} />
      ) : items.length === 0 ? (
        <EmptyState
          icon={<FileClock className="size-5" />}
          title="No audit events"
          description="Privileged actions such as logins, exports, key operations and policy activation appear here."
        />
      ) : (
        <div role="region" aria-label="Audit events" tabIndex={0} className="vl-scrollbar overflow-x-auto rounded-lg border border-hairline bg-surface shadow-elev-1">
          <table className="w-full text-left text-[13px]">
            <caption className="sr-only">Access and governance events</caption>
            <thead className="border-b border-hairline text-xs text-muted">
              <tr>
                <th scope="col" className="px-3 py-2 font-medium">
                  Time
                </th>
                <th scope="col" className="px-3 py-2 font-medium">
                  Stream
                </th>
                <th scope="col" className="px-3 py-2 font-medium">
                  Event type
                </th>
                <th scope="col" className="px-3 py-2 font-medium">
                  Actor
                </th>
                <th scope="col" className="px-3 py-2 text-right font-medium">
                  <span className="sr-only">Actions</span>
                </th>
              </tr>
            </thead>
            <tbody>
              {items.map((item) => (
                <tr key={item.event_id} className="border-b border-hairline last:border-b-0">
                  <td className="px-3 py-2 text-xs text-muted" title={item.occurred_at}>
                    {formatDateTime(item.occurred_at)}
                  </td>
                  <td className="px-3 py-2">
                    <Badge tone={item.stream_id === "access" ? "info" : "inferred"}>
                      {item.stream_id}
                    </Badge>
                  </td>
                  <td className="px-3 py-2 font-mono text-xs text-ink">{item.event_type}</td>
                  <td className="px-3 py-2 font-mono text-xs text-muted">
                    {actorLabel(item.actor)}
                  </td>
                  <td className="px-3 py-2 text-right">
                    <Button
                      variant="secondary"
                      size="sm"
                      onClick={() => setSelected(item.event_id)}
                      aria-expanded={selected === item.event_id}
                    >
                      View
                    </Button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {events.hasNextPage ? (
        <div>
          <Button
            variant="secondary"
            size="sm"
            onClick={() => void events.fetchNextPage()}
            disabled={events.isFetchingNextPage}
          >
            {events.isFetchingNextPage ? "Loading…" : "Load more"}
          </Button>
        </div>
      ) : null}

      {selected !== null ? (
        <section
          aria-label="Audit event detail"
          className="rounded-lg border border-hairline bg-surface p-4 shadow-elev-1"
        >
          <div className="flex items-start justify-between gap-3">
            <h2 className="text-sm font-semibold text-ink">Event detail</h2>
            <Button variant="ghost" size="sm" onClick={() => setSelected(null)}>
              <X className="size-3.5" aria-hidden="true" />
              Close
            </Button>
          </div>
          {detail.isPending ? (
            <div className="mt-3">
              <SkeletonList label="Loading event…" rows={2} />
            </div>
          ) : detail.isError ? (
            <ErrorState
              className="mt-3"
              compact
              title="Could not load this event"
              error={detail.error}
              onRetry={() => void detail.refetch()}
            />
          ) : detail.data !== undefined ? (
            <div className="mt-3 flex flex-col gap-3">
              <dl className="grid gap-x-6 gap-y-1 text-[13px] sm:grid-cols-2">
                {(
                  [
                    ["Event ID", detail.data.event_id],
                    ["Event type", detail.data.event_type],
                    ["Stream / seq", `${detail.data.stream_id} #${detail.data.seq}`],
                    ["Occurred", formatDateTime(detail.data.occurred_at)],
                    ["Actor", actorLabel(detail.data.actor)],
                    ["Project", detail.data.project_id],
                  ] as Array<[string, string]>
                ).map(([label, value]) => (
                  <div key={label} className="flex gap-2">
                    <dt className="w-28 shrink-0 text-muted">{label}</dt>
                    <dd className="break-all font-mono text-xs text-ink">{value}</dd>
                  </div>
                ))}
              </dl>
              <div>
                <h3 className="text-xs font-semibold text-ink">Inline payload</h3>
                <pre className="mt-1 max-h-80 overflow-auto rounded-md border border-hairline bg-raised px-3 py-2 font-mono text-xs text-ink">
                  {prettyJson(detail.data.envelope["payload_inline"] ?? {})}
                </pre>
              </div>
              <div>
                <h3 className="text-xs font-semibold text-ink">Chain</h3>
                <p className="mt-1 break-all font-mono text-xs text-muted">
                  prev {detail.data.prev_hash}
                </p>
                <p className="break-all font-mono text-xs text-muted">
                  hash {detail.data.event_hash}
                </p>
              </div>
            </div>
          ) : null}
        </section>
      ) : null}
    </div>
  );
}
