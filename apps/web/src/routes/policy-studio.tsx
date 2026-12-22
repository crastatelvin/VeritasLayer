import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useParams } from "@tanstack/react-router";
import {
  AlertTriangle,
  ArrowLeftRight,
  FlaskConical,
  Play,
  RotateCcw,
  Save,
  ShieldCheck,
} from "lucide-react";
import { useMemo, useState } from "react";

import { Badge, type BadgeTone } from "../components/ui/Badge";
import { Button } from "../components/ui/Button";
import { EmptyState } from "../components/ui/EmptyState";
import { Input } from "../components/ui/Input";
import { cn } from "../lib/cn";
import { ApiError } from "../lib/api";
import { diffLines } from "../lib/diff";
import { formatDateTime } from "../lib/format";
import {
  activatePolicy,
  createPolicyVersion,
  fetchPolicy,
  fetchSimulation,
  retirePolicy,
  rollbackPolicy,
  simulatePolicy,
  type PolicyVersion,
  type SimulationInput,
  type SimulationView,
} from "../lib/policies";

const CONTEXT_EXAMPLE = JSON.stringify(
  {
    agent: { name: "refund-agent", version: "1.2.0", risk_class: "high" },
    decision: {
      type: "refund",
      outcome: "refund",
      amount_usd: 900,
      attributes: { channel: "web" },
    },
    actor: { id: "user-1", role: "support" },
    environment: "production",
    request: { ticket: "T-1" },
  },
  null,
  2,
);

const STATUS_TONE: Record<PolicyVersion["status"], BadgeTone> = {
  draft: "info",
  active: "verified",
  retired: "neutral",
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

function useSimulationRunner(policyId: string) {
  const [pollId, setPollId] = useState<string | null>(null);
  const mutation = useMutation({
    mutationFn: (input: SimulationInput) => simulatePolicy(policyId, input),
    onSuccess: (view) => {
      setPollId(view.status === "completed" || view.status === "failed" ? null : view.id);
    },
  });
  const poll = useQuery({
    queryKey: ["simulation", policyId, pollId],
    queryFn: ({ signal }) => fetchSimulation(policyId, pollId ?? "", signal),
    enabled: pollId !== null,
    refetchInterval: (query) => {
      const status = query.state.data?.status;
      return status === "completed" || status === "failed" ? false : 1000;
    },
  });
  const view = pollId !== null ? (poll.data ?? mutation.data) : mutation.data;
  function run(input: SimulationInput) {
    setPollId(null);
    mutation.mutate(input);
  }
  return { run, view, error: mutation.error, pending: mutation.isPending };
}

function Distribution({ label, counts }: { label: string; counts: Record<string, number> }) {
  const total = Object.values(counts).reduce((sum, count) => sum + count, 0);
  return (
    <div>
      <h3 className="text-xs font-medium tracking-wide text-muted uppercase">{label}</h3>
      {total === 0 ? (
        <p className="mt-1 text-[13px] text-muted">No decisions evaluated.</p>
      ) : (
        <ul className="mt-2 flex flex-col gap-1.5">
          {Object.entries(counts).map(([action, count]) => (
            <li
              key={action}
              className="grid grid-cols-[7.5rem_2.5rem_1fr] items-center gap-2 text-[13px]"
            >
              <span className="text-ink">{action}</span>
              <span className="text-right font-mono text-muted">{count}</span>
              <span aria-hidden="true" className="h-1.5 overflow-hidden rounded-full bg-raised">
                <span
                  className="block h-full rounded-full bg-verdict/60"
                  style={{ width: `${Math.round((count / total) * 100)}%` }}
                />
              </span>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

function SimulationOutput({
  view,
  empty,
  label,
}: {
  view: SimulationView | undefined;
  empty: string;
  label: string;
}) {
  if (view === undefined) {
    return <p className="text-[13px] text-muted">{empty}</p>;
  }
  if (view.status === "failed") {
    return (
      <p role="alert" className="text-[13px] font-medium text-blocked">
        {view.error ?? "Simulation failed."}
      </p>
    );
  }
  if (view.result === null) {
    return (
      <p role="status" className="text-[13px] text-muted">
        Simulation {view.status}… polling for the worker result.
      </p>
    );
  }
  const result = view.result;
  const first = result.samples[0];
  return (
    <div className="flex flex-col gap-4">
      <p className="text-[13px] text-ink">
        <strong>{result.decisions}</strong> decision(s) evaluated ·{" "}
        <strong>{result.changed}</strong> changed
        {result.truncated ? (
          <span className="text-muted"> · truncated at the decision limit</span>
        ) : null}
      </p>
      <div className="grid gap-4 sm:grid-cols-2">
        <Distribution label="Current active policies" counts={result.action_distribution.baseline} />
        <Distribution
          label={`With version ${result.version}`}
          counts={result.action_distribution.candidate}
        />
      </div>

      {result.decisions === 1 && first !== undefined ? (
        <div
          role="group"
          aria-label={`${label} policy outcomes`}
          tabIndex={0}
          className="overflow-x-auto"
        >
          <table className="w-full text-left text-[13px]">
            <caption className="sr-only">Policy outcomes for the evaluated context</caption>
            <thead className="text-xs text-muted">
              <tr className="border-b border-hairline">
                <th className="py-1.5 pr-3 font-medium">Policy</th>
                <th className="py-1.5 pr-3 font-medium">Version</th>
                <th className="py-1.5 pr-3 font-medium">Action</th>
                <th className="py-1.5 pr-3 font-medium">Match</th>
                <th className="py-1.5 font-medium">Reasons</th>
              </tr>
            </thead>
            <tbody>
              {first.after_results.map((outcome) => (
                <tr
                  key={outcome.policy_id}
                  className="border-b border-hairline last:border-0"
                >
                  <td className="py-1.5 pr-3 font-mono text-xs text-ink">{outcome.policy_id}</td>
                  <td className="py-1.5 pr-3">v{outcome.version}</td>
                  <td className="py-1.5 pr-3">{outcome.action}</td>
                  <td className="py-1.5 pr-3">{outcome.matched ? "matched" : "not matched"}</td>
                  <td className="py-1.5 text-muted">
                    {outcome.reasons.join(", ") || "—"}
                    {outcome.error !== undefined ? ` (${outcome.error})` : ""}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : null}

      {result.changed_decisions.length > 0 ? (
        <details>
          <summary className="cursor-pointer text-[13px] font-medium text-ink">
            Changed decisions ({result.changed})
          </summary>
          <div
            role="group"
            aria-label={`${label} changed decisions`}
            tabIndex={0}
            className="mt-2 overflow-x-auto"
          >
            <table className="w-full text-left text-[13px]">
              <caption className="sr-only">Decisions whose action changed</caption>
              <thead className="text-xs text-muted">
                <tr className="border-b border-hairline">
                  <th className="py-1.5 pr-3 font-medium">Decision</th>
                  <th className="py-1.5 pr-3 font-medium">Before</th>
                  <th className="py-1.5 font-medium">After</th>
                </tr>
              </thead>
              <tbody>
                {result.changed_decisions.map((row, index) => (
                  <tr key={`${row.decision_id ?? "context"}-${index}`} className="border-b border-hairline last:border-0">
                    <td className="py-1.5 pr-3 font-mono text-xs text-ink">
                      {row.decision_id ?? "ad-hoc context"}
                    </td>
                    <td className="py-1.5 pr-3">{row.before}</td>
                    <td className="py-1.5">{row.after}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </details>
      ) : null}
    </div>
  );
}

function DiffPanel({
  beforeLabel,
  beforeText,
  afterLabel,
  afterText,
}: {
  beforeLabel: string;
  beforeText: string;
  afterLabel: string;
  afterText: string;
}) {
  const lines = useMemo(() => diffLines(beforeText, afterText), [beforeText, afterText]);
  const changed = lines.filter((line) => line.kind !== "unchanged").length;
  return (
    <section aria-labelledby="diff-heading" className="flex flex-col">
      <h3 id="diff-heading" className="text-sm font-semibold text-ink">
        Version diff
      </h3>
      <p className="text-xs text-muted">
        {beforeLabel} → {afterLabel} · {changed} changed line(s)
      </p>
      {changed === 0 ? (
        <p className="mt-2 text-[13px] text-muted">The two specs are identical.</p>
      ) : (
        <ol
          tabIndex={0}
          aria-label="Version diff lines"
          className="mt-2 max-h-80 overflow-auto rounded-md border border-hairline bg-raised py-1 font-mono text-[12px] leading-5"
        >
          {lines.map((line, index) => (
            <li
              key={index}
              className={cn(
                "flex gap-2 px-2",
                line.kind === "added" && "bg-verified-bg text-verified",
                line.kind === "removed" && "bg-blocked-bg text-blocked",
              )}
            >
              <span className="w-4 shrink-0 select-none" aria-hidden="true">
                {line.kind === "added" ? "+" : line.kind === "removed" ? "-" : " "}
              </span>
              <span className="w-8 shrink-0 text-right text-muted" aria-hidden="true">
                {line.kind === "removed" ? line.oldLine : line.newLine}
              </span>
              <span className="sr-only">
                {line.kind === "added" ? "Added" : line.kind === "removed" ? "Removed" : "Unchanged"}
                :{" "}
              </span>
              <span className="break-all whitespace-pre-wrap">{line.text === "" ? " " : line.text}</span>
            </li>
          ))}
        </ol>
      )}
    </section>
  );
}

export function PolicyStudioPage() {
  const { policyId } = useParams({ from: "/policies/$policyId" });
  const queryClient = useQueryClient();
  const [selectedVersion, setSelectedVersion] = useState<number | null>(null);
  const [editor, setEditor] = useState<{ versionKey: string; text: string } | null>(null);
  const [testText, setTestText] = useState(CONTEXT_EXAMPLE);
  const [testError, setTestError] = useState<string | null>(null);
  const [sinceText, setSinceText] = useState("");
  const [untilText, setUntilText] = useState("");
  const [rangeLimit, setRangeLimit] = useState("200");

  const detail = useQuery({
    queryKey: ["policy", policyId],
    queryFn: ({ signal }) => fetchPolicy(policyId, signal),
  });
  const data = detail.data;
  const selected: PolicyVersion | undefined =
    data?.versions.find((version) => version.version === selectedVersion) ??
    data?.versions[data.versions.length - 1];
  const active = data?.versions.find((version) => version.status === "active");
  const selectedKey = selected ? `${policyId}:${selected.version}` : null;
  const editorText =
    editor !== null && editor.versionKey === selectedKey
      ? editor.text
      : selected
        ? JSON.stringify(selected.spec, null, 2)
        : "";

  const tester = useSimulationRunner(policyId);
  const ranger = useSimulationRunner(policyId);

  function invalidate() {
    void queryClient.invalidateQueries({ queryKey: ["policy", policyId] });
    void queryClient.invalidateQueries({ queryKey: ["policies"] });
  }

  const saveVersion = useMutation({
    mutationFn: (yaml: string) => createPolicyVersion(policyId, { yaml }),
    onSuccess: (policy) => {
      setSelectedVersion(policy.current_version);
      setEditor(null);
      invalidate();
    },
  });
  const activate = useMutation({
    mutationFn: (version: number) => activatePolicy(policyId, version),
    onSuccess: invalidate,
  });
  const retire = useMutation({
    mutationFn: (version: number) => retirePolicy(policyId, version),
    onSuccess: invalidate,
  });
  const rollback = useMutation({
    mutationFn: (version: number) => rollbackPolicy(policyId, version),
    onSuccess: invalidate,
  });

  function runTest() {
    setTestError(null);
    let parsed: unknown;
    try {
      parsed = JSON.parse(testText);
    } catch {
      setTestError("The context must be valid JSON.");
      return;
    }
    if (typeof parsed !== "object" || parsed === null || Array.isArray(parsed)) {
      setTestError("The context must be a JSON object.");
      return;
    }
    tester.run({
      version: selected?.version,
      context: parsed as Record<string, unknown>,
    });
  }

  function runRange() {
    const input: SimulationInput = { version: selected?.version };
    const limit = Number(rangeLimit);
    if (Number.isFinite(limit) && limit > 0) {
      input.limit = Math.floor(limit);
    }
    if (sinceText !== "") {
      input.since = sinceText;
    }
    if (untilText !== "") {
      input.until = untilText;
    }
    ranger.run(input);
  }

  const actionError = errorMessage(
    activate.error ?? retire.error ?? rollback.error ?? saveVersion.error,
  );

  if (detail.isPending) {
    return (
      <p role="status" className="text-sm text-muted">
        Loading policy…
      </p>
    );
  }
  if (detail.isError || data === undefined) {
    return (
      <div className="flex items-start gap-2.5 rounded-lg border border-warning/30 bg-warning-bg px-4 py-3 text-sm">
        <AlertTriangle className="mt-0.5 size-4 shrink-0 text-warning" aria-hidden="true" />
        <div>
          <p className="font-medium text-ink">Could not load the policy</p>
          <p className="text-[13px] text-muted">{errorMessage(detail.error) ?? "Unknown error."}</p>
        </div>
      </div>
    );
  }

  return (
    <div className="flex flex-col gap-5">
      <header className="flex flex-col gap-3 border-b border-hairline pb-5 sm:flex-row sm:items-end sm:justify-between">
        <div className="min-w-0">
          <p className="mb-1 text-xs font-medium tracking-wide text-muted uppercase">Policy Studio</p>
          <h1 className="flex flex-wrap items-center gap-2 text-2xl font-semibold tracking-tight text-ink">
            {data.name}
            {active !== undefined ? (
              <Badge tone="verified">active v{active.version}</Badge>
            ) : (
              <Badge tone="neutral">not active</Badge>
            )}
          </h1>
          <p className="mt-1 font-mono text-xs text-muted">{data.id}</p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {selected?.status === "draft" ? (
            <Button
              onClick={() => activate.mutate(selected.version)}
              disabled={activate.isPending}
            >
              <ShieldCheck className="size-4" aria-hidden="true" />
              {activate.isPending ? "Activating…" : `Activate v${selected.version}`}
            </Button>
          ) : null}
          {active !== undefined ? (
            <Button
              variant="secondary"
              onClick={() => retire.mutate(active.version)}
              disabled={retire.isPending}
            >
              Retire v{active.version}
            </Button>
          ) : null}
        </div>
      </header>

      {actionError !== null ? (
        <p role="alert" className="rounded-md border border-blocked/30 bg-blocked-bg px-3 py-2 text-[13px] font-medium text-blocked">
          {actionError}
        </p>
      ) : null}

      <section aria-labelledby="versions-heading" className="rounded-lg border border-hairline bg-surface p-4 shadow-elev-1">
        <h2 id="versions-heading" className="text-sm font-semibold text-ink">
          Versions
        </h2>
        <div role="region" aria-label="Policy versions" tabIndex={0} className="mt-2 overflow-x-auto">
          <table className="w-full text-left text-[13px]">
            <caption className="sr-only">Policy version history</caption>
            <thead className="text-xs text-muted">
              <tr className="border-b border-hairline">
                <th className="py-1.5 pr-3 font-medium">Version</th>
                <th className="py-1.5 pr-3 font-medium">Status</th>
                <th className="py-1.5 pr-3 font-medium">Created</th>
                <th className="py-1.5 pr-3 font-medium">Activated</th>
                <th className="py-1.5 font-medium">Actions</th>
              </tr>
            </thead>
            <tbody>
              {data.versions.map((version) => (
                <tr
                  key={version.id}
                  className={cn(
                    "border-b border-hairline last:border-0",
                    selected?.version === version.version && "bg-raised",
                  )}
                >
                  <td className="py-1.5 pr-3">
                    <button
                      type="button"
                      aria-pressed={selected?.version === version.version}
                      onClick={() => setSelectedVersion(version.version)}
                      className="rounded font-mono text-xs font-medium text-ink underline-offset-2 hover:underline"
                    >
                      v{version.version}
                    </button>
                  </td>
                  <td className="py-1.5 pr-3">
                    <Badge tone={STATUS_TONE[version.status]}>{version.status}</Badge>
                  </td>
                  <td className="py-1.5 pr-3 text-muted">{formatDateTime(version.created_at)}</td>
                  <td className="py-1.5 pr-3 text-muted">
                    {version.activated_at === null ? "—" : formatDateTime(version.activated_at)}
                  </td>
                  <td className="py-1.5">
                    {version.status === "retired" ? (
                      <Button
                        size="sm"
                        variant="ghost"
                        onClick={() => rollback.mutate(version.version)}
                        disabled={rollback.isPending}
                      >
                        <RotateCcw className="size-3.5" aria-hidden="true" /> Roll back
                      </Button>
                    ) : null}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>

      <div className="grid gap-4 xl:grid-cols-2">
        <section aria-labelledby="editor-heading" className="rounded-lg border border-hairline bg-surface p-4 shadow-elev-1">
          <h2 id="editor-heading" className="text-sm font-semibold text-ink">
            Editor{selected ? ` · source v${selected.version}` : ""}
          </h2>
          <p className="text-xs text-muted">
            Saving creates a new draft version; activated versions are never edited.
          </p>
          <label htmlFor="policy-editor" className="mt-3 block text-[13px] font-medium text-ink">
            Policy document (YAML or JSON)
          </label>
          <textarea
            id="policy-editor"
            value={editorText}
            onChange={(event) =>
              setEditor({ versionKey: selectedKey ?? "", text: event.target.value })
            }
            rows={16}
            spellCheck={false}
            className="mt-1 w-full rounded-md border border-hairline bg-raised px-3 py-2 font-mono text-[13px] text-ink"
          />
          <div className="mt-3">
            <Button
              onClick={() => saveVersion.mutate(editorText)}
              disabled={saveVersion.isPending || editorText.trim() === ""}
            >
              <Save className="size-4" aria-hidden="true" />
              {saveVersion.isPending ? "Saving…" : "Save as new version"}
            </Button>
          </div>
        </section>

        <DiffPanel
          beforeLabel={active !== undefined ? `active v${active.version}` : "no active version"}
          beforeText={JSON.stringify(active?.spec ?? {}, null, 2)}
          afterLabel={selected ? `v${selected.version}` : "no version"}
          afterText={JSON.stringify(selected?.spec ?? {}, null, 2)}
        />
      </div>

      <div className="grid gap-4 xl:grid-cols-2">
        <section aria-labelledby="test-heading" className="rounded-lg border border-hairline bg-surface p-4 shadow-elev-1">
          <h2 id="test-heading" className="flex items-center gap-2 text-sm font-semibold text-ink">
            <FlaskConical className="size-4" aria-hidden="true" /> Test panel
          </h2>
          <p className="text-xs text-muted">
            Evaluate the selected version against one hand-written context. No ledger event is
            written.
          </p>
          <label htmlFor="test-context" className="mt-3 block text-[13px] font-medium text-ink">
            Evaluation context (JSON)
          </label>
          <textarea
            id="test-context"
            value={testText}
            onChange={(event) => setTestText(event.target.value)}
            rows={10}
            spellCheck={false}
            className="mt-1 w-full rounded-md border border-hairline bg-raised px-3 py-2 font-mono text-[13px] text-ink"
          />
          {testError !== null ? (
            <p role="alert" className="mt-2 text-[13px] font-medium text-blocked">
              {testError}
            </p>
          ) : null}
          <div className="mt-3">
            <Button onClick={runTest} disabled={tester.pending}>
              <Play className="size-4" aria-hidden="true" />
              {tester.pending ? "Running…" : "Run test"}
            </Button>
          </div>
          <div className="mt-4 border-t border-hairline pt-3">
            <SimulationOutput
              view={tester.view}
              empty="Run a test to see per-policy outcomes."
              label="Test"
            />
          </div>
        </section>

        <section aria-labelledby="dryrun-heading" className="rounded-lg border border-hairline bg-surface p-4 shadow-elev-1">
          <h2 id="dryrun-heading" className="flex items-center gap-2 text-sm font-semibold text-ink">
            <ArrowLeftRight className="size-4" aria-hidden="true" /> Dry-run over history
          </h2>
          <p className="text-xs text-muted">
            Replay stored decisions through the active set and the selected version. Large ranges
            run as a background job.
          </p>
          <div className="mt-3 grid gap-2 sm:grid-cols-2">
            <Input
              label="Since"
              type="datetime-local"
              value={sinceText}
              onChange={(event) => setSinceText(event.target.value)}
            />
            <Input
              label="Until"
              type="datetime-local"
              value={untilText}
              onChange={(event) => setUntilText(event.target.value)}
            />
            <Input
              label="Decision limit"
              type="number"
              min={1}
              max={2000}
              value={rangeLimit}
              onChange={(event) => setRangeLimit(event.target.value)}
            />
          </div>
          <div className="mt-3">
            <Button onClick={runRange} disabled={ranger.pending}>
              <Play className="size-4" aria-hidden="true" />
              {ranger.pending ? "Simulating…" : "Run dry-run"}
            </Button>
          </div>
          <div className="mt-4 border-t border-hairline pt-3">
            <SimulationOutput
              view={ranger.view}
              empty="Run a dry-run to compare against history."
              label="Dry-run"
            />
          </div>
        </section>
      </div>

      {data.versions.length === 0 ? (
        <EmptyState
          icon={<ShieldCheck className="size-5" />}
          title="No versions"
          description="This policy has no versions yet."
        />
      ) : null}
    </div>
  );
}
