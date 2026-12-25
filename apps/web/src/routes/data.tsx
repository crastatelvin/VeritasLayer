import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  AlertTriangle,
  CheckCircle2,
  Database,
  Download,
  Eraser,
  FileSearch,
  Lock,
  Plus,
  ShieldOff,
  XCircle,
} from "lucide-react";
import { useState } from "react";

import { Badge, type BadgeTone } from "../components/ui/Badge";
import { Button } from "../components/ui/Button";
import { EmptyState } from "../components/ui/EmptyState";
import { ErrorState } from "../components/ui/ErrorState";
import { Input } from "../components/ui/Input";
import { PageHeader } from "../components/ui/PageHeader";
import { SkeletonList, SkeletonTable } from "../components/ui/Skeleton";
import { ApiError } from "../lib/api";
import {
  approveDsar,
  createDsar,
  createLegalHold,
  downloadDsarBundle,
  executeDsar,
  fetchDsarList,
  fetchLegalHolds,
  fetchRetentionPolicies,
  previewRetentionPolicy,
  rejectDsar,
  releaseLegalHold,
  saveRetentionPolicy,
  type Dsar,
  type DsarCreateInput,
  type LegalHold,
  type LegalHoldInput,
  type RetentionPolicyInput,
  type RetentionPreview,
} from "../lib/data";
import { formatDateTime, formatRelative } from "../lib/format";
import { sessionQueryOptions } from "../lib/session";

const OWNER_ADMIN = new Set(["owner", "admin"]);
const LIFECYCLE_WRITE = new Set(["owner", "admin", "compliance_officer"]);
const DSAR_EXECUTE = new Set(["owner", "admin", "compliance_officer"]);

const DSAR_STATUS_TONE: Record<string, BadgeTone> = {
  received: "info",
  verifying: "info",
  approved: "verified",
  rejected: "blocked",
  executing: "warning",
  completed: "verified",
  partially_completed: "warning",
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

function toIso(value: string): string | undefined {
  if (value === "") {
    return undefined;
  }
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? undefined : date.toISOString();
}

function daysLabel(value: number): string {
  return `${value} day${value === 1 ? "" : "s"}`;
}

function StatusBadge({ status }: { status: string }) {
  return <Badge tone={DSAR_STATUS_TONE[status] ?? "neutral"}>{status.replaceAll("_", " ")}</Badge>;
}

function HoldScope({ hold }: { hold: LegalHold }) {
  const entries: Array<[string, string | null | undefined]> = [
    ["agent", hold.scope.agent],
    ["subject hash", hold.scope.subject_ref_hash],
    ["decision", hold.scope.decision_id],
    ["from", hold.scope.from_time],
    ["to", hold.scope.to_time],
  ];
  const shown = entries.filter((entry): entry is [string, string] => Boolean(entry[1]));
  if (shown.length === 0) {
    return <span className="text-xs text-muted">Whole project</span>;
  }
  return (
    <span className="flex flex-wrap gap-x-3 gap-y-1 text-xs text-muted">
      {shown.map(([label, value]) => (
        <span key={label}>
          {label}: <span className="font-mono text-ink">{value}</span>
        </span>
      ))}
    </span>
  );
}

function PreviewPanel({ preview }: { preview: RetentionPreview }) {
  return (
    <div
      aria-live="polite"
      className="mt-3 rounded-md border border-hairline bg-raised px-3 py-2 text-[13px]"
    >
      <p className="text-ink">
        Effective now: <strong>{daysLabel(preview.resolved_days)}</strong> · keep until{" "}
        <strong>{formatDateTime(preview.retention_until)}</strong>
      </p>
      <p className="mt-0.5 text-xs text-muted">
        Requested {daysLabel(preview.requested_days)} (until{" "}
        {formatDateTime(preview.requested_retention_until)}) · effective from{" "}
        {formatDateTime(preview.effective_from)}
      </p>
      {preview.below_floor ? (
        <p className="mt-1.5 flex items-start gap-1.5 font-medium text-warning-strong">
          <AlertTriangle className="mt-0.5 size-3.5 shrink-0" aria-hidden="true" />
          {preview.warning ??
            `Below the ${daysLabel(preview.floor_days ?? 0)} EU AI Act high-risk floor; ${daysLabel(
              preview.resolved_days,
            )} applies instead.`}
        </p>
      ) : (
        <p className="mt-1 flex items-center gap-1.5 text-verified">
          <CheckCircle2 className="size-3.5" aria-hidden="true" />
          {preview.floor_applies
            ? `Meets the ${daysLabel(preview.floor_days ?? 0)} EU high-risk floor.`
            : "No floor applies to this scope."}
        </p>
      )}
    </div>
  );
}

function ErasureResult({ dsar }: { dsar: Dsar }) {
  const result = dsar.result;
  const verify = result.verify_after_erasure;
  return (
    <div className="flex flex-col gap-3 text-[13px]">
      <div className="flex flex-wrap gap-2">
        <Badge tone="neutral">{result.destroyed_count ?? 0} key(s) destroyed</Badge>
        <Badge tone="neutral">{result.tombstones?.length ?? 0} tombstone(s)</Badge>
        {result.held_items && result.held_items.length > 0 ? (
          <Badge tone="warning">{result.held_items.length} held item(s)</Badge>
        ) : null}
        {verify?.ok ? (
          <Badge tone="verified" icon={<CheckCircle2 className="size-3" />}>
            Verify after erasure passed
          </Badge>
        ) : (
          <Badge tone="blocked" icon={<XCircle className="size-3" />}>
            Verify after erasure failed
          </Badge>
        )}
      </div>
      {verify !== undefined && verify !== null ? (
        <p className="text-xs text-muted">
          {verify.destroyed_keys_checked ?? 0} destroyed key(s) checked,{" "}
          {verify.destroyed_keys_unreadable ? "all unreadable" : "some still readable"}.{" "}
          {verify.checked_at ? `Checked ${formatDateTime(verify.checked_at)}.` : ""}
        </p>
      ) : null}
      {verify?.errors && verify.errors.length > 0 ? (
        <ul className="list-disc pl-4 text-xs text-blocked">
          {verify.errors.map((error) => (
            <li key={error}>{error}</li>
          ))}
        </ul>
      ) : null}
      {result.destroyed_keys && result.destroyed_keys.length > 0 ? (
        <div>
          <h4 className="text-xs font-semibold text-ink">Destroyed keys</h4>
          <ul className="mt-1 flex flex-col gap-1">
            {result.destroyed_keys.map((item) => (
              <li key={item.key_id} className="font-mono text-xs text-muted">
                {item.event_id} · seq {item.seq} · key {item.key_id} · {item.stream_id}
              </li>
            ))}
          </ul>
        </div>
      ) : null}
      {result.held_items && result.held_items.length > 0 ? (
        <div>
          <h4 className="text-xs font-semibold text-ink">Items kept under legal hold</h4>
          <ul className="mt-1 flex flex-col gap-1">
            {result.held_items.map((item) => (
              <li key={item.event_id} className="text-xs text-muted">
                <span className="font-mono text-ink">{item.event_id}</span> · seq {item.seq} ·{" "}
                {item.hold_reason} (hold {item.hold_id})
              </li>
            ))}
          </ul>
        </div>
      ) : null}
    </div>
  );
}

function AccessResult({ dsar }: { dsar: Dsar }) {
  const result = dsar.result;
  return (
    <div className="flex flex-col gap-2 text-[13px]">
      <div className="flex flex-wrap gap-2">
        <Badge tone="neutral">{result.event_count ?? 0} event(s)</Badge>
        <Badge tone="neutral">{result.payload_count ?? 0} payload(s)</Badge>
        {result.verified ? (
          <Badge tone="verified" icon={<CheckCircle2 className="size-3" />}>
            Chain verified
          </Badge>
        ) : (
          <Badge tone="blocked" icon={<XCircle className="size-3" />}>
            Chain check failed
          </Badge>
        )}
        {result.unavailable_event_ids && result.unavailable_event_ids.length > 0 ? (
          <Badge tone="warning">{result.unavailable_event_ids.length} unavailable</Badge>
        ) : null}
      </div>
      {result.bundle_sha256 ? (
        <p className="break-all font-mono text-xs text-muted">{result.bundle_sha256}</p>
      ) : null}
      {result.unavailable_event_ids && result.unavailable_event_ids.length > 0 ? (
        <p className="text-xs text-muted">
          Payload unavailable for: {result.unavailable_event_ids.join(", ")} (destroyed key or
          missing object).
        </p>
      ) : null}
      <div>
        <Button
          variant="secondary"
          size="sm"
          onClick={() =>
            void downloadDsarBundle(dsar.id, `veritas-dsar-${dsar.id}-access-bundle.zip`)
          }
        >
          <Download className="size-3.5" aria-hidden="true" />
          Download access bundle
        </Button>
      </div>
    </div>
  );
}

export function DataPage() {
  const queryClient = useQueryClient();
  const session = useQuery(sessionQueryOptions());
  const role = session.data?.org.role ?? null;
  const scopes = session.data?.scopes ?? [];
  const apiKey = session.data?.auth === "api_key";
  const canWrite = apiKey
    ? scopes.includes("write")
    : role !== null && LIFECYCLE_WRITE.has(role);
  const canAdmin = apiKey ? false : role !== null && OWNER_ADMIN.has(role);
  const canExecute = apiKey
    ? scopes.includes("write") && scopes.includes("payload:reveal")
    : role !== null && DSAR_EXECUTE.has(role);

  // --- Retention ---
  const retention = useQuery({
    queryKey: ["retention-policies"],
    queryFn: ({ signal }) => fetchRetentionPolicies(signal),
  });
  const projects = retention.data?.projects ?? [];
  const agents = retention.data?.agents ?? [];
  const [retentionProject, setRetentionProject] = useState("");
  const [retentionAgent, setRetentionAgent] = useState("");
  const [retentionClass, setRetentionClass] = useState("default");
  const [retentionDays, setRetentionDays] = useState("365");
  const [retentionBasis, setRetentionBasis] = useState("");
  const [preview, setPreview] = useState<RetentionPreview | null>(null);

  const selectedProject = retentionProject === "" ? undefined : retentionProject;
  const projectAgents = agents.filter((agent) => agent.project_id === selectedProject);

  function retentionInput(): RetentionPolicyInput {
    return {
      project_id: selectedProject,
      agent_id: retentionAgent === "" ? undefined : retentionAgent,
      data_class: retentionClass.trim() || "default",
      retention_days: Number(retentionDays),
      legal_basis: retentionBasis.trim() === "" ? undefined : retentionBasis.trim(),
    };
  }

  const previewMutation = useMutation({
    mutationFn: (input: RetentionPolicyInput) => previewRetentionPolicy(input),
    onSuccess: setPreview,
  });
  const saveMutation = useMutation({
    mutationFn: (input: RetentionPolicyInput) => saveRetentionPolicy(input),
    onSuccess: async () => {
      setPreview(null);
      await queryClient.invalidateQueries({ queryKey: ["retention-policies"] });
    },
  });

  // --- Legal holds ---
  const [holdFilter, setHoldFilter] = useState<"active" | "all">("active");
  const holds = useQuery({
    queryKey: ["legal-holds", holdFilter],
    queryFn: ({ signal }) =>
      fetchLegalHolds(holdFilter === "active" ? true : undefined, signal),
  });
  const [holdProject, setHoldProject] = useState("");
  const [holdReason, setHoldReason] = useState("");
  const [holdAgent, setHoldAgent] = useState("");
  const [holdSubject, setHoldSubject] = useState("");
  const [holdDecision, setHoldDecision] = useState("");
  const [holdFrom, setHoldFrom] = useState("");
  const [holdTo, setHoldTo] = useState("");

  const holdProjectId = holdProject !== "" ? holdProject : (projects[0]?.id ?? "");
  const createHoldMutation = useMutation({
    mutationFn: (input: LegalHoldInput) => createLegalHold(input),
    onSuccess: async () => {
      setHoldReason("");
      setHoldSubject("");
      setHoldDecision("");
      await queryClient.invalidateQueries({ queryKey: ["legal-holds"] });
    },
  });
  const releaseMutation = useMutation({
    mutationFn: (id: string) => releaseLegalHold(id),
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: ["legal-holds"] });
    },
  });

  // --- DSAR ---
  const dsars = useQuery({
    queryKey: ["dsar"],
    queryFn: ({ signal }) => fetchDsarList(signal),
  });
  const [dsarKind, setDsarKind] = useState<"access" | "erasure">("access");
  const [dsarSubject, setDsarSubject] = useState("");
  const [dsarDisplay, setDsarDisplay] = useState("");
  const [dsarBasis, setDsarBasis] = useState("");
  const [selectedDsar, setSelectedDsar] = useState<string | null>(null);
  const [rejectReason, setRejectReason] = useState("");

  const createDsarMutation = useMutation({
    mutationFn: (input: DsarCreateInput) => createDsar(input),
    onSuccess: async (created) => {
      setDsarSubject("");
      setDsarDisplay("");
      setSelectedDsar(created.id);
      await queryClient.invalidateQueries({ queryKey: ["dsar"] });
    },
  });
  const approveMutation = useMutation({
    mutationFn: (input: { id: string; legalBasis?: string | undefined }) =>
      approveDsar(input.id, input.legalBasis),
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: ["dsar"] });
    },
  });
  const rejectMutation = useMutation({
    mutationFn: (input: { id: string; reason: string }) => rejectDsar(input.id, input.reason),
    onSuccess: async () => {
      setRejectReason("");
      await queryClient.invalidateQueries({ queryKey: ["dsar"] });
    },
  });
  const executeMutation = useMutation({
    mutationFn: (id: string) => executeDsar(id),
    onSuccess: async (executed) => {
      setSelectedDsar(executed.id);
      await queryClient.invalidateQueries({ queryKey: ["dsar"] });
    },
  });

  const dsarItems = dsars.data?.items ?? [];

  const retentionError = errorMessage(
    previewMutation.error ?? saveMutation.error ?? retention.error,
  );
  const holdError = errorMessage(createHoldMutation.error ?? releaseMutation.error ?? holds.error);
  const dsarError = errorMessage(
    createDsarMutation.error ??
      approveMutation.error ??
      rejectMutation.error ??
      executeMutation.error ??
      dsars.error,
  );

  return (
    <div className="flex flex-col gap-6">
      <PageHeader
        eyebrow="Governance"
        title="Data lifecycle"
        description="Retention rules, legal holds and data subject requests. Expiry and erasure destroy encryption keys (crypto-shredding) and append verifiable tombstones; the ciphertext and hash chain stay intact."
      />

      {/* ------------------------------------------------ Retention */}
      <section aria-labelledby="retention-heading" className="flex flex-col gap-3">
        <div className="flex items-center gap-2">
          <Database className="size-5 text-verdict" aria-hidden="true" />
          <h2 id="retention-heading" className="text-lg font-semibold text-ink">
            Retention
          </h2>
        </div>
        <p className="max-w-3xl text-sm text-muted">
          Per-event retention is resolved at ingest from the most specific rule: agent + data
          class, then project + data class, then the organization plan default. An EU AI Act
          high-risk floor of 180 days applies when the framework pack is enabled.
        </p>

        {retention.isError ? (
          <ErrorState
            title="Could not load retention policies"
            error={retention.error}
            onRetry={() => void retention.refetch()}
          />
        ) : retention.isPending ? (
          <SkeletonTable label="Loading retention policies…" rows={4} />
        ) : (
          <>
            <div role="region" aria-label="Retention configuration by project" tabIndex={0} className="vl-scrollbar overflow-x-auto rounded-lg border border-hairline bg-surface shadow-elev-1">
              <table className="w-full text-left text-[13px]">
                <caption className="sr-only">Projects and their retention configuration</caption>
                <thead className="border-b border-hairline text-xs text-muted">
                  <tr>
                    <th scope="col" className="px-3 py-2 font-medium">
                      Project
                    </th>
                    <th scope="col" className="px-3 py-2 font-medium">
                      Plan
                    </th>
                    <th scope="col" className="px-3 py-2 font-medium">
                      Project days
                    </th>
                    <th scope="col" className="px-3 py-2 font-medium">
                      Plan default
                    </th>
                    <th scope="col" className="px-3 py-2 font-medium">
                      EU floor
                    </th>
                  </tr>
                </thead>
                <tbody>
                  {projects.map((project) => (
                    <tr key={project.id} className="border-b border-hairline last:border-b-0">
                      <td className="px-3 py-2 text-ink">{project.name}</td>
                      <td className="px-3 py-2 text-muted">{project.plan}</td>
                      <td className="px-3 py-2 tabular-nums text-ink">
                        {daysLabel(project.retention_days)}
                      </td>
                      <td className="px-3 py-2 tabular-nums text-muted">
                        {daysLabel(project.default_days)}
                      </td>
                      <td className="px-3 py-2 text-muted">
                        {project.high_risk ? (
                          <span className="flex items-center gap-1.5">
                            <Badge tone="warning">high risk</Badge>
                            {project.eu_floor_days === null
                              ? "pack disabled"
                              : daysLabel(project.eu_floor_days)}
                          </span>
                        ) : (
                          "n/a"
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>

            <div role="region" aria-label="Configured retention policies" tabIndex={0} className="vl-scrollbar overflow-x-auto rounded-lg border border-hairline bg-surface shadow-elev-1">
              <table className="w-full text-left text-[13px]">
                <caption className="sr-only">Configured retention policies</caption>
                <thead className="border-b border-hairline text-xs text-muted">
                  <tr>
                    <th scope="col" className="px-3 py-2 font-medium">
                      Scope
                    </th>
                    <th scope="col" className="px-3 py-2 font-medium">
                      Data class
                    </th>
                    <th scope="col" className="px-3 py-2 font-medium">
                      Days
                    </th>
                    <th scope="col" className="px-3 py-2 font-medium">
                      Legal basis
                    </th>
                  </tr>
                </thead>
                <tbody>
                  {(retention.data?.items ?? []).map((policy) => {
                    const agent = agents.find((item) => item.id === policy.agent_id);
                    return (
                      <tr key={policy.id} className="border-b border-hairline last:border-b-0">
                        <td className="px-3 py-2 text-ink">
                          {policy.agent_id !== null
                            ? `Agent ${agent?.name ?? policy.agent_id}`
                            : "Project"}
                        </td>
                        <td className="px-3 py-2 font-mono text-xs text-muted">
                          {policy.data_class}
                        </td>
                        <td className="px-3 py-2 tabular-nums text-ink">
                          {daysLabel(policy.retention_days)}
                        </td>
                        <td className="px-3 py-2 text-muted">{policy.legal_basis ?? "—"}</td>
                      </tr>
                    );
                  })}
                  {(retention.data?.items ?? []).length === 0 ? (
                    <tr>
                      <td colSpan={4} className="px-3 py-3 text-muted">
                        No policies yet. Ingest uses the plan default.
                      </td>
                    </tr>
                  ) : null}
                </tbody>
              </table>
            </div>

            <section
              aria-label="Retention policy editor"
              className="rounded-lg border border-hairline bg-surface p-4 shadow-elev-1"
            >
              <h3 className="text-sm font-semibold text-ink">
                {canWrite ? "Set a retention policy" : "Retention policy editor (read-only role)"}
              </h3>
              <div className="mt-3 grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
                <label className="flex flex-col gap-1.5 text-[13px] font-medium text-ink">
                  Project
                  <select
                    className="h-9 rounded-md border border-hairline bg-surface px-2 text-sm text-ink"
                    value={retentionProject}
                    onChange={(event) => {
                      setRetentionProject(event.target.value);
                      setRetentionAgent("");
                      setPreview(null);
                    }}
                  >
                    <option value="">Organization default</option>
                    {projects.map((project) => (
                      <option key={project.id} value={project.id}>
                        {project.name}
                      </option>
                    ))}
                  </select>
                </label>
                <label className="flex flex-col gap-1.5 text-[13px] font-medium text-ink">
                  Agent (optional, most specific)
                  <select
                    className="h-9 rounded-md border border-hairline bg-surface px-2 text-sm text-ink"
                    value={retentionAgent}
                    onChange={(event) => {
                      setRetentionAgent(event.target.value);
                      setPreview(null);
                    }}
                  >
                    <option value="">All agents</option>
                    {projectAgents.map((agent) => (
                      <option key={agent.id} value={agent.id}>
                        {agent.name} ({agent.risk_class})
                      </option>
                    ))}
                  </select>
                </label>
                <Input
                  label="Data class"
                  value={retentionClass}
                  maxLength={64}
                  onChange={(event) => {
                    setRetentionClass(event.target.value);
                    setPreview(null);
                  }}
                />
                <Input
                  label="Retention days"
                  type="number"
                  min={1}
                  max={36500}
                  value={retentionDays}
                  onChange={(event) => {
                    setRetentionDays(event.target.value);
                    setPreview(null);
                  }}
                />
                <Input
                  label="Legal basis (optional)"
                  value={retentionBasis}
                  maxLength={500}
                  onChange={(event) => setRetentionBasis(event.target.value)}
                />
              </div>
              {preview !== null ? <PreviewPanel preview={preview} /> : null}
              {retentionError !== null ? (
                <p role="alert" className="mt-2 text-[13px] font-medium text-blocked">
                  {retentionError}
                </p>
              ) : null}
              <div className="mt-3 flex flex-wrap gap-2">
                <Button
                  variant="secondary"
                  onClick={() => previewMutation.mutate(retentionInput())}
                  disabled={previewMutation.isPending || Number(retentionDays) < 1}
                >
                  {previewMutation.isPending ? "Previewing…" : "Preview effective date"}
                </Button>
                <Button
                  onClick={() => saveMutation.mutate(retentionInput())}
                  disabled={
                    !canWrite ||
                    saveMutation.isPending ||
                    Number(retentionDays) < 1 ||
                    retentionProject === ""
                  }
                >
                  {saveMutation.isPending ? "Saving…" : "Save policy"}
                </Button>
              </div>
            </section>
          </>
        )}
      </section>

      {/* ------------------------------------------------ Legal holds */}
      <section aria-labelledby="holds-heading" className="flex flex-col gap-3">
        <div className="flex items-center gap-2">
          <Lock className="size-5 text-verdict" aria-hidden="true" />
          <h2 id="holds-heading" className="text-lg font-semibold text-ink">
            Legal holds
          </h2>
        </div>
        <p className="max-w-3xl text-sm text-muted">
          A hold suspends expiry and erasure for matching events with immediate effect. Scope can
          be narrowed by agent, subject, decision or date range. Release requires an Owner or
          Admin and is ledgered.
        </p>

        {holdError !== null ? (
          <p role="alert" className="text-[13px] font-medium text-blocked">
            {holdError}
          </p>
        ) : null}

        <div className="flex items-center gap-2">
          <label className="flex w-fit flex-col gap-1 text-xs text-muted">
            Show
            <select
              className="h-9 rounded-md border border-hairline bg-surface px-2 text-sm text-ink"
              value={holdFilter}
              onChange={(event) => setHoldFilter(event.target.value as "active" | "all")}
            >
              <option value="active">Active holds</option>
              <option value="all">All holds</option>
            </select>
          </label>
        </div>

        {holds.isError ? (
          <ErrorState
            title="Could not load legal holds"
            error={holds.error}
            onRetry={() => void holds.refetch()}
          />
        ) : holds.isPending ? (
          <SkeletonList label="Loading legal holds…" rows={3} />
        ) : (holds.data?.items ?? []).length === 0 ? (
          <EmptyState
            icon={<Lock className="size-5" />}
            title="No legal holds"
            description="Create a hold before an investigation or litigation so retention jobs cannot shred the evidence."
          />
        ) : (
          <ul className="flex flex-col gap-2">
            {(holds.data?.items ?? []).map((hold) => (
              <li
                key={hold.id}
                className="rounded-md border border-hairline bg-surface px-4 py-3 shadow-elev-1"
              >
                <div className="flex flex-wrap items-start justify-between gap-2">
                  <div className="min-w-0">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="text-sm font-medium text-ink">{hold.reason}</span>
                      {hold.active ? (
                        <Badge tone="warning">active</Badge>
                      ) : (
                        <Badge tone="neutral">released</Badge>
                      )}
                      <span className="text-xs text-muted">{hold.project_name}</span>
                    </div>
                    <div className="mt-1">
                      <HoldScope hold={hold} />
                    </div>
                    <p className="mt-1 text-xs text-muted">
                      Created {formatRelative(hold.created_at)}
                      {hold.released_at !== null
                        ? ` · released ${formatDateTime(hold.released_at)}`
                        : ""}
                    </p>
                  </div>
                  {hold.active && canAdmin ? (
                    <Button
                      variant="secondary"
                      size="sm"
                      onClick={() => releaseMutation.mutate(hold.id)}
                      disabled={releaseMutation.isPending}
                    >
                      <ShieldOff className="size-3.5" aria-hidden="true" />
                      Release
                    </Button>
                  ) : null}
                </div>
              </li>
            ))}
          </ul>
        )}

        {canWrite ? (
          <section
            aria-label="Create legal hold"
            className="rounded-lg border border-hairline bg-surface p-4 shadow-elev-1"
          >
            <h3 className="text-sm font-semibold text-ink">Place a hold</h3>
            <div className="mt-3 grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
              <label className="flex flex-col gap-1.5 text-[13px] font-medium text-ink">
                Project
                <select
                  className="h-9 rounded-md border border-hairline bg-surface px-2 text-sm text-ink"
                  value={holdProjectId}
                  onChange={(event) => setHoldProject(event.target.value)}
                >
                  {projects.map((project) => (
                    <option key={project.id} value={project.id}>
                      {project.name}
                    </option>
                  ))}
                </select>
              </label>
              <Input
                label="Reason"
                value={holdReason}
                maxLength={2000}
                hint="Recorded in the governance ledger."
                onChange={(event) => setHoldReason(event.target.value)}
              />
              <Input
                label="Agent (optional)"
                value={holdAgent}
                maxLength={120}
                onChange={(event) => setHoldAgent(event.target.value)}
              />
              <Input
                label="Subject reference (optional)"
                value={holdSubject}
                maxLength={512}
                hint="Hashed with HMAC-SHA-256 before storage."
                onChange={(event) => setHoldSubject(event.target.value)}
              />
              <Input
                label="Decision ID (optional)"
                value={holdDecision}
                maxLength={128}
                onChange={(event) => setHoldDecision(event.target.value)}
              />
              <Input
                label="From (optional)"
                type="datetime-local"
                value={holdFrom}
                onChange={(event) => setHoldFrom(event.target.value)}
              />
              <Input
                label="To (optional)"
                type="datetime-local"
                value={holdTo}
                onChange={(event) => setHoldTo(event.target.value)}
              />
            </div>
            <div className="mt-3">
              <Button
                onClick={() =>
                  createHoldMutation.mutate({
                    project_id: holdProjectId,
                    reason: holdReason.trim(),
                    agent: holdAgent.trim() === "" ? undefined : holdAgent.trim(),
                    subject_ref:
                      holdSubject.trim() === "" ? undefined : holdSubject.trim(),
                    decision_id:
                      holdDecision.trim() === "" ? undefined : holdDecision.trim(),
                    from_time: toIso(holdFrom),
                    to_time: toIso(holdTo),
                  })
                }
                disabled={
                  createHoldMutation.isPending ||
                  holdReason.trim().length < 3 ||
                  holdProjectId === ""
                }
              >
                <Plus className="size-4" aria-hidden="true" />
                {createHoldMutation.isPending ? "Placing…" : "Place hold"}
              </Button>
            </div>
          </section>
        ) : null}
      </section>

      {/* ------------------------------------------------ DSAR */}
      <section aria-labelledby="dsar-heading" className="flex flex-col gap-3">
        <div className="flex items-center gap-2">
          <FileSearch className="size-5 text-verdict" aria-hidden="true" />
          <h2 id="dsar-heading" className="text-lg font-semibold text-ink">
            Data subject requests
          </h2>
        </div>
        <p className="max-w-3xl text-sm text-muted">
          Access requests produce a downloadable bundle with matching events, decrypted payloads
          and a chain verification. Erasure requests destroy the event keys and append a
          tombstone; a second person must approve before execution.
        </p>

        {dsarError !== null ? (
          <p role="alert" className="text-[13px] font-medium text-blocked">
            {dsarError}
          </p>
        ) : null}

        {canWrite ? (
          <section
            aria-label="New data subject request"
            className="rounded-lg border border-hairline bg-surface p-4 shadow-elev-1"
          >
            <h3 className="text-sm font-semibold text-ink">Intake</h3>
            <div className="mt-3 grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
              <label className="flex flex-col gap-1.5 text-[13px] font-medium text-ink">
                Request type
                <select
                  className="h-9 rounded-md border border-hairline bg-surface px-2 text-sm text-ink"
                  value={dsarKind}
                  onChange={(event) => setDsarKind(event.target.value as "access" | "erasure")}
                >
                  <option value="access">Access (Art. 15)</option>
                  <option value="erasure">Erasure (Art. 17)</option>
                </select>
              </label>
              <Input
                label="Subject reference"
                value={dsarSubject}
                maxLength={512}
                hint="e.g. customer:9f2c. Stored only as an HMAC hash."
                onChange={(event) => setDsarSubject(event.target.value)}
              />
              <Input
                label="Display reference (optional)"
                value={dsarDisplay}
                maxLength={256}
                onChange={(event) => setDsarDisplay(event.target.value)}
              />
              <Input
                label="Legal basis (optional)"
                value={dsarBasis}
                maxLength={500}
                onChange={(event) => setDsarBasis(event.target.value)}
              />
            </div>
            <div className="mt-3">
              <Button
                onClick={() =>
                  createDsarMutation.mutate({
                    kind: dsarKind,
                    subject_ref: dsarSubject.trim(),
                    display_ref:
                      dsarDisplay.trim() === "" ? undefined : dsarDisplay.trim(),
                    legal_basis: dsarBasis.trim() === "" ? undefined : dsarBasis.trim(),
                  })
                }
                disabled={createDsarMutation.isPending || dsarSubject.trim() === ""}
              >
                <Plus className="size-4" aria-hidden="true" />
                {createDsarMutation.isPending
                  ? "Recording…"
                  : dsarKind === "erasure"
                    ? "Record erasure request"
                    : "Record access request"}
              </Button>
            </div>
          </section>
        ) : null}

        {dsars.isError ? (
          <ErrorState
            title="Could not load data subject requests"
            error={dsars.error}
            onRetry={() => void dsars.refetch()}
          />
        ) : dsars.isPending ? (
          <SkeletonList label="Loading requests…" rows={3} />
        ) : dsarItems.length === 0 ? (
          <EmptyState
            icon={<FileSearch className="size-5" />}
            title="No data subject requests"
            description="Intake an access or erasure request to track it through approval and execution."
          />
        ) : (
          <ul className="flex flex-col gap-2">
            {dsarItems.map((dsar) => {
              const selected = dsar.id === selectedDsar;
              return (
                <li
                  key={dsar.id}
                  className="rounded-md border border-hairline bg-surface px-4 py-3 shadow-elev-1"
                >
                  <div className="flex flex-wrap items-start justify-between gap-2">
                    <div className="min-w-0">
                      <div className="flex flex-wrap items-center gap-2">
                        {dsar.kind === "erasure" ? (
                          <Eraser className="size-4 text-muted" aria-hidden="true" />
                        ) : (
                          <FileSearch className="size-4 text-muted" aria-hidden="true" />
                        )}
                        <span className="text-sm font-medium text-ink">
                          {dsar.kind} request
                        </span>
                        <StatusBadge status={dsar.status} />
                        {dsar.display_ref !== null ? (
                          <span className="text-xs text-muted">{dsar.display_ref}</span>
                        ) : null}
                      </div>
                      <p className="mt-1 break-all font-mono text-xs text-muted">
                        {dsar.subject_ref_hash}
                      </p>
                      <p className="mt-1 text-xs text-muted">
                        Created {formatRelative(dsar.created_at)}
                        {dsar.approved_at !== null
                          ? ` · approved ${formatDateTime(dsar.approved_at)}`
                          : ""}
                        {dsar.completed_at !== null
                          ? ` · completed ${formatDateTime(dsar.completed_at)}`
                          : ""}
                        {dsar.legal_basis !== null ? ` · ${dsar.legal_basis}` : ""}
                      </p>
                    </div>
                    <div className="flex flex-wrap items-center gap-2">
                      {dsar.status === "received" || dsar.status === "verifying" ? (
                        <>
                          {canAdmin ? (
                            <Button
                              size="sm"
                              onClick={() =>
                                approveMutation.mutate({
                                  id: dsar.id,
                                  legalBasis: dsarBasis.trim() || undefined,
                                })
                              }
                              disabled={approveMutation.isPending}
                            >
                              <CheckCircle2 className="size-3.5" aria-hidden="true" />
                              Approve
                            </Button>
                          ) : null}
                          {canAdmin ? (
                            <Button
                              variant="secondary"
                              size="sm"
                              onClick={() => setSelectedDsar(selected ? null : dsar.id)}
                            >
                              <XCircle className="size-3.5" aria-hidden="true" />
                              Reject
                            </Button>
                          ) : null}
                        </>
                      ) : null}
                      {dsar.status === "approved" || dsar.status === "executing" ? (
                        <Button
                          size="sm"
                          onClick={() => executeMutation.mutate(dsar.id)}
                          disabled={!canExecute || executeMutation.isPending}
                          title={
                            canExecute
                              ? undefined
                              : "Requires Owner/Admin/Compliance Officer or an API key with payload:reveal"
                          }
                        >
                          {executeMutation.isPending ? "Executing…" : "Execute"}
                        </Button>
                      ) : null}
                      <Button
                        variant="secondary"
                        size="sm"
                        onClick={() => setSelectedDsar(selected ? null : dsar.id)}
                        aria-expanded={selected}
                      >
                        {selected ? "Hide details" : "Details"}
                      </Button>
                    </div>
                  </div>
                  {selected ? (
                    <div className="mt-3 border-t border-hairline pt-3">
                      {canAdmin &&
                      (dsar.status === "received" || dsar.status === "verifying") ? (
                        <div className="mb-3 flex flex-wrap items-end gap-2">
                          <Input
                            label="Rejection reason"
                            value={rejectReason}
                            onChange={(event) => setRejectReason(event.target.value)}
                          />
                          <Button
                            variant="danger"
                            size="sm"
                            onClick={() =>
                              rejectMutation.mutate({ id: dsar.id, reason: rejectReason.trim() })
                            }
                            disabled={
                              rejectMutation.isPending || rejectReason.trim().length < 3
                            }
                          >
                            <XCircle className="size-3.5" aria-hidden="true" />
                            Confirm rejection
                          </Button>
                        </div>
                      ) : null}
                      {dsar.rejection_reason !== null ? (
                        <p className="mb-2 text-[13px] text-blocked">
                          Rejected: {dsar.rejection_reason}
                        </p>
                      ) : null}
                      {dsar.kind === "erasure" &&
                      (dsar.status === "completed" || dsar.status === "partially_completed") ? (
                        <ErasureResult dsar={dsar} />
                      ) : null}
                      {dsar.kind === "access" && dsar.status === "completed" ? (
                        <AccessResult dsar={dsar} />
                      ) : null}
                      {dsar.result.kind === undefined &&
                      dsar.status !== "completed" &&
                      dsar.status !== "partially_completed" ? (
                        <p className="text-[13px] text-muted">
                          No execution result yet. Approve to unlock execution.
                        </p>
                      ) : null}
                    </div>
                  ) : null}
                </li>
              );
            })}
          </ul>
        )}
      </section>
    </div>
  );
}
