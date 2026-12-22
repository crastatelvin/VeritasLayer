import { useInfiniteQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { Link, useNavigate } from "@tanstack/react-router";
import { AlertTriangle, ChevronRight, Plus } from "lucide-react";
import { useState } from "react";

import { Badge, type BadgeTone } from "../components/ui/Badge";
import { Button } from "../components/ui/Button";
import { EmptyState } from "../components/ui/EmptyState";
import { Input } from "../components/ui/Input";
import { PageHeader } from "../components/ui/PageHeader";
import { ApiError } from "../lib/api";
import { formatRelative } from "../lib/format";
import { createIncident, fetchIncidents, type Incident } from "../lib/incidents";

const SEVERITY_TONE: Record<string, BadgeTone> = {
  low: "info",
  medium: "warning",
  high: "blocked",
  critical: "blocked",
};

const STATUS_TONE: Record<string, BadgeTone> = {
  open: "warning",
  investigating: "info",
  mitigated: "inferred",
  reported: "verified",
  closed: "neutral",
};

function IncidentRow({ incident }: { incident: Incident }) {
  return (
    <Link
      to="/incidents/$incidentId"
      params={{ incidentId: incident.id }}
      className="vl-transition flex items-center justify-between gap-3 rounded-md border border-hairline bg-surface px-4 py-3 hover:border-hairline-strong hover:bg-raised"
    >
      <div className="min-w-0">
        <div className="flex flex-wrap items-center gap-2">
          <span className="truncate text-sm font-medium text-ink">{incident.title}</span>
          <Badge tone={SEVERITY_TONE[incident.severity] ?? "neutral"}>{incident.severity}</Badge>
          <Badge tone={STATUS_TONE[incident.status] ?? "neutral"}>{incident.status}</Badge>
          {incident.reportable ? <Badge tone="blocked">reportable</Badge> : null}
        </div>
        <p className="mt-1 line-clamp-1 text-[13px] text-muted">
          {incident.description ?? "No description."}
        </p>
        {incident.deadline_at !== null ? (
          <p className="mt-1 text-xs text-muted">
            Art. 73 deadline {new Date(incident.deadline_at).toLocaleString()} ·{" "}
            {incident.clock_kind} clock
          </p>
        ) : null}
      </div>
      <div className="flex shrink-0 items-center gap-2 text-xs text-muted">
        <span title={incident.created_at}>{formatRelative(incident.created_at)}</span>
        <ChevronRight className="size-4" aria-hidden="true" />
      </div>
    </Link>
  );
}

export function IncidentsPage() {
  const queryClient = useQueryClient();
  const navigate = useNavigate();
  const [status, setStatus] = useState("");
  const [composerOpen, setComposerOpen] = useState(false);
  const [title, setTitle] = useState("");
  const [severity, setSeverity] = useState<"low" | "medium" | "high" | "critical">("medium");
  const [awareness, setAwareness] = useState("");
  const [reportable, setReportable] = useState(false);

  const incidents = useInfiniteQuery({
    queryKey: ["incidents", status],
    queryFn: ({ pageParam, signal }) =>
      fetchIncidents({ status: status === "" ? undefined : status }, pageParam, signal),
    initialPageParam: null as string | null,
    getNextPageParam: (lastPage) => lastPage.next_cursor,
  });
  const items = incidents.data?.pages.flatMap((page) => page.items) ?? [];

  const create = useMutation({
    mutationFn: () =>
      createIncident({
        title: title.trim(),
        severity,
        reportable,
        awareness_at: awareness === "" ? undefined : awareness,
      }),
    onSuccess: async (incident) => {
      setTitle("");
      setAwareness("");
      setComposerOpen(false);
      await queryClient.invalidateQueries({ queryKey: ["incidents"] });
      await navigate({ to: "/incidents/$incidentId", params: { incidentId: incident.id } });
    },
  });
  const createError =
    create.error instanceof ApiError || create.error instanceof Error
      ? create.error.message
      : create.error
        ? "Unexpected error."
        : null;

  return (
    <div className="flex flex-col gap-5">
      <PageHeader
        eyebrow="Governance"
        title="Incidents"
        description="Register AI failures and near misses, link affected decisions and track EU AI Act Art. 73 reporting deadlines. Deadlines are planning aids, not legal advice."
        actions={
          <Button
            variant={composerOpen ? "secondary" : "primary"}
            onClick={() => setComposerOpen((open) => !open)}
            aria-expanded={composerOpen}
            aria-controls="incident-composer"
          >
            <Plus className="size-4" aria-hidden="true" />
            {composerOpen ? "Close composer" : "New incident"}
          </Button>
        }
      />

      {composerOpen ? (
        <section
          id="incident-composer"
          aria-label="Register an incident"
          className="rounded-lg border border-hairline bg-surface p-4 shadow-elev-1"
        >
          <div className="grid gap-3 sm:grid-cols-2">
            <Input
              label="Title"
              value={title}
              maxLength={200}
              onChange={(event) => setTitle(event.target.value)}
            />
            <label className="flex flex-col gap-1.5 text-[13px] font-medium text-ink">
              Severity
              <select
                className="h-9 rounded-md border border-hairline bg-surface px-2 text-sm text-ink"
                value={severity}
                onChange={(event) =>
                  setSeverity(event.target.value as "low" | "medium" | "high" | "critical")
                }
              >
                <option value="low">low</option>
                <option value="medium">medium</option>
                <option value="high">high</option>
                <option value="critical">critical</option>
              </select>
            </label>
            <Input
              label="Awareness time"
              type="datetime-local"
              hint="When the organization became aware. Sets the Art. 73 deadline."
              value={awareness}
              onChange={(event) => setAwareness(event.target.value)}
            />
            <label className="mt-6 flex items-center gap-2 text-[13px] text-ink">
              <input
                type="checkbox"
                checked={reportable}
                onChange={(event) => setReportable(event.target.checked)}
              />
              Reportable under Art. 73
            </label>
          </div>
          {createError !== null ? (
            <p role="alert" className="mt-2 text-[13px] font-medium text-blocked">
              {createError}
            </p>
          ) : null}
          <div className="mt-3">
            <Button
              onClick={() => create.mutate()}
              disabled={create.isPending || title.trim() === ""}
            >
              {create.isPending ? "Registering…" : "Register incident"}
            </Button>
          </div>
        </section>
      ) : null}

      <label className="flex w-fit flex-col gap-1 text-xs text-muted">
        Status
        <select
          className="h-9 rounded-md border border-hairline bg-surface px-2 text-sm text-ink"
          value={status}
          onChange={(event) => setStatus(event.target.value)}
        >
          <option value="">All</option>
          <option value="open">Open</option>
          <option value="investigating">Investigating</option>
          <option value="mitigated">Mitigated</option>
          <option value="reported">Reported</option>
          <option value="closed">Closed</option>
        </select>
      </label>

      {incidents.isError ? (
        <div className="flex items-start gap-2.5 rounded-lg border border-warning/30 bg-warning-bg px-4 py-3 text-sm">
          <AlertTriangle className="mt-0.5 size-4 shrink-0 text-warning" aria-hidden="true" />
          <p className="font-medium text-ink">Could not load incidents</p>
        </div>
      ) : null}

      {incidents.isPending ? (
        <p role="status" className="text-sm text-muted">
          Loading incidents…
        </p>
      ) : items.length === 0 ? (
        <EmptyState
          icon={<AlertTriangle className="size-5" />}
          title="No incidents registered"
          description="Register an incident when an AI system misbehaves, to keep the evidence and the regulatory clock together."
        />
      ) : (
        <ul className="flex flex-col gap-2">
          {items.map((incident) => (
            <li key={incident.id}>
              <IncidentRow incident={incident} />
            </li>
          ))}
        </ul>
      )}

      {incidents.hasNextPage ? (
        <div>
          <Button
            variant="secondary"
            size="sm"
            onClick={() => void incidents.fetchNextPage()}
            disabled={incidents.isFetchingNextPage}
          >
            {incidents.isFetchingNextPage ? "Loading…" : "Load more"}
          </Button>
        </div>
      ) : null}
    </div>
  );
}
