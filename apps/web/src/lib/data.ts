import { z } from "zod";

import { apiRequest, withQuery } from "./api";
import { csrfToken } from "./session";

/** Data lifecycle API: retention policies, legal holds and DSAR workflows. */

export const retentionPolicySchema = z.object({
  id: z.string(),
  project_id: z.string().nullable(),
  agent_id: z.string().nullable(),
  data_class: z.string(),
  retention_days: z.number(),
  legal_basis: z.string().nullable(),
  created_at: z.string(),
  updated_at: z.string(),
});

export type RetentionPolicy = z.infer<typeof retentionPolicySchema>;

export const retentionProjectSchema = z.object({
  id: z.string(),
  name: z.string(),
  plan: z.string(),
  retention_days: z.number(),
  default_days: z.number(),
  high_risk: z.boolean(),
  eu_floor_days: z.number().nullable(),
  high_risk_agent_count: z.number(),
});

export type RetentionProject = z.infer<typeof retentionProjectSchema>;

export const retentionAgentSchema = z.object({
  id: z.string(),
  project_id: z.string(),
  name: z.string(),
  version: z.string(),
  risk_class: z.string(),
});

export type RetentionAgent = z.infer<typeof retentionAgentSchema>;

export const retentionPolicyListSchema = z.object({
  items: z.array(retentionPolicySchema),
  projects: z.array(retentionProjectSchema),
  agents: z.array(retentionAgentSchema),
});

export type RetentionPolicyList = z.infer<typeof retentionPolicyListSchema>;

export const retentionPreviewSchema = z.object({
  project_id: z.string().nullable(),
  agent_id: z.string().nullable(),
  data_class: z.string(),
  requested_days: z.number(),
  resolved_days: z.number(),
  floor_days: z.number().nullable(),
  floor_applies: z.boolean(),
  below_floor: z.boolean(),
  warning: z.string().nullable(),
  effective_from: z.string(),
  requested_retention_until: z.string(),
  retention_until: z.string(),
});

export type RetentionPreview = z.infer<typeof retentionPreviewSchema>;

export const legalHoldScopeSchema = z
  .object({
    agent: z.string().nullable().optional(),
    subject_ref_hash: z.string().nullable().optional(),
    decision_id: z.string().nullable().optional(),
    from_time: z.string().nullable().optional(),
    to_time: z.string().nullable().optional(),
  })
  .passthrough();

export type LegalHoldScope = z.infer<typeof legalHoldScopeSchema>;

export const legalHoldSchema = z.object({
  id: z.string(),
  project_id: z.string(),
  project_name: z.string().nullable(),
  scope: legalHoldScopeSchema,
  reason: z.string(),
  created_by: z.string().nullable(),
  created_at: z.string(),
  released_by: z.string().nullable(),
  released_at: z.string().nullable(),
  active: z.boolean(),
});

export type LegalHold = z.infer<typeof legalHoldSchema>;

export const legalHoldListSchema = z.object({
  items: z.array(legalHoldSchema),
});

export const dsarStatusSchema = z.enum([
  "received",
  "verifying",
  "approved",
  "rejected",
  "executing",
  "completed",
  "partially_completed",
]);

export type DsarStatus = z.infer<typeof dsarStatusSchema>;

export const destroyedKeySchema = z.object({
  key_id: z.string(),
  event_id: z.string(),
  stream_id: z.string(),
  seq: z.number(),
});

export type DestroyedKey = z.infer<typeof destroyedKeySchema>;

export const heldItemSchema = z.object({
  event_id: z.string(),
  stream_id: z.string(),
  seq: z.number(),
  hold_id: z.string(),
  hold_reason: z.string(),
});

export type HeldItem = z.infer<typeof heldItemSchema>;

export const tombstoneSchema = z.object({
  stream_id: z.string(),
  event_id: z.string(),
  seq: z.number(),
  event_ids: z.array(z.string()),
  key_ids: z.array(z.string()),
});

export const verifyAfterErasureSchema = z.object({
  ok: z.boolean(),
  checked_at: z.string().optional(),
  destroyed_keys_checked: z.number().optional(),
  destroyed_keys_unreadable: z.boolean().optional(),
  errors: z.array(z.string()).default([]),
});

export type VerifyAfterErasure = z.infer<typeof verifyAfterErasureSchema>;

export const dsarResultSchema = z
  .object({
    kind: z.string().optional(),
    event_count: z.number().optional(),
    payload_count: z.number().optional(),
    bundle_ref: z.string().optional(),
    bundle_sha256: z.string().optional(),
    verified: z.boolean().optional(),
    unavailable_event_ids: z.array(z.string()).optional(),
    destroyed_count: z.number().optional(),
    destroyed_event_ids: z.array(z.string()).optional(),
    destroyed_keys: z.array(destroyedKeySchema).optional(),
    held_items: z.array(heldItemSchema).optional(),
    already_destroyed_event_ids: z.array(z.string()).optional(),
    tombstones: z.array(tombstoneSchema).optional(),
    verify_after_erasure: verifyAfterErasureSchema.nullable().optional(),
    executed_at: z.string().optional(),
  })
  .passthrough();

export type DsarResult = z.infer<typeof dsarResultSchema>;

export const dsarSchema = z.object({
  id: z.string(),
  kind: z.enum(["access", "erasure"]),
  subject_id: z.string(),
  subject_ref_hash: z.string(),
  display_ref: z.string().nullable(),
  status: dsarStatusSchema,
  requested_by: z.string().nullable(),
  approved_by: z.string().nullable(),
  legal_basis: z.string().nullable(),
  result: dsarResultSchema,
  created_at: z.string(),
  approved_at: z.string().nullable(),
  rejected_at: z.string().nullable(),
  rejection_reason: z.string().nullable(),
  completed_at: z.string().nullable(),
});

export type Dsar = z.infer<typeof dsarSchema>;

export const dsarListSchema = z.object({
  items: z.array(dsarSchema),
});

function mutationOptions(): { csrfToken?: string } {
  const token = csrfToken();
  return token === undefined ? {} : { csrfToken: token };
}

export function fetchRetentionPolicies(signal?: AbortSignal): Promise<RetentionPolicyList> {
  return apiRequest(
    "/v1/retention-policies",
    retentionPolicyListSchema,
    signal === undefined ? {} : { signal },
  );
}

export interface RetentionPolicyInput {
  project_id?: string | undefined;
  agent_id?: string | undefined;
  data_class: string;
  retention_days: number;
  legal_basis?: string | undefined;
}

export function previewRetentionPolicy(input: RetentionPolicyInput): Promise<RetentionPreview> {
  return apiRequest("/v1/retention-policies/preview", retentionPreviewSchema, {
    method: "POST",
    body: input,
    ...mutationOptions(),
  });
}

export function saveRetentionPolicy(input: RetentionPolicyInput): Promise<RetentionPolicy> {
  return apiRequest("/v1/retention-policies", retentionPolicySchema, {
    method: "POST",
    body: input,
    ...mutationOptions(),
  });
}

export function fetchLegalHolds(
  active: boolean | undefined,
  signal?: AbortSignal,
): Promise<{ items: LegalHold[] }> {
  return apiRequest(
    withQuery("/v1/legal-holds", {
      active: active === undefined ? undefined : String(active),
    }),
    legalHoldListSchema,
    signal === undefined ? {} : { signal },
  );
}

export interface LegalHoldInput {
  project_id: string;
  reason: string;
  agent?: string | undefined;
  subject_ref?: string | undefined;
  decision_id?: string | undefined;
  from_time?: string | undefined;
  to_time?: string | undefined;
}

export function createLegalHold(input: LegalHoldInput): Promise<LegalHold> {
  return apiRequest("/v1/legal-holds", legalHoldSchema, {
    method: "POST",
    body: input,
    ...mutationOptions(),
  });
}

export function releaseLegalHold(id: string): Promise<LegalHold> {
  return apiRequest(`/v1/legal-holds/${encodeURIComponent(id)}/release`, legalHoldSchema, {
    method: "POST",
    ...mutationOptions(),
  });
}

export function fetchDsarList(signal?: AbortSignal): Promise<{ items: Dsar[] }> {
  return apiRequest("/v1/dsar", dsarListSchema, signal === undefined ? {} : { signal });
}

export interface DsarCreateInput {
  kind: "access" | "erasure";
  subject_ref: string;
  display_ref?: string | undefined;
  legal_basis?: string | undefined;
}

export function createDsar(input: DsarCreateInput): Promise<Dsar> {
  return apiRequest("/v1/dsar", dsarSchema, {
    method: "POST",
    body: input,
    ...mutationOptions(),
  });
}

export function approveDsar(id: string, legalBasis?: string): Promise<Dsar> {
  return apiRequest(`/v1/dsar/${encodeURIComponent(id)}/approve`, dsarSchema, {
    method: "POST",
    body: legalBasis === undefined ? {} : { legal_basis: legalBasis },
    ...mutationOptions(),
  });
}

export function rejectDsar(id: string, reason: string): Promise<Dsar> {
  return apiRequest(`/v1/dsar/${encodeURIComponent(id)}/reject`, dsarSchema, {
    method: "POST",
    body: { reason },
    ...mutationOptions(),
  });
}

export function executeDsar(id: string): Promise<Dsar> {
  return apiRequest(`/v1/dsar/${encodeURIComponent(id)}/execute`, dsarSchema, {
    method: "POST",
    ...mutationOptions(),
  });
}

export async function downloadDsarBundle(id: string, filename: string): Promise<void> {
  const response = await fetch(`/v1/dsar/${encodeURIComponent(id)}/bundle`, {
    credentials: "same-origin",
  });
  if (!response.ok) {
    throw new Error(`Bundle download failed with status ${response.status}`);
  }
  const blob = await response.blob();
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = filename;
  anchor.click();
  URL.revokeObjectURL(url);
}
