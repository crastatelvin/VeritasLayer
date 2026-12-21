import { z } from "zod";

import { apiRequest, withQuery } from "./api";
import { ledgerEventSummarySchema } from "./ledger";

export const decisionSummarySchema = z.object({
  decision_id: z.string(),
  decision_type: z.string(),
  outcome: z.string().nullable(),
  risk: z.string(),
  status: z.string(),
  summary: z.string().nullable(),
  project_id: z.string(),
  agent_id: z.string().nullable(),
  trace_id: z.string().nullable(),
  ledger_event_id: z.string().nullable(),
  occurred_at: z.string(),
  created_at: z.string(),
});

export type DecisionSummary = z.infer<typeof decisionSummarySchema>;

export const decisionListSchema = z.object({
  items: z.array(decisionSummarySchema),
  next_cursor: z.string().nullable(),
});

export type DecisionList = z.infer<typeof decisionListSchema>;

export const decisionEvidenceSchema = z.object({
  kind: z.string(),
  label: z.string(),
  content_ref: z.string().nullable(),
  content_hash: z.string().nullable(),
  source_event_id: z.string().nullable(),
  created_at: z.string(),
});

export const decisionDetailSchema = decisionSummarySchema.extend({
  subject_ref_hash: z.string().nullable(),
  attributes: z.record(z.string(), z.unknown()),
  evidence: z.array(decisionEvidenceSchema),
});

export type DecisionDetail = z.infer<typeof decisionDetailSchema>;

export const traceSpanSchema = z.object({
  span_id: z.string(),
  parent_span_id: z.string().nullable(),
  kind: z.string(),
  name: z.string().nullable(),
  status: z.string(),
  started_at: z.string(),
  ended_at: z.string().nullable(),
  attributes: z.record(z.string(), z.unknown()),
});

export const decisionTraceSchema = z.object({
  trace_id: z.string(),
  name: z.string().nullable(),
  status: z.string(),
  started_at: z.string(),
  ended_at: z.string().nullable(),
  attributes: z.record(z.string(), z.unknown()),
  spans: z.array(traceSpanSchema),
  events: z.array(ledgerEventSummarySchema),
});

export type DecisionTrace = z.infer<typeof decisionTraceSchema>;

export interface DecisionFilters {
  risk?: string | undefined;
  status?: string | undefined;
  decision_type?: string | undefined;
  trace_id?: string | undefined;
}

export function fetchDecisions(
  filters: DecisionFilters,
  cursor: string | null,
  signal?: AbortSignal,
): Promise<DecisionList> {
  return apiRequest(
    withQuery("/v1/decisions", { ...filters, cursor: cursor ?? undefined, limit: 50 }),
    decisionListSchema,
    signal === undefined ? {} : { signal },
  );
}

export function fetchDecision(decisionId: string, signal?: AbortSignal): Promise<DecisionDetail> {
  return apiRequest(
    `/v1/decisions/${encodeURIComponent(decisionId)}`,
    decisionDetailSchema,
    signal === undefined ? {} : { signal },
  );
}

export function fetchDecisionTrace(
  decisionId: string,
  signal?: AbortSignal,
): Promise<DecisionTrace> {
  return apiRequest(
    `/v1/decisions/${encodeURIComponent(decisionId)}/trace`,
    decisionTraceSchema,
    signal === undefined ? {} : { signal },
  );
}
