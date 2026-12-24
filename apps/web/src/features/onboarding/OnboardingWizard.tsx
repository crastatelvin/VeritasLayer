import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import {
  Check,
  CheckCircle2,
  ChevronLeft,
  ChevronRight,
  Clock,
  Copy,
  Fingerprint,
  LoaderCircle,
  Mail,
  RefreshCw,
  ShieldCheck,
  Users,
} from "lucide-react";
import {
  useEffect,
  useId,
  useRef,
  useState,
  type KeyboardEvent,
  type ReactNode,
} from "react";

import { Alert } from "../../components/ui/Alert";
import { Badge, type BadgeTone } from "../../components/ui/Badge";
import { Button, buttonClassName } from "../../components/ui/Button";
import { EmptyState } from "../../components/ui/EmptyState";
import { HashCopy } from "../../components/ui/HashCopy";
import { Input } from "../../components/ui/Input";
import { PageHeader } from "../../components/ui/PageHeader";
import { cn } from "../../lib/cn";
import { describeApiError, formatApiError, type DescribedError } from "../../lib/errors";
import { createExport } from "../../lib/exports";
import { formatDateTime } from "../../lib/format";
import { createApiKey, createInvitation, fetchInvitations } from "../../lib/identity";
import { fetchInclusionProof, fetchLedgerEvent } from "../../lib/ledger";
import {
  completeOnboarding,
  fetchOnboarding,
  ONBOARDING_QUERY_KEY,
  sendSampleDecision,
  type IngestReceipt,
  type OnboardingState,
} from "../../lib/onboarding";
import {
  buildSnippet,
  FRAMEWORK_TABS,
  getSample,
  ONBOARDING_SAMPLES,
  type FrameworkTab,
  type OnboardingSample,
} from "../../lib/onboardingSamples";
import { computeEventHash, verifyInclusionProof } from "../../lib/verify";

type StepNumber = 1 | 2 | 3 | 4;
type CopyStatus = "idle" | "copied" | "failed";

const RISK_TONE: Record<string, BadgeTone> = {
  low: "verified",
  medium: "info",
  high: "warning",
  critical: "blocked",
  unknown: "neutral",
};

const STEPS: readonly { number: StepNumber; label: string; title: string }[] = [
  { number: 1, label: "Workspace", title: "Workspace ready" },
  { number: 2, label: "Connect agent", title: "Connect your agent" },
  { number: 3, label: "Verify event", title: "Verify the first event" },
  { number: 4, label: "Invite team", title: "Invite your team" },
];

const INVITE_ROLES: readonly { value: string; label: string }[] = [
  { value: "viewer", label: "Viewer" },
  { value: "developer", label: "Developer" },
  { value: "approver", label: "Approver" },
  { value: "auditor", label: "Auditor" },
  { value: "compliance_officer", label: "Compliance officer" },
  { value: "admin", label: "Admin" },
];

function onboardingApiBaseUrl(): string {
  const configured: unknown = import.meta.env["VITE_API_BASE_URL"];
  if (typeof configured === "string" && configured !== "") {
    return configured.replace(/\/+$/, "");
  }
  if (window.location.port === "5173") {
    return "http://127.0.0.1:8000";
  }
  return window.location.origin;
}

function StepProgress({ step }: { step: StepNumber }) {
  return (
    <nav aria-label="Onboarding progress">
      <ol className="grid gap-2 sm:grid-cols-4">
        {STEPS.map((item) => {
          const current = item.number === step;
          const complete = item.number < step;
          return (
            <li
              key={item.number}
              aria-current={current ? "step" : undefined}
              className={cn(
                "flex items-center gap-2 rounded-md border px-3 py-2",
                current ? "border-verdict/40 bg-verdict-bg" : "border-hairline bg-surface",
              )}
            >
              <span
                className={cn(
                  "flex size-5 shrink-0 items-center justify-center rounded-full border text-[11px] font-semibold",
                  complete
                    ? "border-verified/30 bg-verified-bg text-verified"
                    : current
                      ? "border-verdict/30 bg-surface text-verdict"
                      : "border-hairline bg-raised text-muted",
                )}
                aria-hidden="true"
              >
                {complete ? <Check className="size-3" /> : item.number}
              </span>
              <span className="min-w-0">
                <span className="block text-[11px] text-muted">Step {item.number}</span>
                <span
                  className={cn(
                    "block truncate text-[13px] font-medium",
                    current ? "text-verdict" : "text-ink",
                  )}
                >
                  {item.label}
                </span>
                {complete ? <span className="sr-only">completed</span> : null}
                {current ? <span className="sr-only">current step</span> : null}
              </span>
            </li>
          );
        })}
      </ol>
    </nav>
  );
}

function SummaryTile({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="min-w-0 rounded-md border border-hairline bg-paper px-3 py-2.5">
      <dt className="text-xs text-muted">{label}</dt>
      <dd className="mt-0.5 text-[13px] font-medium break-words text-ink">{children}</dd>
    </div>
  );
}

function Card({
  title,
  description,
  children,
}: {
  title: string;
  description?: string;
  children: ReactNode;
}) {
  return (
    <section className="rounded-lg border border-hairline bg-paper p-4">
      <h3 className="text-sm font-semibold text-ink">{title}</h3>
      {description !== undefined ? (
        <p className="mt-1 text-[13px] text-muted">{description}</p>
      ) : null}
      <div className="mt-3">{children}</div>
    </section>
  );
}

function CompletionPanel({
  state,
  onReview,
}: {
  state: OnboardingState;
  onReview: () => void;
}) {
  const firstEvent = state.first_event;
  const checkpoint = state.checkpoint;
  return (
    <div className="flex flex-col gap-6">
      <PageHeader
        eyebrow="Onboarding complete"
        title="Workspace setup complete"
        description="The workspace is live. Agents with a key can now record decisions that anyone can verify against the ledger."
      />
      <section className="rounded-lg border border-hairline bg-surface p-5 shadow-elev-1">
        <div className="flex items-start gap-3">
          <CheckCircle2 className="mt-0.5 size-5 shrink-0 text-verified" aria-hidden="true" />
          <div>
            <h2 className="text-base font-semibold text-ink">
              You are ready to record decisions
            </h2>
            <p className="mt-1 text-sm text-muted">
              Completed {formatDateTime(state.completed_at)} for {state.org_name}.
            </p>
          </div>
        </div>

        <dl className="mt-4 grid gap-3 sm:grid-cols-2">
          <SummaryTile label="Organization">
            {state.org_name} ({state.org_slug})
          </SummaryTile>
          <SummaryTile label="Project">
            {state.project_name !== null
              ? `${state.project_name} (${state.project_slug ?? "default"})`
              : "Default project"}
          </SummaryTile>
          <SummaryTile label="First decision">
            {firstEvent !== null
              ? `${firstEvent.decision_type ?? "decision"} · chain seq ${firstEvent.seq}`
              : "No decision recorded yet"}
          </SummaryTile>
          <SummaryTile label="Signed checkpoint">
            {checkpoint !== null
              ? `Covers seq ${checkpoint.from_seq + 1}–${checkpoint.to_seq} · ${checkpoint.algorithm}`
              : "Pending — the worker signs on its schedule or request a proof bundle"}
          </SummaryTile>
        </dl>

        {firstEvent !== null ? (
          <div className="mt-4 flex flex-col gap-2">
            <p className="text-[13px] text-ink">
              {firstEvent.summary ?? "No summary recorded for the first decision."}
            </p>
            <HashCopy value={firstEvent.event_hash} label="first event hash" />
          </div>
        ) : null}
        {checkpoint !== null ? (
          <div className="mt-2">
            <HashCopy value={checkpoint.checkpoint_hash} label="checkpoint hash" />
          </div>
        ) : null}

        <div className="mt-5 flex flex-wrap items-center gap-2">
          <Link to="/" className={buttonClassName()}>
            Open overview
          </Link>
          <Link to="/integrity" className={buttonClassName({ variant: "secondary" })}>
            View ledger integrity
          </Link>
          <Button variant="ghost" onClick={onReview}>
            Review setup steps
          </Button>
        </div>
      </section>
    </div>
  );
}

export function OnboardingWizard() {
  const queryClient = useQueryClient();
  const tabBaseId = useId();
  const roleSelectId = useId();

  const [step, setStep] = useState<StepNumber>(1);
  const [sampleId, setSampleId] = useState<OnboardingSample["id"]>("claims_triage");
  const [framework, setFramework] = useState<FrameworkTab>("python_sync");
  const [apiKey, setApiKey] = useState<string | null>(null);
  const [receipt, setReceipt] = useState<IngestReceipt | null>(null);
  const [sendError, setSendError] = useState<DescribedError | null>(null);
  const [copyStatus, setCopyStatus] = useState<CopyStatus>("idle");
  const [verifyRequested, setVerifyRequested] = useState(false);
  const [inviteEmail, setInviteEmail] = useState("");
  const [inviteRole, setInviteRole] = useState("viewer");
  const [inviteSuccess, setInviteSuccess] = useState<string | null>(null);
  const [reviewing, setReviewing] = useState(false);

  const headingRef = useRef<HTMLHeadingElement>(null);
  const mountedRef = useRef(false);

  const onboarding = useQuery({
    queryKey: ONBOARDING_QUERY_KEY,
    queryFn: ({ signal }) => fetchOnboarding(signal),
    refetchInterval: (query) => {
      const data = query.state.data;
      return data?.first_event || data?.completed ? false : 4000;
    },
  });

  const firstEvent = onboarding.data?.first_event ?? null;
  const checkpoint = onboarding.data?.checkpoint ?? null;
  const sample = getSample(sampleId);
  const eventId = firstEvent?.event_id ?? null;

  const verification = useQuery({
    queryKey: ["onboarding-verification", eventId],
    queryFn: async ({ signal }) => {
      if (eventId === null) {
        throw new Error("No first event is available yet.");
      }
      const detail = await fetchLedgerEvent(eventId, signal);
      const computed = await computeEventHash(detail.envelope);
      const envelopeConsistent =
        detail.envelope["event_hash"] === detail.event_hash &&
        detail.envelope["prev_hash"] === detail.prev_hash &&
        detail.envelope["event_id"] === detail.event_id &&
        detail.envelope["seq"] === detail.seq;
      return {
        detail,
        computed,
        valid: envelopeConsistent && computed === detail.event_hash,
      };
    },
    enabled: verifyRequested && eventId !== null,
    staleTime: 30_000,
  });

  const checkpointToSeq = checkpoint?.to_seq ?? null;
  const proof = useQuery({
    queryKey: ["onboarding-proof", eventId, checkpointToSeq],
    queryFn: async ({ signal }) => {
      if (eventId === null) {
        throw new Error("No first event is available yet.");
      }
      const response = await fetchInclusionProof(eventId, signal);
      const matchesCheckpoint =
        checkpoint !== null &&
        response.event_id === eventId &&
        response.merkle_root === checkpoint.merkle_root &&
        (firstEvent === null || response.event_hash === firstEvent.event_hash);
      const valid =
        matchesCheckpoint &&
        (await verifyInclusionProof(
          response.event_hash,
          response.index,
          response.tree_size,
          response.audit_path,
          response.merkle_root,
        ));
      return { response, valid };
    },
    enabled: verifyRequested && eventId !== null && checkpoint !== null,
    retry: false,
    staleTime: 30_000,
  });

  const invitations = useQuery({
    queryKey: ["invitations"],
    queryFn: ({ signal }) => fetchInvitations(signal),
    enabled: step === 4,
    retry: false,
  });

  const sendSample = useMutation({
    mutationFn: async () => {
      if (apiKey === null) {
        throw new Error("Create an API key before sending a sample decision.");
      }
      return sendSampleDecision(apiKey, sample);
    },
    onMutate: () => {
      setSendError(null);
      setReceipt(null);
    },
    onSuccess: async (receipts) => {
      setReceipt(receipts[0] ?? null);
      await queryClient.invalidateQueries({ queryKey: ONBOARDING_QUERY_KEY });
    },
    onError: (caught) => {
      setSendError(describeApiError(caught));
    },
  });

  const createKey = useMutation({
    mutationFn: () => createApiKey("Onboarding SDK key", ["ingest", "read"]),
    onSuccess: (created) => {
      setApiKey(created.key);
      setReceipt(null);
      setSendError(null);
      sendSample.reset();
    },
  });

  const requestCheckpoint = useMutation({
    mutationFn: async () => {
      if (firstEvent === null) {
        throw new Error("A first event is required before a checkpoint can be requested.");
      }
      return createExport({
        kind: "proof_bundle",
        stream_ids: [firstEvent.stream_id],
        include_payloads: "none",
      });
    },
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: ONBOARDING_QUERY_KEY });
      await queryClient.invalidateQueries({ queryKey: ["onboarding-proof"] });
    },
  });

  const sendInvitation = useMutation({
    mutationFn: (input: { email: string; role: string }) =>
      createInvitation(input.email, input.role),
    onSuccess: async (invited) => {
      setInviteSuccess(
        `Invitation sent to ${invited.email} as ${invited.role}. It expires ${formatDateTime(invited.expires_at)}.`,
      );
      setInviteEmail("");
      await queryClient.invalidateQueries({ queryKey: ["invitations"] });
    },
  });

  const complete = useMutation({
    mutationFn: completeOnboarding,
    onSuccess: (updated) => {
      queryClient.setQueryData(ONBOARDING_QUERY_KEY, updated);
      setReviewing(false);
    },
  });

  useEffect(() => {
    if (copyStatus === "idle") {
      return;
    }
    const timer = window.setTimeout(() => setCopyStatus("idle"), 1800);
    return () => window.clearTimeout(timer);
  }, [copyStatus]);

  useEffect(() => {
    if (!mountedRef.current) {
      mountedRef.current = true;
      return;
    }
    headingRef.current?.focus();
  }, [step]);

  function goToStep(next: StepNumber) {
    setStep(next);
  }

  function chooseSample(next: OnboardingSample["id"]) {
    setSampleId(next);
    setReceipt(null);
    setSendError(null);
    sendSample.reset();
  }

  function runIntegrityCheck() {
    if (!verifyRequested) {
      setVerifyRequested(true);
      void onboarding.refetch();
      return;
    }
    void verification.refetch();
    void proof.refetch();
    void onboarding.refetch();
  }

  async function copySnippet() {
    if (apiKey === null) {
      return;
    }
    const snippet = buildSnippet(framework, sample, apiKey, onboardingApiBaseUrl());
    try {
      await navigator.clipboard.writeText(snippet);
      setCopyStatus("copied");
    } catch {
      setCopyStatus("failed");
    }
  }

  function onTabKeyDown(event: KeyboardEvent<HTMLButtonElement>, index: number) {
    if (
      event.key !== "ArrowRight" &&
      event.key !== "ArrowLeft" &&
      event.key !== "Home" &&
      event.key !== "End"
    ) {
      return;
    }
    event.preventDefault();
    let nextIndex = index;
    if (event.key === "ArrowRight") {
      nextIndex = (index + 1) % FRAMEWORK_TABS.length;
    } else if (event.key === "ArrowLeft") {
      nextIndex = (index - 1 + FRAMEWORK_TABS.length) % FRAMEWORK_TABS.length;
    } else if (event.key === "Home") {
      nextIndex = 0;
    } else {
      nextIndex = FRAMEWORK_TABS.length - 1;
    }
    const nextTab = FRAMEWORK_TABS[nextIndex];
    if (nextTab === undefined) {
      return;
    }
    setFramework(nextTab.id);
    setCopyStatus("idle");
    const tabs = event.currentTarget.parentElement?.querySelectorAll<HTMLButtonElement>(
      '[role="tab"]',
    );
    tabs?.[nextIndex]?.focus();
  }

  if (onboarding.isPending) {
    return (
      <p role="status" className="text-sm text-muted">
        Loading onboarding…
      </p>
    );
  }

  if (onboarding.isError) {
    return (
      <div className="flex flex-col items-start gap-3">
        <Alert tone="error" title="Could not load onboarding state">
          <p>{formatApiError(onboarding.error)}</p>
        </Alert>
        <Button variant="secondary" onClick={() => void onboarding.refetch()}>
          Retry
        </Button>
      </div>
    );
  }

  const state = onboarding.data;
  if (state.completed && !reviewing) {
    return (
      <CompletionPanel
        state={state}
        onReview={() => {
          setReviewing(true);
          setStep(1);
        }}
      />
    );
  }

  const heading = STEPS.find((item) => item.number === step);
  const headingTitle = heading?.title ?? "Workspace setup";
  const snippet =
    apiKey === null ? "" : buildSnippet(framework, sample, apiKey, onboardingApiBaseUrl());
  const activeTabLabel =
    framework === "python_sync"
      ? "Python sync"
      : framework === "python_async"
        ? "Python async"
        : "Raw HTTP";
  const pendingInvitations = (invitations.data?.items ?? []).filter(
    (invitation) => invitation.accepted_at === null && invitation.revoked_at === null,
  );

  return (
    <div className="flex flex-col gap-6">
      <PageHeader
        eyebrow="Onboarding"
        title="Record your first verifiable decision"
        description="Connect an agent, watch the first decision land in the ledger, check its hash and signed checkpoint, then invite your team."
      />

      {state.completed && reviewing ? (
        <Alert tone="info" title="Onboarding is already complete">
          You are reviewing the setup steps. Returning to the console does not change the
          workspace status.
        </Alert>
      ) : null}

      <StepProgress step={step} />

      <section
        aria-labelledby="onboarding-step-heading"
        className="rounded-lg border border-hairline bg-surface p-5 shadow-elev-1"
      >
        <p className="text-xs font-medium tracking-wide text-muted uppercase">
          Step {step} of 4
        </p>
        <h2
          id="onboarding-step-heading"
          ref={headingRef}
          tabIndex={-1}
          className="mt-1 text-lg font-semibold tracking-tight text-ink"
        >
          {headingTitle}
        </h2>

        {step === 1 ? (
          <>
            <p className="mt-2 max-w-2xl text-sm text-muted">
              Your account created this workspace, a default project, and a production
              environment. Next, pick a sample agent, create an API key, and copy a snippet
              that records a real decision.
            </p>
            <dl className="mt-4 grid gap-3 sm:grid-cols-3">
              <SummaryTile label="Organization">
                {state.org_name} ({state.org_slug})
              </SummaryTile>
              <SummaryTile label="Project">
                {state.project_name !== null
                  ? `${state.project_name} (${state.project_slug ?? "default"})`
                  : "Default project"}
              </SummaryTile>
              <SummaryTile label="Environment">production</SummaryTile>
            </dl>
            {firstEvent !== null ? (
              <Alert tone="success" title="A decision is already recorded" className="mt-4">
                <p>
                  The ledger holds a first decision event at chain seq {firstEvent.seq}. You can
                  continue the wizard or jump straight to verification.
                </p>
              </Alert>
            ) : null}
            <div className="mt-5 flex flex-wrap items-center gap-2">
              <Button onClick={() => goToStep(2)}>
                Continue to connect agent
                <ChevronRight className="size-4" aria-hidden="true" />
              </Button>
              {firstEvent !== null ? (
                <Button variant="secondary" onClick={() => goToStep(3)}>
                  Verify first event
                </Button>
              ) : null}
            </div>
          </>
        ) : null}

        {step === 2 ? (
          <>
            <p className="mt-2 max-w-2xl text-sm text-muted">
              Choose a sample agent, generate a key, and run the snippet in your environment.
              If you do not have an agent wired up yet, send the same sample through the real
              ingest API from here.
            </p>
            <div className="mt-4 flex flex-col gap-4">
              <Card
                title="1. Choose a sample agent"
                description="The sample fills in the snippet and the optional in-console send."
              >
                <label htmlFor="onboarding-sample" className="text-[13px] font-medium text-ink">
                  Sample agent
                </label>
                <select
                  id="onboarding-sample"
                  value={sampleId}
                  onChange={(event) =>
                    chooseSample(event.target.value as OnboardingSample["id"])
                  }
                  className="vl-transition mt-1.5 h-9 w-full rounded-md border border-hairline bg-surface px-3 text-sm text-ink hover:border-hairline-strong"
                >
                  {ONBOARDING_SAMPLES.map((item) => (
                    <option key={item.id} value={item.id}>
                      {item.label}
                    </option>
                  ))}
                </select>
                <p className="mt-1.5 text-xs text-muted">{sample.description}</p>
              </Card>

              <Card
                title="2. Create an API key"
                description="The key needs the ingest and read scopes for this snippet."
              >
                {apiKey === null ? (
                  <div className="flex flex-col items-start gap-2">
                    <Button onClick={() => createKey.mutate()} disabled={createKey.isPending}>
                      {createKey.isPending ? "Creating API key…" : "Create API key"}
                    </Button>
                    {createKey.error !== null ? (
                      <Alert tone="error" className="w-full">
                        <p>{formatApiError(createKey.error)}</p>
                      </Alert>
                    ) : null}
                  </div>
                ) : (
                  <div className="flex flex-col gap-3">
                    <Alert tone="warning" title="Copy this key now — it is shown once">
                      It is kept only in this page&apos;s memory and disappears on reload. Never
                      commit it to source control.
                    </Alert>
                    <HashCopy value={apiKey} label="API key" />
                    <div>
                      <Button
                        variant="ghost"
                        size="sm"
                        onClick={() => createKey.mutate()}
                        disabled={createKey.isPending}
                      >
                        {createKey.isPending ? "Creating API key…" : "Create another API key"}
                      </Button>
                    </div>
                    {createKey.error !== null ? (
                      <Alert tone="error">
                        <p>{formatApiError(createKey.error)}</p>
                      </Alert>
                    ) : null}
                  </div>
                )}
              </Card>

              <Card
                title="3. Copy and run the snippet"
                description="The snippet below is pre-filled with the key created above."
              >
                {apiKey === null ? (
                  <p className="text-[13px] text-muted">
                    Create an API key to generate a snippet with the key pre-filled.
                  </p>
                ) : (
                  <>
                    <div
                      role="tablist"
                      aria-label="Framework snippet"
                      className="flex flex-wrap gap-1 border-b border-hairline"
                    >
                      {FRAMEWORK_TABS.map((tab, index) => {
                        const selected = tab.id === framework;
                        return (
                          <button
                            key={tab.id}
                            id={`${tabBaseId}-tab-${tab.id}`}
                            type="button"
                            role="tab"
                            aria-selected={selected}
                            aria-controls={`${tabBaseId}-panel`}
                            tabIndex={selected ? 0 : -1}
                            onClick={() => {
                              setFramework(tab.id);
                              setCopyStatus("idle");
                            }}
                            onKeyDown={(event) => onTabKeyDown(event, index)}
                            className={cn(
                              "vl-transition -mb-px rounded-t-md border border-b-0 px-3 py-2 text-[13px] font-medium",
                              selected
                                ? "border-hairline bg-paper text-verdict"
                                : "border-transparent text-muted hover:text-ink",
                            )}
                          >
                            {tab.label}
                          </button>
                        );
                      })}
                    </div>
                    <div
                      role="tabpanel"
                      id={`${tabBaseId}-panel`}
                      aria-labelledby={`${tabBaseId}-tab-${framework}`}
                      className="mt-3"
                    >
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <p className="text-xs text-muted">Framework: {activeTabLabel}</p>
                        <div className="flex items-center gap-2">
                          <span role="status" aria-live="polite" className="text-xs text-muted">
                            {copyStatus === "copied"
                              ? "Snippet copied to clipboard"
                              : copyStatus === "failed"
                                ? "Copy failed — select the snippet manually."
                                : ""}
                          </span>
                          <Button variant="secondary" size="sm" onClick={() => void copySnippet()}>
                            {copyStatus === "copied" ? (
                              <Check className="size-3.5" aria-hidden="true" />
                            ) : (
                              <Copy className="size-3.5" aria-hidden="true" />
                            )}
                            Copy snippet
                          </Button>
                        </div>
                      </div>
                      <pre
                        tabIndex={0}
                        aria-label={`${activeTabLabel} SDK snippet`}
                        className="vl-scrollbar mt-2 max-h-96 overflow-auto rounded-md border border-hairline bg-raised p-3 font-mono text-xs leading-5 text-ink"
                      >
                        <code>{snippet}</code>
                      </pre>
                    </div>
                  </>
                )}
              </Card>

              <Card
                title="4. Send a sample decision"
                description="Runs the selected sample through POST /v1/ingest using the key above. This records a real decision in the ledger — nothing is simulated."
              >
                <div className="flex flex-col items-start gap-2">
                  <Button
                    variant="secondary"
                    onClick={() => sendSample.mutate()}
                    disabled={apiKey === null || sendSample.isPending}
                  >
                    {sendSample.isPending ? (
                      <LoaderCircle className="size-3.5 animate-spin" aria-hidden="true" />
                    ) : null}
                    {sendSample.isPending ? "Sending sample decision…" : "Send sample decision"}
                  </Button>
                  {apiKey === null ? (
                    <p className="text-xs text-muted">Create an API key first.</p>
                  ) : null}
                  {sendError !== null ? (
                    <Alert tone="error" className="w-full">
                      <p>{sendError.message}</p>
                      {sendError.requestId !== null ? (
                        <p className="mt-0.5 font-mono">request_id: {sendError.requestId}</p>
                      ) : null}
                    </Alert>
                  ) : null}
                  {receipt !== null ? (
                    <Alert tone="success" title="Sample decision accepted" className="w-full">
                      <p>
                        Event <span className="font-mono">{receipt.event_id}</span> · seq{" "}
                        {receipt.seq} · stream{" "}
                        <span className="font-mono">{receipt.stream_id}</span>
                      </p>
                    </Alert>
                  ) : null}
                </div>
              </Card>

              <section
                aria-labelledby="first-event-status-heading"
                className="rounded-lg border border-hairline bg-paper p-4"
              >
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <h3 id="first-event-status-heading" className="text-sm font-semibold text-ink">
                    First decision event
                  </h3>
                  {firstEvent !== null ? (
                    <Badge tone="verified" icon={<CheckCircle2 className="size-3.5" />}>
                      Recorded
                    </Badge>
                  ) : (
                    <Badge tone="info" icon={<LoaderCircle className="size-3.5 animate-spin" />}>
                      Waiting
                    </Badge>
                  )}
                </div>
                <div role="status" aria-live="polite" className="mt-2">
                  {firstEvent !== null ? (
                    <>
                      <p className="text-sm font-medium text-ink">First decision received</p>
                      <p className="mt-0.5 text-[13px] text-muted">
                        {firstEvent.decision_type ?? "decision"} · outcome{" "}
                        {firstEvent.outcome ?? "—"} · risk {firstEvent.risk ?? "unknown"} · chain
                        seq {firstEvent.seq}
                      </p>
                      <p className="mt-1 text-xs break-all text-muted">
                        Stream <span className="font-mono">{firstEvent.stream_id}</span> · event{" "}
                        <span className="font-mono">{firstEvent.event_id}</span>
                      </p>
                    </>
                  ) : (
                    <>
                      <p className="text-sm font-medium text-ink">Waiting for first event…</p>
                      <p className="mt-0.5 text-[13px] text-muted">
                        Run the snippet in your app or send the sample decision. This indicator
                        refreshes automatically every few seconds.
                      </p>
                    </>
                  )}
                </div>
                <div className="mt-3 flex flex-wrap items-center gap-2">
                  <Button
                    variant="secondary"
                    size="sm"
                    onClick={() => void onboarding.refetch()}
                    disabled={onboarding.isFetching}
                  >
                    <RefreshCw className="size-3.5" aria-hidden="true" />
                    {onboarding.isFetching ? "Checking ledger…" : "Check now"}
                  </Button>
                </div>
              </section>
            </div>

            <div className="mt-6 flex flex-wrap items-center justify-between gap-3 border-t border-hairline pt-4">
              <Button variant="ghost" onClick={() => goToStep(1)}>
                <ChevronLeft className="size-4" aria-hidden="true" />
                Back
              </Button>
              <div className="flex flex-col items-end gap-1">
                <Button
                  onClick={() => goToStep(3)}
                  disabled={firstEvent === null}
                  aria-describedby={firstEvent === null ? "verify-step-hint" : undefined}
                >
                  Continue to verify first event
                  <ChevronRight className="size-4" aria-hidden="true" />
                </Button>
                {firstEvent === null ? (
                  <p id="verify-step-hint" className="text-xs text-muted">
                    Available once a decision.recorded event arrives.
                  </p>
                ) : null}
              </div>
            </div>
          </>
        ) : null}

        {step === 3 ? (
          <>
            {firstEvent === null ? (
              <div className="mt-4">
                <EmptyState
                  icon={<ShieldCheck className="size-5" />}
                  title="No decision event yet"
                  description="Record a decision first: go back, run the snippet or send the sample decision, then return here to verify its event hash and signed checkpoint."
                  action={
                    <Button variant="secondary" size="sm" onClick={() => goToStep(2)}>
                      Back to connect agent
                    </Button>
                  }
                />
              </div>
            ) : (
              <>
                <p className="mt-2 max-w-2xl text-sm text-muted">
                  Check the first decision event in your browser: recompute its hash from the
                  canonical envelope, then confirm a signed checkpoint covers it.
                </p>
                <div className="mt-4 flex flex-wrap items-center gap-2">
                  {firstEvent.risk !== null ? (
                    <Badge tone={RISK_TONE[firstEvent.risk] ?? "neutral"}>
                      risk {firstEvent.risk}
                    </Badge>
                  ) : null}
                  <Badge tone="info">outcome {firstEvent.outcome ?? "—"}</Badge>
                  <span className="font-mono text-xs text-muted">
                    {firstEvent.decision_type ?? firstEvent.event_type}
                  </span>
                </div>
                <p className="mt-2 text-sm text-ink">
                  {firstEvent.summary ?? "No summary was recorded for this decision."}
                </p>
                <dl className="mt-4 grid gap-3 sm:grid-cols-2">
                  <SummaryTile label="Agent">{firstEvent.agent_name ?? "Unknown"}</SummaryTile>
                  <SummaryTile label="Event ID">
                    <span className="font-mono break-all">{firstEvent.event_id}</span>
                  </SummaryTile>
                  <SummaryTile label="Stream">
                    <span className="font-mono break-all">{firstEvent.stream_id}</span>
                  </SummaryTile>
                  <SummaryTile label="Chain seq">
                    #{firstEvent.seq} · recorded {formatDateTime(firstEvent.occurred_at)}
                  </SummaryTile>
                </dl>
                <div className="mt-4 flex flex-wrap items-center gap-2">
                  <Button onClick={runIntegrityCheck} disabled={verification.isFetching}>
                    {verification.isFetching
                      ? "Running integrity check…"
                      : verifyRequested
                        ? "Run check again"
                        : "Run integrity check"}
                  </Button>
                  <Button
                    variant="secondary"
                    onClick={() => void onboarding.refetch()}
                    disabled={onboarding.isFetching}
                  >
                    <RefreshCw className="size-3.5" aria-hidden="true" />
                    Refresh status
                  </Button>
                </div>

                {verification.isError ? (
                  <Alert tone="error" title="Could not run the integrity check" className="mt-4">
                    <p>{formatApiError(verification.error)}</p>
                  </Alert>
                ) : null}

                {verification.data !== undefined ? (
                  <>
                    <Alert
                      tone={verification.data.valid ? "success" : "error"}
                      title={
                        verification.data.valid ? "Event hash verified" : "Event hash mismatch"
                      }
                      className="mt-4"
                    >
                      <p>
                        {verification.data.valid
                          ? "Your browser recomputed the event hash from the canonical envelope and it matches the recorded hash."
                          : "The recomputed hash does not match the recorded event hash. Do not trust this event until an operator investigates."}
                      </p>
                    </Alert>
                    <div className="mt-3 flex flex-col gap-2">
                      <HashCopy
                        value={verification.data.detail.event_hash}
                        label="recorded event hash"
                      />
                      <HashCopy
                        value={verification.data.computed}
                        label="recomputed event hash"
                      />
                      <HashCopy
                        value={verification.data.detail.prev_hash}
                        label="previous event hash"
                      />
                    </div>
                    <p className="mt-2 text-xs text-muted">
                      Hash formula vl:event:v1 · canonicalization RFC 8785 JCS · chain seq{" "}
                      {verification.data.detail.seq}
                    </p>
                  </>
                ) : null}

                {verification.data?.valid === true ? (
                  <section
                    aria-labelledby="checkpoint-heading"
                    className="mt-5 border-t border-hairline pt-4"
                  >
                    <h3 id="checkpoint-heading" className="text-sm font-semibold text-ink">
                      Signed checkpoint
                    </h3>
                    {checkpoint === null ? (
                      <>
                        <div className="mt-2 flex flex-wrap items-center justify-between gap-2">
                          <p className="text-[13px] font-medium text-ink">
                            No signed checkpoint covers this event yet.
                          </p>
                          <Badge tone="warning" icon={<Clock className="size-3.5" />}>
                            Checkpoint pending
                          </Badge>
                        </div>
                        <p className="mt-1 text-xs text-muted">
                          The worker signs a checkpoint after 60 seconds of idle time or 1,000
                          events in the stream. You can request one now by creating a proof
                          bundle, which runs the same checkpoint signer, or run the worker in a
                          terminal.
                        </p>
                        <div className="mt-3 flex flex-wrap items-center gap-2">
                          <Button
                            variant="secondary"
                            size="sm"
                            onClick={() => requestCheckpoint.mutate()}
                            disabled={requestCheckpoint.isPending}
                          >
                            {requestCheckpoint.isPending
                              ? "Requesting signed checkpoint…"
                              : "Request signed checkpoint"}
                          </Button>
                          <Button
                            variant="ghost"
                            size="sm"
                            onClick={() => void onboarding.refetch()}
                            disabled={onboarding.isFetching}
                          >
                            <RefreshCw className="size-3.5" aria-hidden="true" />
                            Refresh status
                          </Button>
                        </div>
                        <div className="mt-2">
                          <HashCopy value="make dev-worker" label="worker command" />
                        </div>
                        {requestCheckpoint.error !== null ? (
                          <Alert tone="error" className="mt-2">
                            <p>{formatApiError(requestCheckpoint.error)}</p>
                          </Alert>
                        ) : null}
                      </>
                    ) : (
                      <div className="mt-2 rounded-md border border-verified/30 bg-verified-bg px-3 py-3">
                        <div className="flex flex-wrap items-center justify-between gap-2">
                          <p className="text-[13px] font-medium text-ink">
                            Event covered by signed checkpoint
                          </p>
                          <Badge tone="verified" icon={<CheckCircle2 className="size-3.5" />}>
                            Checkpoint signed
                          </Badge>
                        </div>
                        <dl className="mt-3 grid gap-3 sm:grid-cols-2">
                          <SummaryTile label="Checkpoint coverage">
                            seq {checkpoint.from_seq + 1}–{checkpoint.to_seq} ·{" "}
                            {checkpoint.event_count} event(s)
                          </SummaryTile>
                          <SummaryTile label="Algorithm">{checkpoint.algorithm}</SummaryTile>
                          <SummaryTile label="Signed at">
                            {formatDateTime(checkpoint.created_at)}
                          </SummaryTile>
                          <SummaryTile label="Stream">
                            <span className="font-mono break-all">{checkpoint.stream_id}</span>
                          </SummaryTile>
                        </dl>
                        <div className="mt-3 flex flex-col gap-2">
                          <HashCopy value={checkpoint.merkle_root} label="Merkle root" />
                          <HashCopy
                            value={checkpoint.checkpoint_hash}
                            label="checkpoint hash"
                          />
                        </div>
                        <div className="mt-3">
                          {proof.isPending ? (
                            <p role="status" className="text-xs text-muted">
                              Verifying Merkle inclusion proof in your browser…
                            </p>
                          ) : proof.isError ? (
                            <div className="flex flex-col items-start gap-2">
                              <Alert tone="warning" title="Inclusion proof not available yet">
                                <p>{formatApiError(proof.error)}</p>
                              </Alert>
                              <Button
                                variant="secondary"
                                size="sm"
                                onClick={() => void proof.refetch()}
                              >
                                Retry proof
                              </Button>
                            </div>
                          ) : proof.data !== undefined && proof.data.valid ? (
                            <p
                              role="status"
                              className="flex items-start gap-1.5 text-[13px] font-medium text-verified"
                            >
                              <CheckCircle2
                                className="mt-0.5 size-4 shrink-0"
                                aria-hidden="true"
                              />
                              <span>
                                Merkle inclusion verified in your browser (leaf{" "}
                                {proof.data.response.index + 1} of {proof.data.response.tree_size}).
                              </span>
                            </p>
                          ) : proof.data !== undefined ? (
                            <Alert tone="error" title="Merkle inclusion mismatch">
                              <p>
                                The inclusion proof did not match the checkpoint Merkle root. Do
                                not trust this checkpoint.
                              </p>
                            </Alert>
                          ) : null}
                        </div>
                        <div className="mt-2 flex flex-wrap gap-2">
                          <Button
                            variant="ghost"
                            size="sm"
                            onClick={() => void onboarding.refetch()}
                            disabled={onboarding.isFetching}
                          >
                            <RefreshCw className="size-3.5" aria-hidden="true" />
                            Refresh checkpoint status
                          </Button>
                        </div>
                      </div>
                    )}
                  </section>
                ) : null}
              </>
            )}

            <div className="mt-6 flex flex-wrap items-center justify-between gap-3 border-t border-hairline pt-4">
              <Button variant="ghost" onClick={() => goToStep(2)}>
                <ChevronLeft className="size-4" aria-hidden="true" />
                Back
              </Button>
              <div className="flex flex-col items-end gap-1">
                <Button
                  onClick={() => goToStep(4)}
                  disabled={verification.data?.valid !== true}
                  aria-describedby={
                    verification.data?.valid === true ? undefined : "invite-step-hint"
                  }
                >
                  Continue to invite team
                  <ChevronRight className="size-4" aria-hidden="true" />
                </Button>
                {verification.data?.valid !== true ? (
                  <p id="invite-step-hint" className="text-xs text-muted">
                    Run a successful integrity check to continue.
                  </p>
                ) : null}
              </div>
            </div>
          </>
        ) : null}

        {step === 4 ? (
          <>
            <p className="mt-2 max-w-2xl text-sm text-muted">
              Invite teammates so reviewers and auditors can inspect the evidence. You can send
              invitations now or finish setup and invite people later.
            </p>
            <div className="mt-4 grid gap-4 lg:grid-cols-2">
              <Card
                title="Invite a teammate"
                description="They will receive a single-use link to join this workspace."
              >
                <form
                  className="flex flex-col gap-4"
                  onSubmit={(event) => {
                    event.preventDefault();
                    setInviteSuccess(null);
                    sendInvitation.mutate({ email: inviteEmail.trim(), role: inviteRole });
                  }}
                >
                  <Input
                    label="Teammate email"
                    type="email"
                    name="teammate-email"
                    autoComplete="off"
                    placeholder="teammate@company.com"
                    value={inviteEmail}
                    onChange={(event) => setInviteEmail(event.target.value)}
                    required
                  />
                  <div className="flex flex-col gap-1.5">
                    <label
                      htmlFor={roleSelectId}
                      className="text-[13px] font-medium text-ink"
                    >
                      Role
                    </label>
                    <select
                      id={roleSelectId}
                      value={inviteRole}
                      onChange={(event) => setInviteRole(event.target.value)}
                      className="vl-transition h-9 w-full rounded-md border border-hairline bg-surface px-3 text-sm text-ink hover:border-hairline-strong"
                    >
                      {INVITE_ROLES.map((role) => (
                        <option key={role.value} value={role.value}>
                          {role.label}
                        </option>
                      ))}
                    </select>
                  </div>
                  <div>
                    <Button type="submit" disabled={sendInvitation.isPending}>
                      <Mail className="size-3.5" aria-hidden="true" />
                      {sendInvitation.isPending ? "Sending invitation…" : "Send invitation"}
                    </Button>
                  </div>
                  {sendInvitation.error !== null ? (
                    <Alert tone="error">
                      <p>{formatApiError(sendInvitation.error)}</p>
                    </Alert>
                  ) : null}
                  {inviteSuccess !== null ? (
                    <Alert tone="success" title="Invitation sent">
                      <p>{inviteSuccess}</p>
                    </Alert>
                  ) : null}
                </form>
              </Card>

              <Card title="Invitations in this workspace">
                {invitations.isPending ? (
                  <p role="status" className="text-[13px] text-muted">
                    Loading invitations…
                  </p>
                ) : invitations.isError ? (
                  <p className="text-xs text-muted">
                    Could not load invitations: {formatApiError(invitations.error)}
                  </p>
                ) : pendingInvitations.length === 0 ? (
                  <p className="flex items-start gap-2 text-[13px] text-muted">
                    <Users className="mt-0.5 size-4 shrink-0" aria-hidden="true" />
                    No pending invitations yet. Invite a teammate with the form to the left.
                  </p>
                ) : (
                  <ul className="flex flex-col divide-y divide-hairline">
                    {pendingInvitations.map((invitation) => (
                      <li key={invitation.id} className="flex flex-col gap-0.5 py-2 first:pt-0">
                        <span className="text-[13px] font-medium break-all text-ink">
                          {invitation.email}
                        </span>
                        <span className="text-xs text-muted">
                          {invitation.role} · expires {formatDateTime(invitation.expires_at)}
                        </span>
                      </li>
                    ))}
                  </ul>
                )}
              </Card>
            </div>

            <div className="mt-4 rounded-md border border-hairline bg-paper px-4 py-3">
              <div className="flex items-start gap-2.5">
                <Fingerprint className="mt-0.5 size-4 shrink-0 text-muted" aria-hidden="true" />
                <div>
                  <h3 className="text-sm font-semibold text-ink">Finish workspace setup</h3>
                  <p className="mt-0.5 text-[13px] text-muted">
                    Mark onboarding complete and open the console. Your first decision event and
                    checkpoint stay in the ledger.
                  </p>
                </div>
              </div>
              {complete.error !== null ? (
                <Alert tone="error" className="mt-3">
                  <p>{formatApiError(complete.error)}</p>
                </Alert>
              ) : null}
            </div>

            <div className="mt-6 flex flex-wrap items-center justify-between gap-3 border-t border-hairline pt-4">
              <Button variant="ghost" onClick={() => goToStep(3)}>
                <ChevronLeft className="size-4" aria-hidden="true" />
                Back
              </Button>
              <Button onClick={() => complete.mutate()} disabled={complete.isPending}>
                {complete.isPending ? "Finishing setup…" : "Finish setup"}
              </Button>
            </div>
          </>
        ) : null}
      </section>
    </div>
  );
}
