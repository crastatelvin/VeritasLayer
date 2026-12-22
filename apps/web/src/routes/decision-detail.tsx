import { useQuery } from "@tanstack/react-query";
import { Link, useNavigate, useParams, useSearch } from "@tanstack/react-router";
import {
  AlertTriangle,
  CheckCircle2,
  CircleHelp,
  FileText,
  Fingerprint,
  GitBranch,
  ShieldCheck,
} from "lucide-react";
import { lazy, Suspense, type ReactNode } from "react";

import { Badge, type BadgeTone } from "../components/ui/Badge";
import { Button } from "../components/ui/Button";
import { EmptyState } from "../components/ui/EmptyState";
import { HashCopy } from "../components/ui/HashCopy";
import { PageHeader } from "../components/ui/PageHeader";
import { fetchApprovals } from "../lib/approvals";
import { ApiError } from "../lib/api";
import { fetchDecision, fetchDecisionTrace } from "../lib/decisions";
import { TraceWaterfall } from "../features/explain/TraceWaterfall";
import { formatDateTime, formatDuration, prettyJson } from "../lib/format";
import {
  fetchCheckpoints,
  fetchInclusionProof,
  fetchLedgerEvent,
  fetchSigningKeys,
} from "../lib/ledger";
import { cn } from "../lib/cn";

// The evidence graph (xyflow) is heavy: load the Reasoning tab on demand.
const ReasoningTab = lazy(() =>
  import("../features/explain/ReasoningTab").then((module) => ({ default: module.ReasoningTab })),
);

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

type Tab = "overview" | "reasoning" | "human-review" | "integrity" | "raw";

function Section({
  title,
  icon,
  children,
  actions,
}: {
  title: string;
  icon?: ReactNode;
  children: ReactNode;
  actions?: ReactNode;
}) {
  return (
    <section className="rounded-lg border border-hairline bg-surface p-4 shadow-elev-1">
      <div className="flex items-center justify-between gap-2">
        <h2 className="flex items-center gap-2 text-sm font-semibold text-ink">
          {icon}
          {title}
        </h2>
        {actions}
      </div>
      <div className="mt-3">{children}</div>
    </section>
  );
}

function Field({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="min-w-0">
      <p className="text-xs text-muted">{label}</p>
      <p className="mt-0.5 text-[13px] break-words text-ink">{children}</p>
    </div>
  );
}

function QueryError({ title, error, onRetry }: { title: string; error: unknown; onRetry: () => void }) {
  return (
    <div className="flex items-start gap-2.5 rounded-md border border-warning/30 bg-warning-bg px-3 py-2 text-sm">
      <AlertTriangle className="mt-0.5 size-4 shrink-0 text-warning" aria-hidden="true" />
      <div>
        <p className="font-medium text-ink">{title}</p>
        <p className="text-[13px] text-muted">
          {error instanceof ApiError || error instanceof Error ? error.message : "Unexpected error."}
        </p>
        <div className="mt-1.5">
          <Button variant="secondary" size="sm" onClick={onRetry}>
            Retry
          </Button>
        </div>
      </div>
    </div>
  );
}

function HumanReviewTab({ decisionId }: { decisionId: string }) {
  const approvals = useQuery({
    queryKey: ["approvals", "decision", decisionId],
    queryFn: ({ signal }) => fetchApprovals({ decision_id: decisionId }, null, signal),
  });
  const items = approvals.data?.items ?? [];
  return (
    <Section title="Human review" icon={<ShieldCheck className="size-4" aria-hidden="true" />}>
      {approvals.isPending ? (
        <p role="status" className="text-[13px] text-muted">
          Loading approvals…
        </p>
      ) : approvals.isError ? (
        <p className="text-[13px] text-muted">Could not load approvals for this decision.</p>
      ) : items.length === 0 ? (
        <p className="text-[13px] text-muted">
          No approval requests are linked to this decision yet.
        </p>
      ) : (
        <ul className="flex flex-col gap-2">
          {items.map((approval) => (
            <li key={approval.id}>
              <Link
                to="/approvals/$approvalId"
                params={{ approvalId: approval.id }}
                className="vl-transition flex flex-wrap items-center gap-2 rounded-md border border-hairline bg-surface px-3 py-2 text-[13px] hover:border-hairline-strong hover:bg-raised"
              >
                <span className="font-medium text-ink">{approval.title}</span>
                <Badge tone={STATUS_TONE[approval.status] ?? "neutral"}>{approval.status}</Badge>
                <span className="text-muted">role {approval.required_role}</span>
                {approval.required_approvals > 1 ? (
                  <span className="text-muted">
                    {approval.approval_count}/{approval.required_approvals}
                  </span>
                ) : null}
                <span className="ml-auto text-xs text-muted">{formatDateTime(approval.due_at)}</span>
              </Link>
            </li>
          ))}
        </ul>
      )}
    </Section>
  );
}


export function DecisionDetailPage() {
  const { decisionId } = useParams({ from: "/decisions/$decisionId" });
  const search = useSearch({ from: "/decisions/$decisionId" });
  const navigate = useNavigate();
  const tab: Tab = search.tab;

  const detail = useQuery({
    queryKey: ["decision", decisionId],
    queryFn: ({ signal }) => fetchDecision(decisionId, signal),
  });
  const trace = useQuery({
    queryKey: ["decision", decisionId, "trace"],
    queryFn: ({ signal }) => fetchDecisionTrace(decisionId, signal),
    enabled: detail.data?.trace_id != null,
    retry: false,
  });
  const ledgerEventId = detail.data?.ledger_event_id ?? null;
  const event = useQuery({
    queryKey: ["ledger-event", ledgerEventId],
    queryFn: ({ signal }) => fetchLedgerEvent(ledgerEventId ?? "", signal),
    enabled: ledgerEventId !== null,
  });
  const streamId = event.data?.stream_id;
  const checkpoints = useQuery({
    queryKey: ["checkpoints", streamId],
    queryFn: ({ signal }) => fetchCheckpoints(streamId, signal),
    enabled: streamId !== undefined,
  });
  const proof = useQuery({
    queryKey: ["proof", event.data?.event_id],
    queryFn: ({ signal }) => fetchInclusionProof(event.data?.event_id ?? "", signal),
    enabled: event.data !== undefined,
    retry: false,
  });
  const keys = useQuery({
    queryKey: ["signing-keys"],
    queryFn: ({ signal }) => fetchSigningKeys(signal),
  });

  function setTab(next: Tab) {
    void navigate({
      to: "/decisions/$decisionId",
      params: { decisionId },
      search: { tab: next },
      replace: true,
    });
  }

  if (detail.isPending) {
    return (
      <p role="status" className="text-sm text-muted">
        Loading decision…
      </p>
    );
  }
  if (detail.error !== null && detail.error !== undefined) {
    const notFound = detail.error instanceof ApiError && detail.error.status === 404;
    return notFound ? (
      <EmptyState
        icon={<CircleHelp className="size-5" />}
        title="Decision not found"
        description="It may belong to another organization or have been removed from this projection."
        action={
          <Button variant="secondary" size="sm" onClick={() => void navigate({ to: "/decisions" })}>
            Back to decisions
          </Button>
        }
      />
    ) : (
      <QueryError
        title="Could not load decision"
        error={detail.error}
        onRetry={() => void detail.refetch()}
      />
    );
  }
  const decision = detail.data;

  const coveringCheckpoint = checkpoints.data?.items
    .filter(
      (checkpoint) =>
        event.data !== undefined &&
        checkpoint.from_seq < event.data.seq &&
        checkpoint.to_seq >= event.data.seq,
    )
    .sort((a, b) => b.to_seq - a.to_seq)[0];
  const checkpointRoot =
    coveringCheckpoint !== undefined ? coveringCheckpoint.merkle_root : undefined;
  const proofMatches =
    proof.data !== undefined && coveringCheckpoint !== undefined
      ? proof.data.merkle_root === checkpointRoot &&
        proof.data.tree_size === coveringCheckpoint.to_seq
      : undefined;
  const trustedFingerprints = keys.data?.items.map((key) => key.fingerprint) ?? [];

  const tabs: Array<{ id: Tab; label: string }> = [
    { id: "overview", label: "Overview" },
    { id: "reasoning", label: "Reasoning" },
    { id: "human-review", label: "Human review" },
    { id: "integrity", label: "Integrity" },
    { id: "raw", label: "Raw" },
  ];

  return (
    <div className="flex flex-col gap-5">
      <PageHeader
        eyebrow="Decision"
        title={decision.decision_type}
        description={decision.summary ?? "No summary recorded."}
        actions={
          <div className="flex flex-wrap items-center gap-2">
            {decision.outcome ? <Badge tone="neutral">{decision.outcome}</Badge> : null}
            <Badge tone={RISK_TONE[decision.risk] ?? "neutral"}>risk {decision.risk}</Badge>
            <Badge tone={STATUS_TONE[decision.status] ?? "neutral"}>{decision.status}</Badge>
          </div>
        }
      />

      <div className="flex flex-col gap-1">
        <HashCopy value={decision.decision_id} label="decision id" />
        <p className="text-xs text-muted">
          Occurred {formatDateTime(decision.occurred_at)} · projected {formatDateTime(decision.created_at)}
        </p>
      </div>

      <div role="tablist" aria-label="Decision views" className="flex gap-1 border-b border-hairline">
        {tabs.map((item) => (
          <button
            key={item.id}
            type="button"
            role="tab"
            aria-selected={tab === item.id}
            onClick={() => setTab(item.id)}
            className={cn(
              "vl-transition -mb-px border-b-2 px-3 py-2 text-sm",
              tab === item.id
                ? "border-verdict font-medium text-verdict"
                : "border-transparent text-muted hover:text-ink",
            )}
          >
            {item.label}
          </button>
        ))}
      </div>

      {tab === "overview" ? (
        <div className="flex flex-col gap-4">
          <div className="grid gap-4 lg:grid-cols-2">
            <Section title="Facts">
              <div className="grid grid-cols-2 gap-3">
                <Field label="Decision ID">
                  <span className="font-mono text-xs">{decision.decision_id}</span>
                </Field>
                <Field label="Type">{decision.decision_type}</Field>
                <Field label="Outcome">{decision.outcome ?? "—"}</Field>
                <Field label="Risk">{decision.risk}</Field>
                <Field label="Status">{decision.status}</Field>
                <Field label="Trace">
                  <span className="font-mono text-xs">{decision.trace_id ?? "—"}</span>
                </Field>
                <Field label="Ledger event">
                  <span className="font-mono text-xs">{decision.ledger_event_id ?? "—"}</span>
                </Field>
                <Field label="Subject reference hash">
                  <span className="font-mono text-xs break-all">
                    {decision.subject_ref_hash ?? "—"}
                  </span>
                </Field>
              </div>
            </Section>

            <Section title="Attributes">
              {Object.keys(decision.attributes).length === 0 ? (
                <p className="text-[13px] text-muted">No attributes recorded.</p>
              ) : (
                <div className="grid grid-cols-2 gap-3">
                  {Object.entries(decision.attributes).map(([key, value]) => (
                    <Field key={key} label={key}>
                      <span className="font-mono text-xs">{JSON.stringify(value)}</span>
                    </Field>
                  ))}
                </div>
              )}
            </Section>
          </div>

          <Section title="Evidence" icon={<FileText className="size-4" aria-hidden="true" />}>
            {decision.evidence.length === 0 ? (
              <p className="text-[13px] text-muted">No evidence items indexed.</p>
            ) : (
              <ul className="flex flex-col gap-2">
                {decision.evidence.map((item, index) => (
                  <li
                    key={`${item.kind}-${item.label}-${index}`}
                    className="rounded-md border border-hairline bg-paper px-3 py-2"
                  >
                    <div className="flex flex-wrap items-center gap-2">
                      <Badge tone="info">{item.kind}</Badge>
                      <span className="text-[13px] font-medium text-ink">{item.label}</span>
                    </div>
                    <div className="mt-1.5 grid grid-cols-2 gap-2">
                      <Field label="Source">
                        <span className="font-mono text-xs">{item.content_ref ?? "—"}</span>
                      </Field>
                      <Field label="Content hash">
                        <span className="font-mono text-xs break-all">
                          {item.content_hash ?? "—"}
                        </span>
                      </Field>
                    </div>
                  </li>
                ))}
              </ul>
            )}
          </Section>

          <Section title="Trace" icon={<GitBranch className="size-4" aria-hidden="true" />}>
            {!decision.trace_id ? (
              <p className="text-[13px] text-muted">This decision has no trace.</p>
            ) : trace.isPending ? (
              <p role="status" className="text-[13px] text-muted">
                Loading trace…
              </p>
            ) : trace.error !== null && trace.error !== undefined ? (
              trace.error instanceof ApiError && trace.error.status === 404 ? (
                <p className="text-[13px] text-muted">Trace not found.</p>
              ) : (
                <QueryError
                  title="Could not load trace"
                  error={trace.error}
                  onRetry={() => void trace.refetch()}
                />
              )
            ) : trace.data ? (
              <div className="flex flex-col gap-3">
                <div className="flex flex-wrap items-center gap-2 text-[13px] text-muted">
                  <span className="font-mono text-xs">{trace.data.trace_id}</span>
                  <Badge tone={trace.data.status === "error" ? "blocked" : "verified"}>
                    {trace.data.status}
                  </Badge>
                  <span>{formatDuration(trace.data.started_at, trace.data.ended_at)}</span>
                </div>
                <TraceWaterfall trace={trace.data} />
              </div>
            ) : null}
          </Section>
        </div>
      ) : null}

      {tab === "reasoning" ? (
        <Suspense fallback={<p role="status" className="text-sm text-muted">Loading reasoning view…</p>}>
          <ReasoningTab decisionId={decisionId} />
        </Suspense>
      ) : null}

      {tab === "human-review" ? (
        <HumanReviewTab decisionId={decisionId} />
      ) : null}

      {tab === "integrity" ? (
        <div className="flex flex-col gap-4">
          {ledgerEventId === null ? (
            <p className="text-sm text-muted">
              This decision has no ledger event reference, so no proof can be shown.
            </p>
          ) : event.isPending ? (
            <p role="status" className="text-sm text-muted">
              Loading ledger event…
            </p>
          ) : event.error !== null && event.error !== undefined ? (
            <QueryError
              title="Could not load the ledger event"
              error={event.error}
              onRetry={() => void event.refetch()}
            />
          ) : event.data ? (
            <>
              <Section
                title="Ledger event"
                icon={<Fingerprint className="size-4" aria-hidden="true" />}
              >
                <div className="flex flex-col gap-2">
                  <HashCopy value={event.data.event_id} label="event id" />
                  <HashCopy value={event.data.event_hash} label="event hash" />
                  <HashCopy value={event.data.prev_hash} label="previous hash" />
                  {event.data.plaintext_hash ? (
                    <HashCopy value={event.data.plaintext_hash} label="plaintext hash" />
                  ) : null}
                  {event.data.ciphertext_hash ? (
                    <HashCopy value={event.data.ciphertext_hash} label="ciphertext hash" />
                  ) : null}
                  <div className="grid grid-cols-2 gap-3">
                    <Field label="Stream">
                      <span className="font-mono text-xs">{event.data.stream_id}</span>
                    </Field>
                    <Field label="Sequence">#{event.data.seq}</Field>
                    <Field label="Payload object">
                      <span className="font-mono text-xs break-all">
                        {event.data.payload_ref ?? "inline (no payload object)"}
                      </span>
                    </Field>
                    <Field label="Key ID">
                      <span className="font-mono text-xs">{event.data.key_id ?? "—"}</span>
                    </Field>
                  </div>
                </div>
              </Section>

              <Section title="Checkpoint">
                {checkpoints.isPending ? (
                  <p role="status" className="text-[13px] text-muted">
                    Loading checkpoints…
                  </p>
                ) : checkpoints.error !== null && checkpoints.error !== undefined ? (
                  <QueryError
                    title="Could not load checkpoints"
                    error={checkpoints.error}
                    onRetry={() => void checkpoints.refetch()}
                  />
                ) : coveringCheckpoint ? (
                  <div className="grid grid-cols-2 gap-3">
                    <Field label="Covers">
                      seq {coveringCheckpoint.from_seq + 1}–{coveringCheckpoint.to_seq}
                    </Field>
                    <Field label="Signed">{formatDateTime(coveringCheckpoint.created_at)}</Field>
                    <Field label="Algorithm">{coveringCheckpoint.algorithm}</Field>
                    <Field label="Signing key">
                      <span className="font-mono text-xs">{coveringCheckpoint.signing_key_id}</span>
                    </Field>
                    <div className="col-span-2">
                      <HashCopy value={coveringCheckpoint.merkle_root} label="Merkle root" />
                    </div>
                    <div className="col-span-2">
                      <HashCopy
                        value={coveringCheckpoint.checkpoint_hash}
                        label="checkpoint hash"
                      />
                    </div>
                  </div>
                ) : (
                  <p className="text-[13px] text-muted">No checkpoint covers this event yet.</p>
                )}
              </Section>

              <Section
                title="Inclusion proof"
                actions={
                  proofMatches === undefined ? (
                    <Badge tone="neutral" icon={<CircleHelp className="size-3.5" />}>
                      Not checked
                    </Badge>
                  ) : proofMatches ? (
                    <Badge tone="verified" icon={<CheckCircle2 className="size-3.5" />}>
                      Proof matches checkpoint
                    </Badge>
                  ) : (
                    <Badge tone="blocked" icon={<AlertTriangle className="size-3.5" />}>
                      Proof does not match
                    </Badge>
                  )
                }
              >
                {proof.isPending ? (
                  <p role="status" className="text-[13px] text-muted">
                    Requesting proof…
                  </p>
                ) : proof.error !== null && proof.error !== undefined ? (
                  proof.error instanceof ApiError && proof.error.status === 404 ? (
                    <p className="text-[13px] text-muted">
                      No checkpoint covers this event yet, so no inclusion proof exists.
                    </p>
                  ) : (
                    <QueryError
                      title="Could not load the proof"
                      error={proof.error}
                      onRetry={() => void proof.refetch()}
                    />
                  )
                ) : proof.data ? (
                  <div className="flex flex-col gap-2">
                    <div className="grid grid-cols-2 gap-3">
                      <Field label="Leaf index">{proof.data.index}</Field>
                      <Field label="Tree size">{proof.data.tree_size}</Field>
                    </div>
                    <HashCopy value={proof.data.merkle_root} label="proof Merkle root" />
                    <details>
                      <summary className="cursor-pointer text-xs text-muted">
                        Audit path ({proof.data.audit_path.length} node
                        {proof.data.audit_path.length === 1 ? "" : "s"})
                      </summary>
                      <ol className="mt-1.5 flex flex-col gap-1">
                        {proof.data.audit_path.map((node, index) => (
                          <li key={`${index}-${node}`}>
                            <HashCopy value={node} label={`audit node ${index}`} />
                          </li>
                        ))}
                      </ol>
                    </details>
                    <p className="text-xs text-muted">
                      The browser checks that the proof root and tree size match the signed
                      checkpoint. Full cryptographic verification runs offline:
                    </p>
                    <pre className="overflow-x-auto rounded-md border border-hairline bg-paper px-3 py-2 font-mono text-xs text-ink">
{`veritas-verify bundle.zip --trust ${
  trustedFingerprints[0] ?? "<fingerprint>"
}`}
                    </pre>
                  </div>
                ) : null}
              </Section>

              <Section title="Trust anchors">
                {keys.isPending ? (
                  <p role="status" className="text-[13px] text-muted">
                    Loading signing keys…
                  </p>
                ) : keys.data && keys.data.items.length > 0 ? (
                  <ul className="flex flex-col gap-1.5">
                    {keys.data.items.map((key) => (
                      <li key={key.id}>
                        <HashCopy value={key.fingerprint} label="key fingerprint" />
                        <p className="mt-1 text-xs text-muted">
                          {key.algorithm} · {key.status} · created {formatDateTime(key.created_at)}
                        </p>
                      </li>
                    ))}
                  </ul>
                ) : (
                  <p className="text-[13px] text-muted">No signing keys registered.</p>
                )}
              </Section>
            </>
          ) : null}
        </div>
      ) : null}

      {tab === "raw" ? (
        <Section title="Raw ledger event envelope">
          {event.data ? (
            <pre className="vl-scrollbar overflow-x-auto rounded-md border border-hairline bg-paper p-3 font-mono text-xs text-ink">
              {prettyJson(event.data.envelope)}
            </pre>
          ) : (
            <p className="text-[13px] text-muted">The ledger event is not loaded yet.</p>
          )}
        </Section>
      ) : null}
    </div>
  );
}
