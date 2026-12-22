import { z } from "zod";

import { apiRequest, withQuery } from "./api";
import { csrfToken } from "./session";

/** Policy governance API: lifecycle, versions, simulation and activation. */

const actionSchema = z.enum(["allow", "deny", "require_approval", "redact"]);

export const policyVersionSchema = z.object({
  id: z.string(),
  version: z.number(),
  status: z.enum(["draft", "active", "retired"]),
  spec: z.record(z.string(), z.unknown()),
  compiled_ast: z.record(z.string(), z.unknown()),
  created_by: z.string().nullable(),
  created_at: z.string(),
  activated_by: z.string().nullable(),
  activated_at: z.string().nullable(),
});

export type PolicyVersion = z.infer<typeof policyVersionSchema>;

export const policySummarySchema = z.object({
  id: z.string(),
  name: z.string(),
  project_id: z.string().nullable(),
  current_version: z.number(),
  active_version: z.number().nullable(),
  created_by: z.string().nullable(),
  created_at: z.string(),
});

export type PolicySummary = z.infer<typeof policySummarySchema>;

export const policyDetailSchema = policySummarySchema.extend({
  versions: z.array(policyVersionSchema),
});

export type PolicyDetail = z.infer<typeof policyDetailSchema>;

export const policyListSchema = z.object({
  items: z.array(policySummarySchema),
  next_cursor: z.string().nullable(),
});

export type PolicyList = z.infer<typeof policyListSchema>;

const policyOutcomeSchema = z.object({
  policy_id: z.string(),
  version: z.number(),
  action: actionSchema,
  matched: z.boolean(),
  reasons: z.array(z.string()),
  error: z.string().optional(),
  elapsed_ms: z.number(),
});

const comparisonSchema = z.object({
  decision_id: z.string().nullable(),
  before: actionSchema,
  after: actionSchema,
  before_policies: z.array(z.string()),
  after_policies: z.array(z.string()),
  after_results: z.array(policyOutcomeSchema),
  changed: z.boolean(),
});

export type SimulationComparison = z.infer<typeof comparisonSchema>;

const distributionSchema = z.object({
  baseline: z.record(z.string(), z.number()),
  candidate: z.record(z.string(), z.number()),
});

export const simulationResultSchema = z.object({
  policy_id: z.string(),
  version: z.number(),
  project_id: z.string().nullable(),
  since: z.string().nullable(),
  until: z.string().nullable(),
  decisions: z.number(),
  truncated: z.boolean(),
  action_distribution: distributionSchema,
  changed: z.number(),
  changed_decisions: z.array(comparisonSchema),
  samples: z.array(comparisonSchema),
});

export type SimulationResult = z.infer<typeof simulationResultSchema>;

export const simulationViewSchema = z.object({
  id: z.string(),
  policy_id: z.string(),
  version: z.number(),
  project_id: z.string().nullable(),
  status: z.enum(["queued", "running", "completed", "failed"]),
  result: simulationResultSchema.nullable(),
  error: z.string().nullable(),
  created_at: z.string(),
  completed_at: z.string().nullable(),
});

export type SimulationView = z.infer<typeof simulationViewSchema>;

export interface SimulationInput {
  version?: number | undefined;
  project_id?: string | undefined;
  since?: string | undefined;
  until?: string | undefined;
  limit?: number | undefined;
  context?: Record<string, unknown> | undefined;
}

function mutationOptions(): { csrfToken?: string } {
  const token = csrfToken();
  return token === undefined ? {} : { csrfToken: token };
}

export function fetchPolicies(
  cursor: string | null,
  signal?: AbortSignal,
): Promise<PolicyList> {
  return apiRequest(
    withQuery("/v1/policies", { limit: 200, cursor: cursor ?? undefined }),
    policyListSchema,
    signal === undefined ? {} : { signal },
  );
}

export function fetchPolicy(policyId: string, signal?: AbortSignal): Promise<PolicyDetail> {
  return apiRequest(
    `/v1/policies/${encodeURIComponent(policyId)}`,
    policyDetailSchema,
    signal === undefined ? {} : { signal },
  );
}

export function createPolicy(input: {
  yaml?: string;
  spec?: Record<string, unknown>;
  project_id?: string | undefined;
}): Promise<PolicyDetail> {
  return apiRequest("/v1/policies", policyDetailSchema, {
    method: "POST",
    body: input,
    ...mutationOptions(),
  });
}

export function createPolicyVersion(
  policyId: string,
  input: { yaml?: string; spec?: Record<string, unknown>; copy_from_version?: number },
): Promise<PolicyDetail> {
  return apiRequest(`/v1/policies/${encodeURIComponent(policyId)}/versions`, policyDetailSchema, {
    method: "POST",
    body: input,
    ...mutationOptions(),
  });
}

export function activatePolicy(policyId: string, version?: number): Promise<PolicyDetail> {
  return apiRequest(`/v1/policies/${encodeURIComponent(policyId)}/activate`, policyDetailSchema, {
    method: "POST",
    body: version === undefined ? null : { version },
    ...mutationOptions(),
  });
}

export function retirePolicy(policyId: string, version?: number): Promise<PolicyDetail> {
  return apiRequest(`/v1/policies/${encodeURIComponent(policyId)}/retire`, policyDetailSchema, {
    method: "POST",
    body: version === undefined ? null : { version },
    ...mutationOptions(),
  });
}

export function rollbackPolicy(policyId: string, version: number): Promise<PolicyDetail> {
  return apiRequest(`/v1/policies/${encodeURIComponent(policyId)}/rollback`, policyDetailSchema, {
    method: "POST",
    body: { version },
    ...mutationOptions(),
  });
}

export function simulatePolicy(
  policyId: string,
  input: SimulationInput,
): Promise<SimulationView> {
  return apiRequest(
    `/v1/policies/${encodeURIComponent(policyId)}/simulate`,
    simulationViewSchema,
    { method: "POST", body: input, ...mutationOptions() },
  );
}

export function fetchSimulation(
  policyId: string,
  simulationId: string,
  signal?: AbortSignal,
): Promise<SimulationView> {
  return apiRequest(
    `/v1/policies/${encodeURIComponent(policyId)}/simulations/${encodeURIComponent(simulationId)}`,
    simulationViewSchema,
    signal === undefined ? {} : { signal },
  );
}
