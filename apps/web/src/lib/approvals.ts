import { z } from "zod";

import { apiRequest, withQuery } from "./api";
import { csrfToken } from "./session";

/** Approval queue API: list/detail, human decisions and withdrawals. */

export const approvalActionSchema = z.object({
  id: z.string(),
  action: z.string(),
  actor_type: z.string(),
  actor_id: z.string().nullable(),
  reason: z.string().nullable(),
  attestation: z.string().nullable(),
  attestation_key_id: z.string().nullable(),
  created_at: z.string(),
});

export type ApprovalAction = z.infer<typeof approvalActionSchema>;

export const approvalSchema = z.object({
  id: z.string(),
  project_id: z.string(),
  decision_id: z.string().nullable(),
  policy_id: z.string().nullable(),
  policy_version_id: z.string().nullable(),
  evaluation_id: z.string().nullable(),
  title: z.string(),
  summary: z.string().nullable(),
  required_role: z.string(),
  escalation_role: z.string().nullable(),
  assignee_id: z.string().nullable(),
  requester_id: z.string().nullable(),
  require_separate_requester: z.boolean(),
  status: z.enum(["pending", "approved", "denied", "expired", "cancelled"]),
  on_timeout: z.enum(["allow", "deny"]),
  required_approvals: z.number(),
  approval_count: z.number(),
  due_at: z.string(),
  escalation_at: z.string().nullable(),
  escalated_at: z.string().nullable(),
  decided_at: z.string().nullable(),
  decided_by: z.string().nullable(),
  created_at: z.string(),
  updated_at: z.string(),
  actions: z.array(approvalActionSchema).default([]),
});

export type Approval = z.infer<typeof approvalSchema>;

export const approvalListSchema = z.object({
  items: z.array(approvalSchema),
  next_cursor: z.string().nullable(),
});

export type ApprovalList = z.infer<typeof approvalListSchema>;

export interface ApprovalFilters {
  status?: string | undefined;
  decision_id?: string | undefined;
}

function mutationOptions(): { csrfToken?: string } {
  const token = csrfToken();
  return token === undefined ? {} : { csrfToken: token };
}

export function fetchApprovals(
  filters: ApprovalFilters,
  cursor: string | null,
  signal?: AbortSignal,
): Promise<ApprovalList> {
  return apiRequest(
    withQuery("/v1/approvals", { ...filters, cursor: cursor ?? undefined, limit: 50 }),
    approvalListSchema,
    signal === undefined ? {} : { signal },
  );
}

export function fetchApproval(approvalId: string, signal?: AbortSignal): Promise<Approval> {
  return apiRequest(
    `/v1/approvals/${encodeURIComponent(approvalId)}`,
    approvalSchema,
    signal === undefined ? {} : { signal },
  );
}

export function decideApproval(
  approvalId: string,
  input: { decision: "approve" | "deny"; reason: string },
): Promise<Approval> {
  return apiRequest(`/v1/approvals/${encodeURIComponent(approvalId)}/decide`, approvalSchema, {
    method: "POST",
    body: input,
    ...mutationOptions(),
  });
}

export function cancelApproval(approvalId: string, reason: string): Promise<Approval> {
  return apiRequest(`/v1/approvals/${encodeURIComponent(approvalId)}/cancel`, approvalSchema, {
    method: "POST",
    body: { reason },
    ...mutationOptions(),
  });
}
