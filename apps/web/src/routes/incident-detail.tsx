import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useParams } from "@tanstack/react-router";
import { AlertTriangle, Clock, Download, Link2, Plus, Trash2 } from "lucide-react";
import { useEffect, useState } from "react";

import { Badge, type BadgeTone } from "../components/ui/Badge";
import { Button } from "../components/ui/Button";
import { EmptyState } from "../components/ui/EmptyState";
import { Input } from "../components/ui/Input";
import { PageHeader } from "../components/ui/PageHeader";
import { ApiError } from "../lib/api";
import { formatDateTime } from "../lib/format";
import {
  addIncidentComment,
  exportIncidentPacket,
  fetchIncident,
  linkIncidentDecision,
  unlinkIncidentDecision,
  updateIncident,
  type Incident,
  type IncidentEvent,
} from "../lib/incidents";

const SEVERITY_TONE: Record<string, BadgeTone> = {
  low: "info",
  medium: "warning",
  high: "blocked",
  critical: "blocked",
};

const CLOCK_LABELS: Record<string, string> = {
  none: "No regulatory clock",
  general: "15 days — general serious incident (Art. 73(2))",
  death: "10 days — death or serious harm to health (Art. 73(3))",
  widespread: "2 days — widespread infringement or critical infrastructure (Art. 73(4))",
};

function errorMessage(error: unknown): string | null {
  if (!error) {
    return null;
  }
  if (error instanceof ApiError) {
    return error.requestId ? `${error.message} (request ${error.requestId})` : error.message;
  }
  if (error instanceof Error) {
    return error.message;
  }
  return "Unexpected error.";
}

function remainingLabel(deadline: string | null, now: number): string {
  if (deadline === null) {
    return "No deadline (no awareness time or clock disabled).";
  }
  const delta = new Date(deadline).getTime() - now;
  const absolute = Math.abs(delta);
  const days = Math.floor(absolute / 86_400_000);
  const hours = Math.floor((absolute % 86_400_000) / 3_600_000);
  const minutes = Math.floor((absolute % 3_600_000) / 60_000);
  const parts = days > 0 ? `${days}d ${hours}h` : hours > 0 ? `${hours}h ${minutes}m` : `${minutes}m`;
  return delta < 0 ? `Overdue by ${parts}` : `${parts} remaining`;
}

function eventSummary(event: IncidentEvent): string {
  const payload = event.payload;
  if (event.kind === "comment") {
    return String(payload["body"] ?? "");
  }
  if (event.kind === "status_changed" || event.kind === "severity_changed") {
    return `${String(payload["from"])} → ${String(payload["to"])}`;
  }
  if (event.kind === "clock_changed") {
    const deadline = payload["deadline_at"];
    return `clock ${String(payload["clock_kind"])}${
      typeof deadline === "string" ? ` · deadline ${formatDateTime(deadline)}` : ""
    }`;
  }
  if (event.kind === "decision_linked" || event.kind === "decision_unlinked") {
    return String(payload["decision_id"] ?? "");
  }
  if (event.kind === "exported") {
    return String(payload["manifest_hash"] ?? "");
  }
  if (event.kind === "reportable_changed") {
    return `${String(payload["from"])} → ${String(payload["to"])}`;
  }
  if (event.kind === "owner_changed") {
    return `${String(payload["from"] ?? "unassigned")} → ${String(payload["to"] ?? "unassigned")}`;
  }
  if (event.kind === "created") {
    return String(payload["title"] ?? "");
  }
  if (event.kind === "updated") {
    return `fields: ${(payload["fields"] as string[] | undefined)?.join(", ") ?? ""}`;
  }
  return "";
}

function DetailSection({
  title,
  children,
  actions,
}: {
  title: string;
  children: React.ReactNode;
  actions?: React.ReactNode;
}) {
  return (
    <section className="rounded-lg border border-hairline bg-surface p-4 shadow-elev-1">
      <div className="flex items-center justify-between gap-2">
        <h2 className="text-sm font-semibold text-ink">{title}</h2>
        {actions}
      </div>
      <div className="mt-3">{children}</div>
    </section>
  );
}

export function IncidentDetailPage() {
  const { incidentId } = useParams({ from: "/incidents/$incidentId" });
  const queryClient = useQueryClient();
  const [now, setNow] = useState(() => Date.now());
  const [status, setStatus] = useState<string | null>(null);
  const [severity, setSeverity] = useState<string | null>(null);
  const [comment, setComment] = useState("");
  const [decisionId, setDecisionId] = useState("");
  const [exported, setExported] = useState<string | null>(null);

  useEffect(() => {
    const timer = window.setInterval(() => setNow(Date.now()), 30_000);
    return () => window.clearInterval(timer);
  }, []);

  const detail = useQuery({
    queryKey: ["incident", incidentId],
    queryFn: ({ signal }) => fetchIncident(incidentId, signal),
  });
  const incident: Incident | undefined = detail.data;

  function invalidate() {
    void queryClient.invalidateQueries({ queryKey: ["incident", incidentId] });
    void queryClient.invalidateQueries({ queryKey: ["incidents"] });
  }

  const update = useMutation({
    mutationFn: (input: { status?: string; severity?: string }) => updateIncident(incidentId, input),
    onSuccess: invalidate,
  });
  const commentMutation = useMutation({
    mutationFn: (body: string) => addIncidentComment(incidentId, body),
    onSuccess: () => {
      setComment("");
      invalidate();
    },
  });
  const link = useMutation({
    mutationFn: (id: string) => linkIncidentDecision(incidentId, id),
    onSuccess: () => {
      setDecisionId("");
      invalidate();
    },
  });
  const unlink = useMutation({
    mutationFn: (id: string) => unlinkIncidentDecision(incidentId, id),
    onSuccess: invalidate,
  });
  const exportMutation = useMutation({
    mutationFn: () => exportIncidentPacket(incidentId),
    onSuccess: (packet) => {
      const manifest = typeof packet["manifest_hash"] === "string" ? packet["manifest_hash"] : "";
      setExported(manifest);
      const blob = new Blob([JSON.stringify(packet, null, 2)], { type: "application/json" });
      const url = URL.createObjectURL(blob);
      const anchor = document.createElement("a");
      anchor.href = url;
      anchor.download = `incident-${incidentId}.json`;
      anchor.click();
      URL.revokeObjectURL(url);
      invalidate();
    },
  });

  if (detail.isPending) {
    return (
      <p role="status" className="text-sm text-muted">
        Loading incident…
      </p>
    );
  }
  if (detail.isError || incident === undefined) {
    const notFound = detail.error instanceof ApiError && detail.error.status === 404;
    return notFound ? (
      <EmptyState
        icon={<AlertTriangle className="size-5" />}
        title="Incident not found"
        description="It may belong to another organization or the id is wrong."
        action={
          <Link to="/incidents" className="text-sm text-verdict underline underline-offset-2">
            Back to incidents
          </Link>
        }
      />
    ) : (
      <div className="flex items-start gap-2.5 rounded-lg border border-warning/30 bg-warning-bg px-4 py-3 text-sm">
        <AlertTriangle className="mt-0.5 size-4 shrink-0 text-warning" aria-hidden="true" />
        <div>
          <p className="font-medium text-ink">Could not load the incident</p>
          <p className="text-[13px] text-muted">{errorMessage(detail.error) ?? "Unknown error."}</p>
        </div>
      </div>
    );
  }

  const actionError = errorMessage(update.error ?? link.error ?? unlink.error ?? commentMutation.error);

  return (
    <div className="flex flex-col gap-5">
      <PageHeader
        eyebrow="Incident"
        title={incident.title}
        description={incident.description ?? "No description recorded."}
        actions={
          <div className="flex flex-wrap items-center gap-2">
            <Badge tone={SEVERITY_TONE[incident.severity] ?? "neutral"}>{incident.severity}</Badge>
            <Badge tone={incident.status === "closed" ? "neutral" : "warning"}>{incident.status}</Badge>
            {incident.reportable ? <Badge tone="blocked">reportable</Badge> : null}
          </div>
        }
      />

      <Link to="/incidents" className="w-fit text-[13px] text-muted hover:text-ink">
        ← Back to incidents
      </Link>

      <DetailSection
        title="Art. 73 reporting clock"
        actions={
          <Button
            size="sm"
            variant="secondary"
            onClick={() => exportMutation.mutate()}
            disabled={exportMutation.isPending}
          >
            <Download className="size-3.5" aria-hidden="true" />
            {exportMutation.isPending ? "Exporting…" : "Export packet"}
          </Button>
        }
      >
        <div className="flex flex-col gap-1 text-[13px]">
          <p className="flex items-center gap-2 text-ink">
            <Clock className="size-4 text-muted" aria-hidden="true" />
            <span className="font-medium">{remainingLabel(incident.deadline_at, now)}</span>
          </p>
          <p className="text-muted">{CLOCK_LABELS[incident.clock_kind] ?? incident.clock_kind}</p>
          <p className="text-muted">
            Awareness: {incident.awareness_at === null ? "not recorded" : formatDateTime(incident.awareness_at)}
            {" · "}Deadline (local): {formatDateTime(incident.deadline_at)}
            {incident.deadline_at !== null ? ` · UTC ${incident.deadline_at}` : ""}
          </p>
          <p className="text-xs text-muted">
            Planning aid only: reportability and the applicable clock are the operator's legal decision.
          </p>
          {exported !== null ? (
            <p className="text-xs text-muted">Last exported packet: {exported}</p>
          ) : null}
        </div>
      </DetailSection>

      <div className="grid gap-4 lg:grid-cols-2">
        <DetailSection title="Status and severity">
          <div className="flex flex-wrap items-end gap-2">
            <label className="flex flex-col gap-1 text-xs text-muted">
              Status
              <select
                className="h-9 rounded-md border border-hairline bg-surface px-2 text-sm text-ink"
                value={status ?? incident.status}
                onChange={(event) => setStatus(event.target.value)}
              >
                {["open", "investigating", "mitigated", "reported", "closed"].map((value) => (
                  <option key={value} value={value}>
                    {value}
                  </option>
                ))}
              </select>
            </label>
            <label className="flex flex-col gap-1 text-xs text-muted">
              Severity
              <select
                className="h-9 rounded-md border border-hairline bg-surface px-2 text-sm text-ink"
                value={severity ?? incident.severity}
                onChange={(event) => setSeverity(event.target.value)}
              >
                {["low", "medium", "high", "critical"].map((value) => (
                  <option key={value} value={value}>
                    {value}
                  </option>
                ))}
              </select>
            </label>
            <Button
              size="sm"
              onClick={() =>
                update.mutate({
                  status: status ?? incident.status,
                  severity: severity ?? incident.severity,
                })
              }
              disabled={update.isPending}
            >
              Save
            </Button>
          </div>
        </DetailSection>

        <DetailSection title="Link a decision">
          <div className="flex flex-wrap items-end gap-2">
            <Input
              label="Decision id"
              placeholder="dec_…"
              value={decisionId}
              onChange={(event) => setDecisionId(event.target.value)}
            />
            <Button
              size="sm"
              onClick={() => link.mutate(decisionId.trim())}
              disabled={link.isPending || decisionId.trim() === ""}
            >
              <Link2 className="size-3.5" aria-hidden="true" /> Link
            </Button>
          </div>
          {incident.links.length === 0 ? (
            <p className="mt-2 text-[13px] text-muted">No decisions linked.</p>
          ) : (
            <ul className="mt-2 flex flex-col gap-1.5">
              {incident.links.map((row) => (
                <li key={row.id} className="flex items-center justify-between gap-2 text-[13px]">
                  <Link
                    to="/decisions/$decisionId"
                    params={{ decisionId: row.decision_id }}
                    search={{ tab: "overview" }}
                    className="font-mono text-xs break-all text-verdict underline underline-offset-2"
                  >
                    {row.decision_id}
                  </Link>
                  <Button
                    size="sm"
                    variant="ghost"
                    onClick={() => unlink.mutate(row.decision_id)}
                    aria-label={`Unlink ${row.decision_id}`}
                  >
                    <Trash2 className="size-3.5" aria-hidden="true" />
                  </Button>
                </li>
              ))}
            </ul>
          )}
        </DetailSection>
      </div>

      {actionError !== null ? (
        <p role="alert" className="rounded-md border border-blocked/30 bg-blocked-bg px-3 py-2 text-[13px] font-medium text-blocked">
          {actionError}
        </p>
      ) : null}

      <DetailSection title="Timeline">
        <form
          className="flex flex-col gap-2"
          onSubmit={(event) => {
            event.preventDefault();
            if (comment.trim() !== "") {
              commentMutation.mutate(comment.trim());
            }
          }}
        >
          <label htmlFor="incident-comment" className="text-[13px] font-medium text-ink">
            Add a comment
          </label>
          <textarea
            id="incident-comment"
            value={comment}
            onChange={(event) => setComment(event.target.value)}
            rows={2}
            className="w-full rounded-md border border-hairline bg-raised px-3 py-2 text-sm text-ink"
          />
          <div>
            <Button
              type="submit"
              size="sm"
              variant="secondary"
              disabled={commentMutation.isPending || comment.trim() === ""}
            >
              <Plus className="size-3.5" aria-hidden="true" /> Add comment
            </Button>
          </div>
        </form>

        <ol className="mt-4 flex flex-col gap-3">
          {incident.events.map((event) => (
            <li key={event.id} className="border-l-2 border-hairline pl-3">
              <div className="flex flex-wrap items-center gap-2 text-[13px]">
                <span className="font-medium text-ink">{event.kind}</span>
                <span className="text-xs text-muted">
                  {event.actor_type}:{event.actor_id ?? "—"} · {formatDateTime(event.created_at)}
                </span>
                {event.ledger_event_id !== null ? (
                  <span className="font-mono text-xs text-muted">{event.ledger_event_id}</span>
                ) : null}
              </div>
              {eventSummary(event) !== "" ? (
                <p className="mt-0.5 text-[13px] break-words text-muted">{eventSummary(event)}</p>
              ) : null}
            </li>
          ))}
        </ol>
      </DetailSection>
    </div>
  );
}
