import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  AlertTriangle,
  CheckCircle2,
  Download,
  FileCheck2,
  Landmark,
  RefreshCw,
  X,
  XCircle,
} from "lucide-react";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import { Badge } from "../components/ui/Badge";
import { Button } from "../components/ui/Button";
import { EmptyState } from "../components/ui/EmptyState";
import { Input } from "../components/ui/Input";
import { PageHeader } from "../components/ui/PageHeader";
import { ApiError } from "../lib/api";
import {
  attestControl,
  fetchControls,
  fetchFrameworks,
  generateReport,
  type Attestation,
  type ControlAssessment,
  type ComplianceReport,
  type ComplianceStatus,
  type ControlList,
} from "../lib/compliance";
import { formatDateTime, formatRelative } from "../lib/format";
import { sessionQueryOptions } from "../lib/session";

const ATTEST_ROLES = new Set(["owner", "admin", "auditor"]);
const EXPORT_ROLES = new Set(["owner", "admin", "auditor", "developer"]);
const DAY_MS = 86_400_000;

function isoDate(date: Date): string {
  return date.toISOString().slice(0, 10);
}

function initialPeriod(): { start: string; end: string } {
  const now = new Date();
  const end = new Date(
    Date.UTC(now.getUTCFullYear(), now.getUTCMonth(), now.getUTCDate() + 1),
  );
  const start = new Date(end.getTime() - 30 * DAY_MS);
  return { start: isoDate(start), end: isoDate(end) };
}

function periodBoundary(date: string): string {
  return `${date}T00:00:00Z`;
}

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

function StatusBadge({ status }: { status: ComplianceStatus }) {
  if (status === "met") {
    return (
      <Badge tone="verified" icon={<CheckCircle2 className="size-3" />}>
        met
      </Badge>
    );
  }
  if (status === "partial") {
    return (
      <Badge tone="warning" icon={<AlertTriangle className="size-3" />}>
        partial
      </Badge>
    );
  }
  return (
    <Badge tone="blocked" icon={<XCircle className="size-3" />}>
      gap
    </Badge>
  );
}

function sourceLabel(control: ControlAssessment): string {
  const automation = control.automation !== null;
  const attestation = control.attestation;
  if (automation && attestation !== null && !attestation.expired) {
    return "Automation + attestation";
  }
  if (automation && attestation !== null && attestation.expired) {
    return "Automation · attestation expired";
  }
  if (automation) {
    return "Automation";
  }
  if (attestation !== null && !attestation.expired) {
    return "Attestation";
  }
  if (attestation !== null && attestation.expired) {
    return "Attestation expired";
  }
  return "None";
}

function gapReason(control: ControlAssessment): string {
  if (control.automation !== null) {
    return control.automation.summary;
  }
  if (control.attestation !== null && control.attestation.expired) {
    return `Attestation expired ${formatDateTime(control.attestation.expires_at)}.`;
  }
  return "No automated check or valid manual attestation for this control.";
}

function downloadJson(filename: string, payload: unknown): void {
  const blob = new Blob([JSON.stringify(payload, null, 2)], { type: "application/json" });
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = filename;
  anchor.click();
  URL.revokeObjectURL(url);
}

function SummaryCards({ summary }: { summary: ControlList["summary"] }) {
  const cards = [
    { label: "Met", value: summary.met, tone: "text-verified" },
    { label: "Partial", value: summary.partial, tone: "text-warning-strong" },
    { label: "Gaps", value: summary.gap, tone: "text-blocked" },
    { label: "Attested", value: summary.attested, tone: "text-ink" },
    { label: "Stale attestations", value: summary.stale_attestations, tone: "text-muted" },
  ];
  return (
    <section aria-label="Evidence summary" className="grid gap-3 sm:grid-cols-3 lg:grid-cols-5">
      {cards.map((card) => (
        <div
          key={card.label}
          className="rounded-lg border border-hairline bg-surface px-4 py-3 shadow-elev-1"
        >
          <p className="text-xs font-medium text-muted">{card.label}</p>
          <p className={`mt-1 text-2xl font-semibold tabular-nums ${card.tone}`}>{card.value}</p>
        </div>
      ))}
    </section>
  );
}

function AttestationDetails({ attestation }: { attestation: Attestation }) {
  return (
    <div className="flex flex-col gap-2 rounded-md border border-hairline bg-paper p-3 text-[13px]">
      <div className="flex flex-wrap items-center gap-2">
        <Badge tone={attestation.expired ? "blocked" : "verified"}>
          {attestation.expired ? "expired" : "valid"} · {attestation.status}
        </Badge>
        <span className="text-muted">
          expires {formatDateTime(attestation.expires_at)}
        </span>
      </div>
      <p className="text-ink">{attestation.narrative}</p>
      <dl className="grid gap-1 text-xs text-muted sm:grid-cols-2">
        <div>
          <dt className="inline font-medium">Owner:</dt>{" "}
          <dd className="inline">{attestation.owner_name ?? attestation.owner_id}</dd>
        </div>
        <div>
          <dt className="inline font-medium">Attested by:</dt>{" "}
          <dd className="inline">
            {attestation.attested_by_name ?? attestation.attested_by}
          </dd>
        </div>
        <div>
          <dt className="inline font-medium">Attested at:</dt>{" "}
          <dd className="inline">{formatDateTime(attestation.attested_at)}</dd>
        </div>
        <div>
          <dt className="inline font-medium">Signature key:</dt>{" "}
          <dd className="inline font-mono">{attestation.signing_key_id}</dd>
        </div>
      </dl>
      <p className="break-all font-mono text-xs text-muted">
        narrative {attestation.narrative_hash}
      </p>
      {attestation.ledger_event_id !== null ? (
        <p className="break-all font-mono text-xs text-muted">
          ledger event {attestation.ledger_event_id}
        </p>
      ) : null}
    </div>
  );
}

function ControlDrawer({
  control,
  canAttest,
  userId,
  userName,
  period,
  onClose,
}: {
  control: ControlAssessment;
  canAttest: boolean;
  userId: string | null;
  userName: string | null;
  period: { start: string; end: string };
  onClose: () => void;
}) {
  const queryClient = useQueryClient();
  const dialogRef = useRef<HTMLDivElement | null>(null);
  const [status, setStatus] = useState<"met" | "partial">("met");
  const [narrative, setNarrative] = useState("");
  const [expiryDate, setExpiryDate] = useState(() => isoDate(new Date(Date.now() + 90 * DAY_MS)));
  const [recorded, setRecorded] = useState(false);

  useEffect(() => {
    const previousFocus = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    const dialog = dialogRef.current;
    dialog?.focus();

    function focusableElements(): HTMLElement[] {
      if (dialog === null) {
        return [];
      }
      return Array.from(
        dialog.querySelectorAll<HTMLElement>(
          'a[href], button:not([disabled]), textarea:not([disabled]), input:not([disabled]), select:not([disabled]), [tabindex]:not([tabindex="-1"])',
        ),
      );
    }

    function onKeyDown(event: KeyboardEvent) {
      if (event.key === "Escape") {
        onClose();
        return;
      }
      if (event.key !== "Tab") {
        return;
      }
      const elements = focusableElements();
      if (elements.length === 0) {
        event.preventDefault();
        return;
      }
      const first = elements[0];
      const last = elements[elements.length - 1];
      if (first === undefined || last === undefined) {
        return;
      }
      if (event.shiftKey && (document.activeElement === first || document.activeElement === dialog)) {
        event.preventDefault();
        last.focus();
      } else if (!event.shiftKey && document.activeElement === last) {
        event.preventDefault();
        first.focus();
      }
    }

    window.addEventListener("keydown", onKeyDown);
    return () => {
      window.removeEventListener("keydown", onKeyDown);
      previousFocus?.focus();
    };
  }, [onClose]);

  const attest = useMutation({
    mutationFn: () =>
      attestControl(control.id, {
        status,
        narrative: narrative.trim(),
        owner_id: userId ?? "",
        expires_at: `${expiryDate}T23:59:59Z`,
      }),
    onSuccess: async () => {
      setRecorded(true);
      setNarrative("");
      await queryClient.invalidateQueries({ queryKey: ["compliance-controls"] });
    },
  });
  const attestError = errorMessage(attest.error);
  const canSubmit =
    canAttest &&
    userId !== null &&
    narrative.trim().length >= 10 &&
    expiryDate !== "" &&
    !attest.isPending;

  return (
    <>
      <div
        className="fixed inset-0 z-40 bg-overlay"
        aria-hidden="true"
        onClick={onClose}
      />
      <div
        ref={dialogRef}
        role="dialog"
        aria-modal="true"
        aria-labelledby="control-drawer-title"
        tabIndex={-1}
        className="fixed inset-y-0 right-0 z-50 flex w-full max-w-xl flex-col gap-4 overflow-y-auto border-l border-hairline bg-surface p-5 shadow-elev-2 focus:outline-none"
      >
        <div className="flex items-start justify-between gap-3">
          <div>
            <p className="font-mono text-xs text-muted">
              {control.framework_name} · {control.ref}
            </p>
            <h2 id="control-drawer-title" className="mt-1 text-lg font-semibold text-ink">
              {control.title}
            </h2>
          </div>
          <Button variant="ghost" size="sm" onClick={onClose} aria-label="Close control details">
            <X className="size-4" aria-hidden="true" />
          </Button>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <StatusBadge status={control.status} />
          <Badge tone="neutral">{sourceLabel(control)}</Badge>
          {control.automation_key !== null ? (
            <Badge tone="info">check: {control.automation_key}</Badge>
          ) : (
            <Badge tone="neutral">manual control</Badge>
          )}
        </div>

        <p className="text-sm text-muted">{control.description}</p>

        <section aria-labelledby="control-expectations-heading">
          <h3 id="control-expectations-heading" className="text-sm font-semibold text-ink">
            Evidence expectations
          </h3>
          <ul className="mt-2 list-disc space-y-1 pl-5 text-[13px] text-muted">
            {control.evidence_expectations.map((expectation) => (
              <li key={expectation}>{expectation}</li>
            ))}
          </ul>
        </section>

        {control.automation !== null ? (
          <section aria-labelledby="automation-evidence-heading" className="flex flex-col gap-2">
            <h3 id="automation-evidence-heading" className="text-sm font-semibold text-ink">
              Automated evidence
            </h3>
            <div className="rounded-md border border-hairline bg-paper p-3 text-[13px]">
              <div className="flex flex-wrap items-center gap-2">
                <StatusBadge status={control.automation.status} />
                <span className="text-muted">
                  observed {formatDateTime(control.automation.observed_at)}
                </span>
              </div>
              <p className="mt-2 text-ink">{control.automation.summary}</p>
              <dl className="mt-2 flex flex-wrap gap-x-4 gap-y-1 text-xs text-muted">
                {Object.entries(control.automation.counts).map(([name, value]) => (
                  <div key={name}>
                    <dt className="inline">{name}:</dt>{" "}
                    <dd className="inline font-mono text-ink">{value}</dd>
                  </div>
                ))}
              </dl>
            </div>
            {control.automation.references.length > 0 ? (
              <div>
                <h4 className="text-xs font-medium tracking-wide text-muted uppercase">
                  Evidence references
                </h4>
                <ul className="mt-2 flex flex-col gap-1.5">
                  {control.automation.references.map((reference) => (
                    <li
                      key={`${reference.kind}:${reference.id}`}
                      className="flex flex-wrap items-center gap-2 text-[13px]"
                    >
                      <Badge tone="neutral">{reference.kind}</Badge>
                      {reference.href !== null && reference.href !== undefined ? (
                        <a
                          href={reference.href}
                          className="text-verdict underline underline-offset-2"
                        >
                          {reference.label}
                        </a>
                      ) : (
                        <span className="text-ink">{reference.label}</span>
                      )}
                      <span className="truncate font-mono text-xs text-muted">
                        {reference.id}
                      </span>
                    </li>
                  ))}
                </ul>
              </div>
            ) : null}
          </section>
        ) : null}

        <section aria-labelledby="attestation-heading" className="flex flex-col gap-2">
          <h3 id="attestation-heading" className="text-sm font-semibold text-ink">
            Manual attestation
          </h3>
          {control.attestation !== null ? (
            <AttestationDetails attestation={control.attestation} />
          ) : (
            <p className="text-[13px] text-muted">
              No attestation recorded for this control.
            </p>
          )}

          {canAttest && userId !== null ? (
            <form
              className="mt-1 flex flex-col gap-3 rounded-md border border-hairline bg-paper p-3"
              onSubmit={(event) => {
                event.preventDefault();
                if (canSubmit) {
                  setRecorded(false);
                  attest.mutate();
                }
              }}
            >
              <div className="grid gap-3 sm:grid-cols-2">
                <label className="flex flex-col gap-1.5 text-[13px] font-medium text-ink">
                  Attestation status
                  <select
                    className="h-9 rounded-md border border-hairline bg-surface px-2 text-sm text-ink"
                    value={status}
                    onChange={(event) =>
                      setStatus(event.target.value as "met" | "partial")
                    }
                  >
                    <option value="met">met — evidence observed</option>
                    <option value="partial">partial — evidence incomplete</option>
                  </select>
                </label>
                <label className="flex flex-col gap-1.5 text-[13px] font-medium text-ink">
                  Owner
                  <select
                    className="h-9 rounded-md border border-hairline bg-surface px-2 text-sm text-ink"
                    value={userId}
                    onChange={() => undefined}
                  >
                    <option value={userId}>{userName ?? "Current user"}</option>
                  </select>
                </label>
              </div>
              <label className="flex flex-col gap-1.5 text-[13px] font-medium text-ink">
                Narrative
                <textarea
                  className="min-h-20 rounded-md border border-hairline bg-surface px-3 py-2 text-sm text-ink"
                  value={narrative}
                  minLength={10}
                  maxLength={5000}
                  required
                  placeholder="Describe the evidence reviewed, who approved it and where it is stored."
                  onChange={(event) => setNarrative(event.target.value)}
                />
              </label>
              <Input
                label="Expiry date"
                type="date"
                value={expiryDate}
                onChange={(event) => setExpiryDate(event.target.value)}
              />
              <p className="text-xs text-muted">
                Attestation covers the selected period {period.start} → {period.end}. Stale
                attestations revert to the automated status or gap once expired.
              </p>
              {attestError !== null ? (
                <p role="alert" className="text-[13px] font-medium text-blocked">
                  {attestError}
                </p>
              ) : null}
              {recorded ? (
                <p role="status" className="text-[13px] font-medium text-verified">
                  Attestation recorded and signed into the ledger.
                </p>
              ) : null}
              <div>
                <Button type="submit" disabled={!canSubmit}>
                  {attest.isPending ? "Recording…" : "Record attestation"}
                </Button>
              </div>
            </form>
          ) : (
            <p className="text-xs text-muted">
              Only an Owner, Admin or Auditor signed in with a session can record
              attestations.
            </p>
          )}
        </section>
      </div>
    </>
  );
}

export function CompliancePage() {
  const [frameworkKey, setFrameworkKey] = useState("eu_ai_act");
  const initial = useMemo(initialPeriod, []);
  const [draftStart, setDraftStart] = useState(initial.start);
  const [draftEnd, setDraftEnd] = useState(initial.end);
  const [period, setPeriod] = useState(initial);
  const [periodError, setPeriodError] = useState<string | null>(null);
  const [selectedControlId, setSelectedControlId] = useState<string | null>(null);
  const [report, setReport] = useState<ComplianceReport | null>(null);
  const closeDrawer = useCallback(() => setSelectedControlId(null), []);

  const session = useQuery(sessionQueryOptions());
  const frameworks = useQuery({
    queryKey: ["compliance-frameworks"],
    queryFn: ({ signal }) => fetchFrameworks(signal),
  });

  useEffect(() => {
    const items = frameworks.data?.items;
    if (items && items.length > 0 && !items.some((item) => item.key === frameworkKey)) {
      setFrameworkKey(items[0]?.key ?? frameworkKey);
    }
  }, [frameworks.data, frameworkKey]);

  const controls = useQuery({
    queryKey: ["compliance-controls", frameworkKey, period.start, period.end],
    queryFn: ({ signal }) =>
      fetchControls(
        {
          framework: frameworkKey,
          periodStart: periodBoundary(period.start),
          periodEnd: periodBoundary(period.end),
        },
        signal,
      ),
    enabled: frameworkKey !== "",
  });

  const reportMutation = useMutation({
    mutationFn: () =>
      generateReport({
        framework: frameworkKey,
        period_start: periodBoundary(period.start),
        period_end: periodBoundary(period.end),
      }),
    onSuccess: (generated) => {
      setReport(generated);
      downloadJson(
        `compliance-report-${generated.framework.key}-${period.start}-${period.end}.json`,
        generated,
      );
    },
  });

  const role = session.data?.org.role ?? null;
  const canAttest = role !== null && ATTEST_ROLES.has(role);
  const canExport = role !== null && EXPORT_ROLES.has(role);
  const selectedFramework =
    frameworks.data?.items.find((item) => item.key === frameworkKey) ?? null;
  const items = controls.data?.items ?? [];
  const gaps = items.filter((item) => item.status !== "met");
  const selectedControl = items.find((item) => item.id === selectedControlId) ?? null;

  function recompute() {
    if (draftStart === "" || draftEnd === "" || draftStart >= draftEnd) {
      setPeriodError("Period end must be after period start.");
      return;
    }
    setPeriodError(null);
    setReport(null);
    setPeriod({ start: draftStart, end: draftEnd });
  }

  const queryError = errorMessage(controls.error);
  const reportError = errorMessage(reportMutation.error);

  return (
    <div className="flex flex-col gap-5">
      <PageHeader
        eyebrow="Governance"
        title="Compliance"
        description="Map framework controls to observed evidence and signed human attestations. Status reflects evidence observed for the selected period — not a legal compliance determination."
        actions={
          canExport ? (
            <Button
              onClick={() => reportMutation.mutate()}
              disabled={reportMutation.isPending || frameworkKey === ""}
            >
              <FileCheck2 className="size-4" aria-hidden="true" />
              {reportMutation.isPending ? "Generating…" : "Generate report"}
            </Button>
          ) : undefined
        }
      />

      {frameworks.isError ? (
        <div className="flex items-start gap-2.5 rounded-lg border border-warning/30 bg-warning-bg px-4 py-3 text-sm">
          <AlertTriangle className="mt-0.5 size-4 shrink-0 text-warning" aria-hidden="true" />
          <p className="font-medium text-ink">Could not load compliance frameworks</p>
        </div>
      ) : null}

      {frameworks.isPending ? (
        <p role="status" className="text-sm text-muted">
          Loading frameworks…
        </p>
      ) : (
        <div className="flex flex-col gap-3">
          <div
            role="tablist"
            aria-label="Compliance frameworks"
            className="flex flex-wrap gap-1.5"
          >
            {(frameworks.data?.items ?? []).map((framework) => {
              const active = framework.key === frameworkKey;
              return (
                <button
                  key={framework.key}
                  id={`framework-tab-${framework.key}`}
                  type="button"
                  role="tab"
                  aria-selected={active}
                  aria-controls="compliance-controls-panel"
                  onClick={() => {
                    setFrameworkKey(framework.key);
                    setSelectedControlId(null);
                    setReport(null);
                  }}
                  className={
                    active
                      ? "vl-transition rounded-md border border-verdict/40 bg-verdict-bg px-3 py-1.5 text-sm font-medium text-verdict"
                      : "vl-transition rounded-md border border-hairline bg-surface px-3 py-1.5 text-sm text-muted hover:border-hairline-strong hover:text-ink"
                  }
                >
                  {framework.name}
                </button>
              );
            })}
          </div>

          {selectedFramework !== null ? (
            <section
              aria-label="Framework details"
              className="rounded-lg border border-hairline bg-surface p-4 text-[13px] shadow-elev-1"
            >
              <div className="flex flex-wrap items-baseline justify-between gap-2">
                <h2 className="text-sm font-semibold text-ink">{selectedFramework.name}</h2>
                <p className="text-xs text-muted">
                  {selectedFramework.version} · {selectedFramework.authority}
                </p>
              </div>
              <p className="mt-1.5 text-muted">{selectedFramework.description}</p>
              {selectedFramework.source_url !== null ? (
                <a
                  href={selectedFramework.source_url}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="mt-1.5 inline-block text-xs text-verdict underline underline-offset-2"
                >
                  Source text
                </a>
              ) : null}
            </section>
          ) : null}
        </div>
      )}

      <section
        aria-label="Reporting period"
        className="flex flex-wrap items-end gap-3 rounded-lg border border-hairline bg-surface p-4 shadow-elev-1"
      >
        <Input
          label="Period start (UTC)"
          type="date"
          value={draftStart}
          onChange={(event) => setDraftStart(event.target.value)}
        />
        <Input
          label="Period end (UTC)"
          type="date"
          value={draftEnd}
          onChange={(event) => setDraftEnd(event.target.value)}
        />
        <Button variant="secondary" onClick={recompute}>
          <RefreshCw className="size-4" aria-hidden="true" />
          Recompute
        </Button>
        {periodError !== null ? (
          <p role="alert" className="text-[13px] font-medium text-blocked">
            {periodError}
          </p>
        ) : null}
        {controls.data !== undefined ? (
          <p className="ml-auto text-xs text-muted">
            {formatDateTime(controls.data.period_start)} →{" "}
            {formatDateTime(controls.data.period_end)} · computed{" "}
            {formatRelative(controls.data.computed_at)}
          </p>
        ) : null}
      </section>

      {report !== null ? (
        <section
          aria-label="Generated report"
          className="rounded-lg border border-hairline bg-surface p-4 shadow-elev-1"
        >
          <div className="flex flex-wrap items-start justify-between gap-3">
            <div>
              <h2 className="text-sm font-semibold text-ink">Report ready</h2>
              <p className="mt-1 text-[13px] text-muted">
                {report.framework.name} · {report.summary.met} met, {report.summary.partial}{" "}
                partial, {report.summary.gap} gap · {report.gaps.length} item(s) in the gap
                register
              </p>
              <p className="mt-1 break-all font-mono text-xs text-muted">
                {report.report_hash}
              </p>
              {report.ledger_event_id !== null ? (
                <p className="break-all font-mono text-xs text-muted">
                  ledger event {report.ledger_event_id}
                </p>
              ) : null}
            </div>
            <Button
              variant="secondary"
              size="sm"
              onClick={() =>
                downloadJson(
                  `compliance-report-${report.framework.key}-${report.period_start.slice(0, 10)}-${report.period_end.slice(0, 10)}.json`,
                  report,
                )
              }
            >
              <Download className="size-3.5" aria-hidden="true" />
              Download JSON
            </Button>
          </div>
          <p className="mt-2 text-xs text-muted">{report.disclaimer}</p>
        </section>
      ) : null}
      {reportError !== null ? (
        <p role="alert" className="text-[13px] font-medium text-blocked">
          {reportError}
        </p>
      ) : null}

      <div
        id="compliance-controls-panel"
        role="tabpanel"
        aria-labelledby={`framework-tab-${frameworkKey}`}
        className="flex flex-col gap-5"
      >
        {controls.isError ? (
          <div className="flex items-start gap-2.5 rounded-lg border border-warning/30 bg-warning-bg px-4 py-3 text-sm">
            <AlertTriangle className="mt-0.5 size-4 shrink-0 text-warning" aria-hidden="true" />
            <div>
              <p className="font-medium text-ink">Could not load controls</p>
              <p className="text-[13px] text-muted">{queryError ?? "Unknown error."}</p>
            </div>
          </div>
        ) : null}

        {controls.isPending ? (
          <p role="status" className="text-sm text-muted">
            Assessing controls for the period…
          </p>
        ) : controls.data !== undefined ? (
          <>
            <SummaryCards summary={controls.data.summary} />

            <section aria-labelledby="controls-table-heading">
              <h2 id="controls-table-heading" className="sr-only">
                Compliance controls
              </h2>
              <div className="overflow-x-auto rounded-lg border border-hairline bg-surface shadow-elev-1">
                <table className="w-full border-collapse text-left text-sm">
                  <caption className="sr-only">
                    Controls with evidence status, evidence count, freshness, owner and
                    automation or attestation source
                  </caption>
                  <thead className="border-b border-hairline bg-raised/60 text-xs uppercase tracking-wide text-muted">
                    <tr>
                      <th scope="col" className="px-4 py-2.5 font-medium">
                        Control
                      </th>
                      <th scope="col" className="px-4 py-2.5 font-medium">
                        Status
                      </th>
                      <th scope="col" className="px-4 py-2.5 font-medium">
                        Evidence
                      </th>
                      <th scope="col" className="px-4 py-2.5 font-medium">
                        Freshness
                      </th>
                      <th scope="col" className="px-4 py-2.5 font-medium">
                        Owner
                      </th>
                      <th scope="col" className="px-4 py-2.5 font-medium">
                        Source
                      </th>
                      <th scope="col" className="px-4 py-2.5 font-medium">
                        <span className="sr-only">Actions</span>
                      </th>
                    </tr>
                  </thead>
                  <tbody>
                    {items.map((item) => (
                      <tr
                        key={item.id}
                        className="border-b border-hairline last:border-0"
                      >
                        <td className="max-w-xs px-4 py-3 align-top">
                          <p className="font-mono text-xs text-muted">{item.ref}</p>
                          <p className="mt-0.5 font-medium text-ink">{item.title}</p>
                        </td>
                        <td className="px-4 py-3 align-top">
                          <StatusBadge status={item.status} />
                        </td>
                        <td className="px-4 py-3 align-top text-[13px] text-muted">
                          {item.automation !== null ? (
                            <span>
                              {item.evidence_count} signal
                              {item.evidence_count === 1 ? "" : "s"}
                            </span>
                          ) : (
                            <span>manual</span>
                          )}
                        </td>
                        <td className="px-4 py-3 align-top text-[13px] text-muted">
                          {item.freshness !== null
                            ? formatDateTime(item.freshness)
                            : "—"}
                        </td>
                        <td className="px-4 py-3 align-top text-[13px] text-muted">
                          {item.owner_name ?? "Unassigned"}
                        </td>
                        <td className="px-4 py-3 align-top text-[13px] text-muted">
                          {sourceLabel(item)}
                        </td>
                        <td className="px-4 py-3 align-top text-right">
                          <Button
                            variant="secondary"
                            size="sm"
                            onClick={() => setSelectedControlId(item.id)}
                            aria-label={`View ${item.ref} ${item.title}`}
                          >
                            View
                          </Button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </section>

            <section
              aria-labelledby="gap-register-heading"
              className="rounded-lg border border-hairline bg-surface p-4 shadow-elev-1"
            >
              <div className="flex flex-wrap items-baseline justify-between gap-2">
                <h2
                  id="gap-register-heading"
                  className="flex items-center gap-2 text-sm font-semibold text-ink"
                >
                  <Landmark className="size-4 text-muted" aria-hidden="true" />
                  Gap register
                </h2>
                <span className="text-xs text-muted">{gaps.length} control(s)</span>
              </div>
              {gaps.length === 0 ? (
                <p className="mt-2 text-[13px] text-muted">
                  No gaps observed for this framework and period. Evidence is still
                  observational; review the evidence references before relying on it.
                </p>
              ) : (
                <ul className="mt-3 flex flex-col gap-2">
                  {gaps.map((gap) => (
                    <li
                      key={gap.id}
                      className="flex flex-wrap items-start justify-between gap-3 rounded-md border border-hairline bg-paper p-3"
                    >
                      <div className="min-w-0">
                        <div className="flex flex-wrap items-center gap-2">
                          <span className="font-mono text-xs text-muted">{gap.ref}</span>
                          <StatusBadge status={gap.status} />
                        </div>
                        <p className="mt-1 text-[13px] font-medium text-ink">{gap.title}</p>
                        <p className="mt-0.5 text-[13px] text-muted">{gapReason(gap)}</p>
                      </div>
                      <Button
                        variant="secondary"
                        size="sm"
                        onClick={() => setSelectedControlId(gap.id)}
                        aria-label={`Review gap ${gap.ref} ${gap.title}`}
                      >
                        Review
                      </Button>
                    </li>
                  ))}
                </ul>
              )}
            </section>

            {items.length === 0 ? (
              <EmptyState
                icon={<Landmark className="size-5" />}
                title="No controls in this framework"
                description="Sync the shipped framework catalog and select another framework tab."
              />
            ) : null}
          </>
        ) : null}
      </div>

      {selectedControl !== null ? (
        <ControlDrawer
          key={selectedControl.id}
          control={selectedControl}
          canAttest={canAttest}
          userId={session.data?.user?.id ?? null}
          userName={session.data?.user?.name ?? null}
          period={period}
          onClose={closeDrawer}
        />
      ) : null}
    </div>
  );
}
