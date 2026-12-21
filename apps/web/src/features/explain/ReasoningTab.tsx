import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  AlertTriangle,
  CheckCircle2,
  CircleHelp,
  RefreshCw,
  Sparkles,
  XCircle,
} from "lucide-react";
import { Fragment, useState } from "react";

import { Badge } from "../../components/ui/Badge";
import { Button } from "../../components/ui/Button";
import { EmptyState } from "../../components/ui/EmptyState";
import { cn } from "../../lib/cn";
import { formatDateTime } from "../../lib/format";
import {
  fetchExplanation,
  fetchExplanations,
  generateExplanation,
  type ExplanationDetail,
} from "./api";
import { EvidenceGraph } from "./EvidenceGraph";

const EV_ID = /ev_[0-9a-f]{12}/g;

function modeLabel(mode: string): string {
  switch (mode) {
    case "template":
      return "Template (deterministic)";
    case "llm_structural":
      return "AI · structural verification";
    case "llm_verified":
      return "AI · entailment verified";
    case "abstained":
      return "Abstained";
    default:
      return mode;
  }
}

function ProvenanceBadge({ mode }: { mode: string }) {
  if (mode.startsWith("llm")) {
    return (
      <Badge tone="inferred" icon={<Sparkles className="size-3.5" />}>
        AI-generated
      </Badge>
    );
  }
  if (mode === "abstained") {
    return (
      <Badge tone="warning" icon={<AlertTriangle className="size-3.5" />}>
        Abstained
      </Badge>
    );
  }
  return <Badge tone="neutral">Template</Badge>;
}

function CitationText({
  text,
  selected,
  onSelect,
}: {
  text: string;
  selected: string | null;
  onSelect: (id: string) => void;
}) {
  const parts = text.split(EV_ID);
  const refs = text.match(EV_ID) ?? [];
  return (
    <span>
      {parts.map((part, index) => (
        <Fragment key={`${index}-${part.slice(0, 8)}`}>
          {part}
          {index < refs.length ? (
            <button
              type="button"
              onClick={() => onSelect(refs[index] ?? "")}
              aria-pressed={selected === refs[index]}
              className={cn(
                "vl-transition mx-0.5 inline-flex rounded-sm border px-1 font-mono text-[11px]",
                selected === refs[index]
                  ? "border-verdict bg-verdict-bg text-verdict"
                  : "border-hairline bg-raised text-muted hover:border-verdict hover:text-verdict",
              )}
            >
              {refs[index]}
            </button>
          ) : null}
        </Fragment>
      ))}
    </span>
  );
}

function VerificationBadge({
  detail,
  stepIndex,
  claim,
}: {
  detail: ExplanationDetail;
  stepIndex: number;
  claim: string;
}) {
  const steps = detail.verification.steps ?? [];
  const structural = steps.find((step) => step.step === stepIndex);
  const entailment = steps.find((step) => step.claim === claim && step.verdict !== undefined);
  return (
    <span className="inline-flex flex-wrap items-center gap-1.5">
      {structural !== undefined ? (
        structural.valid ? (
          <Badge tone="verified" icon={<CheckCircle2 className="size-3.5" />}>
            cited
          </Badge>
        ) : (
          <Badge tone="blocked" icon={<XCircle className="size-3.5" />}>
            uncited
          </Badge>
        )
      ) : null}
      {entailment !== undefined ? (
        entailment.verdict === "supports" ? (
          <Badge tone="verified" icon={<CheckCircle2 className="size-3.5" />}>
            entailed
          </Badge>
        ) : (
          <Badge tone="warning" icon={<CircleHelp className="size-3.5" />}>
            {entailment.verdict}
          </Badge>
        )
      ) : null}
    </span>
  );
}

export function ReasoningTab({ decisionId }: { decisionId: string }) {
  const queryClient = useQueryClient();
  const [selectedVersion, setSelectedVersion] = useState<string | null>(null);
  const [selectedEvidence, setSelectedEvidence] = useState<string | null>(null);

  const versions = useQuery({
    queryKey: ["explanations", decisionId],
    queryFn: ({ signal }) => fetchExplanations(decisionId, signal),
  });
  const activeId = selectedVersion ?? versions.data?.[0]?.id ?? null;
  const detail = useQuery({
    queryKey: ["explanation", activeId],
    queryFn: ({ signal }) => fetchExplanation(activeId ?? "", signal),
    enabled: activeId !== null,
  });
  const generate = useMutation({
    mutationFn: (force: boolean) => generateExplanation(decisionId, force),
    onSuccess: (created) => {
      setSelectedVersion(created.id);
      queryClient.setQueryData(["explanation", created.id], created);
      void queryClient.invalidateQueries({ queryKey: ["explanations", decisionId] });
    },
  });

  if (versions.isPending) {
    return (
      <p role="status" className="text-sm text-muted">
        Loading explanations…
      </p>
    );
  }
  if (versions.isError) {
    return (
      <div className="flex items-start gap-2.5 rounded-lg border border-warning/30 bg-warning-bg px-4 py-3 text-sm">
        <AlertTriangle className="mt-0.5 size-4 shrink-0 text-warning" aria-hidden="true" />
        <div>
          <p className="font-medium text-ink">Could not load explanations</p>
          <p className="text-[13px] text-muted">
            {versions.error instanceof Error ? versions.error.message : "Unexpected error."}
          </p>
          <div className="mt-2">
            <Button variant="secondary" size="sm" onClick={() => void versions.refetch()}>
              Retry
            </Button>
          </div>
        </div>
      </div>
    );
  }

  const explanation = detail.data;
  const entries = explanation?.verification.evidence_index ?? [];

  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex flex-wrap items-center gap-2">
          {explanation !== undefined ? (
            <>
              <ProvenanceBadge mode={explanation.generation_mode} />
              <span className="text-xs text-muted">
                {explanation.provider} · {explanation.model} · prompt {explanation.prompt_version}
              </span>
              {(versions.data?.length ?? 0) > 1 ? (
                <select
                  aria-label="Explanation version"
                  className="h-8 rounded-md border border-hairline bg-surface px-2 text-xs text-ink"
                  value={activeId ?? ""}
                  onChange={(event) => setSelectedVersion(event.target.value)}
                >
                  {versions.data?.map((version) => (
                    <option key={version.id} value={version.id}>
                      {modeLabel(version.generation_mode)} · {formatDateTime(version.created_at)} ·{" "}
                      {version.status}
                    </option>
                  ))}
                </select>
              ) : null}
            </>
          ) : null}
        </div>
        <Button
          variant="secondary"
          size="sm"
          onClick={() => generate.mutate(true)}
          disabled={generate.isPending || explanation === undefined}
        >
          <RefreshCw className={cn("size-3.5", generate.isPending && "animate-spin")} aria-hidden="true" />
          {generate.isPending ? "Regenerating…" : "Regenerate"}
        </Button>
      </div>

      {generate.isError ? (
        <p role="alert" className="text-[13px] text-blocked">
          Could not generate an explanation:{" "}
          {generate.error instanceof Error ? generate.error.message : "unexpected error"}
        </p>
      ) : null}

      {(versions.data?.length ?? 0) === 0 ? (
        <EmptyState
          icon={<Sparkles className="size-5" />}
          title="No explanation yet"
          description="Explanations are derived artifacts: they cite evidence IDs from the ledger and never change the recorded decision. Zero-key environments use the deterministic template."
          action={
            <Button size="sm" onClick={() => generate.mutate(false)} disabled={generate.isPending}>
              {generate.isPending ? "Generating…" : "Generate explanation"}
            </Button>
          }
        />
      ) : detail.isPending ? (
        <p role="status" className="text-sm text-muted">
          Loading explanation…
        </p>
      ) : detail.isError ? (
        <p role="alert" className="text-[13px] text-blocked">
          Could not load the explanation:{" "}
          {detail.error instanceof Error ? detail.error.message : "unexpected error"}
        </p>
      ) : explanation !== undefined ? (
        <div className="grid gap-4 xl:grid-cols-[minmax(0,1.35fr)_minmax(0,1fr)]">
          <div className="flex flex-col gap-4">
            {explanation.output.abstain ? (
              <div className="flex items-start gap-2.5 rounded-lg border border-warning/30 bg-warning-bg px-4 py-3 text-sm">
                <AlertTriangle className="mt-0.5 size-4 shrink-0 text-warning" aria-hidden="true" />
                <div>
                  <p className="font-medium text-ink">The system abstained</p>
                  <p className="text-[13px] text-muted">
                    {explanation.output.abstain_reason ?? "The evidence was insufficient."} Only the
                    deterministic skeleton is shown; no speculative prose is generated.
                  </p>
                </div>
              </div>
            ) : null}

            <section className="rounded-lg border border-hairline bg-surface p-4 shadow-elev-1">
              <div className="flex items-center justify-between gap-2">
                <h2 className="text-sm font-semibold text-ink">Summary</h2>
                <span className="text-xs text-muted">
                  citation coverage{" "}
                  {explanation.verification.citation_coverage !== undefined
                    ? `${Math.round(explanation.verification.citation_coverage * 100)}%`
                    : "n/a"}
                </span>
              </div>
              <p className="mt-2 text-sm text-ink">
                <CitationText
                  text={explanation.output.summary}
                  selected={selectedEvidence}
                  onSelect={setSelectedEvidence}
                />
              </p>
            </section>

            <section className="rounded-lg border border-hairline bg-surface p-4 shadow-elev-1">
              <h2 className="text-sm font-semibold text-ink">Reasoning steps</h2>
              {explanation.output.reasoning_steps.length === 0 ? (
                <p className="mt-2 text-[13px] text-muted">No reasoning steps.</p>
              ) : (
                <ol className="mt-3 flex flex-col gap-3">
                  {explanation.output.reasoning_steps.map((step, index) => (
                    <li
                      key={`${index}-${step.claim.slice(0, 24)}`}
                      className="rounded-md border border-hairline bg-paper px-3 py-2.5"
                    >
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="font-mono text-xs text-muted">{index + 1}</span>
                        <Badge tone={step.support === "direct" ? "verified" : "inferred"}>
                          {step.support}
                        </Badge>
                        <VerificationBadge detail={explanation} stepIndex={index} claim={step.claim} />
                      </div>
                      <p className="mt-1.5 text-[13px] text-ink">
                        <CitationText
                          text={step.claim}
                          selected={selectedEvidence}
                          onSelect={setSelectedEvidence}
                        />
                      </p>
                      <div className="mt-1.5 flex flex-wrap gap-1">
                        {step.evidence_refs.map((ref) => (
                          <button
                            key={ref}
                            type="button"
                            onClick={() => setSelectedEvidence(ref)}
                            aria-pressed={selectedEvidence === ref}
                            className={cn(
                              "vl-transition rounded-sm border px-1.5 py-0.5 font-mono text-[11px]",
                              selectedEvidence === ref
                                ? "border-verdict bg-verdict-bg text-verdict"
                                : "border-hairline bg-surface text-muted hover:border-verdict hover:text-verdict",
                            )}
                          >
                            {ref}
                          </button>
                        ))}
                      </div>
                    </li>
                  ))}
                </ol>
              )}
            </section>

            {explanation.output.missing_evidence.length > 0 ? (
              <section className="rounded-lg border border-hairline bg-surface p-4 shadow-elev-1">
                <h2 className="text-sm font-semibold text-ink">Missing evidence</h2>
                <ul className="mt-2 list-inside list-disc text-[13px] text-muted">
                  {explanation.output.missing_evidence.map((item) => (
                    <li key={item}>{item}</li>
                  ))}
                </ul>
              </section>
            ) : null}

            {explanation.output.caveats.length > 0 ? (
              <section className="rounded-lg border border-hairline bg-surface p-4 shadow-elev-1">
                <h2 className="text-sm font-semibold text-ink">Caveats</h2>
                <ul className="mt-2 list-inside list-disc text-[13px] text-muted">
                  {explanation.output.caveats.map((item) => (
                    <li key={item}>{item}</li>
                  ))}
                </ul>
              </section>
            ) : null}

            {entries.length > 0 ? <EvidenceGraph entries={entries} /> : null}
          </div>

          <aside className="flex flex-col gap-2 self-start rounded-lg border border-hairline bg-surface p-4 shadow-elev-1 xl:sticky xl:top-20">
            <h2 className="text-sm font-semibold text-ink">Evidence panel</h2>
            <p className="text-xs text-muted">
              Cited items highlight when you select a citation. Content is the redacted view
              stored in the ledger.
            </p>
            {entries.length === 0 ? (
              <p className="text-[13px] text-muted">No evidence index recorded for this artifact.</p>
            ) : (
              <ul
                aria-label="Evidence items"
                tabIndex={0}
                className="vl-scrollbar flex max-h-[32rem] flex-col gap-1.5 overflow-y-auto"
              >
                {entries.map((entry) => (
                  <li
                    key={entry.id}
                    id={`evidence-${entry.id}`}
                    aria-current={selectedEvidence === entry.id ? "true" : undefined}
                    className={cn(
                      "rounded-md border px-2.5 py-2 transition-colors",
                      selectedEvidence === entry.id
                        ? "border-verdict bg-verdict-bg"
                        : "border-hairline bg-paper",
                    )}
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span className="font-mono text-[11px] text-muted">{entry.id}</span>
                      <span className="text-[10px] tracking-wide text-muted uppercase">
                        {entry.type}
                      </span>
                    </div>
                    <p className="mt-0.5 truncate text-[13px] text-ink" title={entry.label}>
                      {entry.label}
                    </p>
                    {entry.redacted ? (
                      <p className="text-[11px] text-warning-strong">
                        contains redacted content
                      </p>
                    ) : null}
                  </li>
                ))}
              </ul>
            )}
            {explanation.verification.injection_flags &&
            explanation.verification.injection_flags.length > 0 ? (
              <div className="rounded-md border border-warning/30 bg-warning-bg px-2.5 py-2 text-[11px] text-warning-strong">
                Injection heuristics flagged: {explanation.verification.injection_flags.join(", ")}
                . Evidence is treated as data only.
              </div>
            ) : null}
            <div className="mt-1 border-t border-hairline pt-2 text-[11px] text-muted">
              <p>
                artifact{" "}
                <span className="font-mono break-all">{explanation.artifact_hash}</span>
              </p>
              <p className="mt-1">
                pack <span className="font-mono break-all">{explanation.evidence_pack_hash}</span>
              </p>
              {explanation.verification.fallback_reason ? (
                <p className="mt-1">fallback: {explanation.verification.fallback_reason}</p>
              ) : null}
            </div>
          </aside>
        </div>
      ) : null}
    </div>
  );
}
