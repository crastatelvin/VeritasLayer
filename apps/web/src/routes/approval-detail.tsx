import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useParams } from "@tanstack/react-router";
import { AlertTriangle, ArrowLeft, CheckCircle2, FileCheck2, ShieldCheck, XCircle } from "lucide-react";
import { useState } from "react";

import { SlaCountdown } from "../components/SlaCountdown";
import { Badge, type BadgeTone } from "../components/ui/Badge";
import { Button } from "../components/ui/Button";
import { EmptyState } from "../components/ui/EmptyState";
import { PageHeader } from "../components/ui/PageHeader";
import { cancelApproval, decideApproval, fetchApproval } from "../lib/approvals";
import { ApiError } from "../lib/api";
import { fetchDecision } from "../lib/decisions";
import { formatDateTime, prettyJson } from "../lib/format";

const STATUS_TONE: Record<string, BadgeTone> = {
  pending: "warning",
  approved: "verified",
  denied: "blocked",
  expired: "neutral",
  cancelled: "neutral",
};

const MIN_REASON = 10;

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

export function ApprovalDetailPage() {
  const { approvalId } = useParams({ from: "/approvals/$approvalId" });
  const queryClient = useQueryClient();
  const [vote, setVote] = useState<"approve" | "deny">("approve");
  const [reason, setReason] = useState("");
  const [reasonError, setReasonError] = useState<string | null>(null);
  const [cancelOpen, setCancelOpen] = useState(false);
  const [cancelReason, setCancelReason] = useState("");
  const [cancelError, setCancelError] = useState<string | null>(null);

  const detail = useQuery({
    queryKey: ["approval", approvalId],
    queryFn: ({ signal }) => fetchApproval(approvalId, signal),
  });
  const approval = detail.data;
  const decisionId = approval?.decision_id ?? null;
  const decision = useQuery({
    queryKey: ["decision", decisionId],
    queryFn: ({ signal }) => fetchDecision(decisionId ?? "", signal),
    enabled: decisionId !== null,
    retry: false,
  });

  function invalidate() {
    void queryClient.invalidateQueries({ queryKey: ["approval", approvalId] });
    void queryClient.invalidateQueries({ queryKey: ["approvals"] });
    if (decisionId !== null) {
      void queryClient.invalidateQueries({ queryKey: ["decision", decisionId] });
    }
  }

  const decide = useMutation({
    mutationFn: (input: { decision: "approve" | "deny"; reason: string }) =>
      decideApproval(approvalId, input),
    onSuccess: () => {
      setReason("");
      invalidate();
    },
  });
  const cancel = useMutation({
    mutationFn: (reasonText: string) => cancelApproval(approvalId, reasonText),
    onSuccess: () => {
      setCancelOpen(false);
      setCancelReason("");
      invalidate();
    },
  });

  function submitDecision() {
    if (reason.trim().length < MIN_REASON) {
      setReasonError(`A written reason of at least ${MIN_REASON} characters is required.`);
      return;
    }
    setReasonError(null);
    decide.mutate({ decision: vote, reason: reason.trim() });
  }

  function submitCancel() {
    if (cancelReason.trim().length < MIN_REASON) {
      setCancelError(`A written reason of at least ${MIN_REASON} characters is required.`);
      return;
    }
    setCancelError(null);
    cancel.mutate(cancelReason.trim());
  }

  if (detail.isPending) {
    return (
      <p role="status" className="text-sm text-muted">
        Loading approval…
      </p>
    );
  }
  if (detail.isError || approval === undefined) {
    const notFound = detail.error instanceof ApiError && detail.error.status === 404;
    return notFound ? (
      <EmptyState
        icon={<FileCheck2 className="size-5" />}
        title="Approval not found"
        description="It may belong to another organization or the id is wrong."
        action={
          <Link to="/approvals" className="text-sm text-verdict underline underline-offset-2">
            Back to approvals
          </Link>
        }
      />
    ) : (
      <div className="flex items-start gap-2.5 rounded-lg border border-warning/30 bg-warning-bg px-4 py-3 text-sm">
        <AlertTriangle className="mt-0.5 size-4 shrink-0 text-warning" aria-hidden="true" />
        <div>
          <p className="font-medium text-ink">Could not load the approval</p>
          <p className="text-[13px] text-muted">{errorMessage(detail.error) ?? "Unknown error."}</p>
        </div>
      </div>
    );
  }

  const pending = approval.status === "pending";
  const decideError = errorMessage(decide.error);
  const cancelErrorText = errorMessage(cancel.error);

  return (
    <div className="flex flex-col gap-5">
      <PageHeader
        eyebrow="Approval"
        title={approval.title}
        description={approval.summary ?? "No summary provided."}
        actions={
          <div className="flex flex-wrap items-center gap-2">
            <Badge tone={STATUS_TONE[approval.status] ?? "neutral"}>{approval.status}</Badge>
            <Badge tone="info">role {approval.required_role}</Badge>
            {approval.required_approvals > 1 ? (
              <Badge tone="neutral">
                {approval.approval_count}/{approval.required_approvals} approvals
              </Badge>
            ) : null}
          </div>
        }
      />

      <Link to="/approvals" className="flex w-fit items-center gap-1 text-[13px] text-muted hover:text-ink">
        <ArrowLeft className="size-3.5" aria-hidden="true" /> Back to approvals
      </Link>

      <section
        aria-label="Approval details"
        className="rounded-lg border border-hairline bg-surface p-4 shadow-elev-1"
      >
        <div className="grid gap-3 text-[13px] sm:grid-cols-2 lg:grid-cols-4">
          <div>
            <p className="text-xs text-muted">SLA</p>
            <p className="mt-0.5 text-ink">
              {pending ? (
                <SlaCountdown dueAt={approval.due_at} />
              ) : (
                <span className="text-muted">Closed {formatDateTime(approval.decided_at)}</span>
              )}
            </p>
            <p className="text-xs text-muted">Due {formatDateTime(approval.due_at)}</p>
          </div>
          <div>
            <p className="text-xs text-muted">Requester</p>
            <p className="mt-0.5 font-mono text-xs break-all text-ink">
              {approval.requester_id ?? "unknown"}
            </p>
            <p className="text-xs text-muted">
              {approval.require_separate_requester ? "Separate approver required" : "Self-review allowed"}
            </p>
          </div>
          <div>
            <p className="text-xs text-muted">On timeout</p>
            <p className="mt-0.5 text-ink">{approval.on_timeout}</p>
            {approval.escalation_role !== null ? (
              <p className="text-xs text-muted">Escalates to {approval.escalation_role}</p>
            ) : null}
            {approval.escalated_at !== null ? (
              <p className="text-xs text-warning-strong">Escalated {formatDateTime(approval.escalated_at)}</p>
            ) : null}
          </div>
          <div>
            <p className="text-xs text-muted">Sources</p>
            {approval.decision_id !== null ? (
              <Link
                to="/decisions/$decisionId"
                params={{ decisionId: approval.decision_id }}
                search={{ tab: "overview" }}
                className="mt-0.5 block font-mono text-xs break-all text-verdict underline underline-offset-2"
              >
                {approval.decision_id}
              </Link>
            ) : (
              <p className="mt-0.5 text-ink">No linked decision</p>
            )}
            {approval.policy_id !== null ? (
              <Link
                to="/policies/$policyId"
                params={{ policyId: approval.policy_id }}
                className="mt-1 block font-mono text-xs break-all text-verdict underline underline-offset-2"
              >
                policy {approval.policy_id}
              </Link>
            ) : null}
          </div>
        </div>
      </section>

      <section
        aria-labelledby="evidence-heading"
        className="rounded-lg border border-hairline bg-surface p-4 shadow-elev-1"
      >
        <h2 id="evidence-heading" className="text-sm font-semibold text-ink">
          Evidence preview
        </h2>
        {decisionId === null ? (
          <p className="mt-2 text-[13px] text-muted">This approval has no linked decision.</p>
        ) : decision.isPending ? (
          <p role="status" className="mt-2 text-[13px] text-muted">
            Loading decision…
          </p>
        ) : decision.isError || decision.data === undefined ? (
          <p className="mt-2 text-[13px] text-muted">
            The decision could not be loaded: {errorMessage(decision.error) ?? "unknown error."}
          </p>
        ) : (
          <div className="mt-3 flex flex-col gap-3 text-[13px]">
            <div className="flex flex-wrap items-center gap-2">
              <span className="font-medium text-ink">{decision.data.decision_type}</span>
              {decision.data.outcome !== null ? <Badge tone="neutral">{decision.data.outcome}</Badge> : null}
              <Badge tone="neutral">risk {decision.data.risk}</Badge>
              <Badge tone="neutral">{decision.data.status}</Badge>
            </div>
            <p className="text-muted">{decision.data.summary ?? "No summary recorded."}</p>
            <div>
              <p className="text-xs text-muted">Attributes</p>
              <pre className="mt-1 max-h-48 overflow-auto rounded-md border border-hairline bg-raised p-2 font-mono text-[12px] text-ink">
                {prettyJson(decision.data.attributes)}
              </pre>
            </div>
            <div>
              <p className="text-xs text-muted">Evidence</p>
              {decision.data.evidence.length === 0 ? (
                <p className="text-muted">No evidence items.</p>
              ) : (
                <ul className="mt-1 flex flex-col gap-1">
                  {decision.data.evidence.map((item, index) => (
                    <li key={`${index}-${item.label}`} className="flex items-center gap-2 text-muted">
                      <ShieldCheck className="size-3.5 shrink-0" aria-hidden="true" />
                      <span className="text-ink">{item.label}</span>
                      <span className="text-xs">({item.kind})</span>
                    </li>
                  ))}
                </ul>
              )}
            </div>
          </div>
        )}
      </section>

      {pending ? (
        <section
          aria-labelledby="decide-heading"
          className="rounded-lg border border-hairline bg-surface p-4 shadow-elev-1"
        >
          <h2 id="decide-heading" className="text-sm font-semibold text-ink">
            Decide
          </h2>
          <fieldset className="mt-2 flex gap-4">
            <legend className="text-[13px] font-medium text-ink">Decision</legend>
            <label className="flex items-center gap-1.5 text-[13px] text-ink">
              <input
                type="radio"
                name="vote"
                value="approve"
                checked={vote === "approve"}
                onChange={() => setVote("approve")}
              />
              Approve
            </label>
            <label className="flex items-center gap-1.5 text-[13px] text-ink">
              <input
                type="radio"
                name="vote"
                value="deny"
                checked={vote === "deny"}
                onChange={() => setVote("deny")}
              />
              Deny
            </label>
          </fieldset>
          <label htmlFor="decide-reason" className="mt-3 block text-[13px] font-medium text-ink">
            Reason (required, at least {MIN_REASON} characters)
          </label>
          <textarea
            id="decide-reason"
            value={reason}
            onChange={(event) => setReason(event.target.value)}
            rows={3}
            className="mt-1 w-full rounded-md border border-hairline bg-raised px-3 py-2 text-sm text-ink"
            aria-invalid={reasonError !== null}
            aria-describedby={reasonError !== null ? "decide-reason-error" : undefined}
          />
          {reasonError !== null ? (
            <p id="decide-reason-error" role="alert" className="mt-1 text-[13px] font-medium text-blocked">
              {reasonError}
            </p>
          ) : null}
          {decideError !== null ? (
            <p role="alert" className="mt-2 rounded-md border border-blocked/30 bg-blocked-bg px-3 py-2 text-[13px] font-medium text-blocked">
              {decideError}
            </p>
          ) : null}
          <div className="mt-3 flex flex-wrap items-center gap-2">
            <Button onClick={submitDecision} disabled={decide.isPending}>
              {vote === "approve" ? (
                <CheckCircle2 className="size-4" aria-hidden="true" />
              ) : (
                <XCircle className="size-4" aria-hidden="true" />
              )}
              {decide.isPending ? "Submitting…" : vote === "approve" ? "Approve" : "Deny"}
            </Button>
            <Button variant="secondary" onClick={() => setCancelOpen((open) => !open)} aria-expanded={cancelOpen}>
              Withdraw request
            </Button>
          </div>

          {cancelOpen ? (
            <div className="mt-4 border-t border-hairline pt-3">
              <label htmlFor="cancel-reason" className="block text-[13px] font-medium text-ink">
                Withdrawal reason (required, at least {MIN_REASON} characters)
              </label>
              <textarea
                id="cancel-reason"
                value={cancelReason}
                onChange={(event) => setCancelReason(event.target.value)}
                rows={2}
                className="mt-1 w-full rounded-md border border-hairline bg-raised px-3 py-2 text-sm text-ink"
              />
              {cancelError !== null ? (
                <p role="alert" className="mt-1 text-[13px] font-medium text-blocked">
                  {cancelError}
                </p>
              ) : null}
              {cancelErrorText !== null ? (
                <p role="alert" className="mt-2 text-[13px] font-medium text-blocked">
                  {cancelErrorText}
                </p>
              ) : null}
              <div className="mt-2">
                <Button variant="danger" size="sm" onClick={submitCancel} disabled={cancel.isPending}>
                  {cancel.isPending ? "Withdrawing…" : "Withdraw approval request"}
                </Button>
              </div>
            </div>
          ) : null}
        </section>
      ) : null}

      <section
        aria-labelledby="history-heading"
        className="rounded-lg border border-hairline bg-surface p-4 shadow-elev-1"
      >
        <h2 id="history-heading" className="text-sm font-semibold text-ink">
          History
        </h2>
        <div role="region" aria-label="Approval history" tabIndex={0} className="mt-2 overflow-x-auto">
          <table className="w-full text-left text-[13px]">
            <caption className="sr-only">Approval action history</caption>
            <thead className="text-xs text-muted">
              <tr className="border-b border-hairline">
                <th className="py-1.5 pr-3 font-medium">When</th>
                <th className="py-1.5 pr-3 font-medium">Action</th>
                <th className="py-1.5 pr-3 font-medium">Actor</th>
                <th className="py-1.5 pr-3 font-medium">Reason</th>
                <th className="py-1.5 font-medium">Attestation</th>
              </tr>
            </thead>
            <tbody>
              {approval.actions.map((action) => (
                <tr key={action.id} className="border-b border-hairline last:border-0">
                  <td className="py-1.5 pr-3 whitespace-nowrap text-muted">
                    {formatDateTime(action.created_at)}
                  </td>
                  <td className="py-1.5 pr-3 text-ink">{action.action}</td>
                  <td className="py-1.5 pr-3 text-muted">
                    {action.actor_type}:{action.actor_id ?? "—"}
                  </td>
                  <td className="py-1.5 pr-3 text-muted">{action.reason ?? "—"}</td>
                  <td className="py-1.5 font-mono text-xs text-muted">
                    {action.attestation === null ? (
                      "—"
                    ) : (
                      <span title={action.attestation}>{action.attestation.slice(0, 16)}…</span>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>
    </div>
  );
}
