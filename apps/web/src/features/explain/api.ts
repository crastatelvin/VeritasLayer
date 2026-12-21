import { z } from "zod";

import { apiRequest } from "../../lib/api";
import { csrfToken } from "../../lib/session";

const reasoningStepSchema = z.object({
  claim: z.string(),
  evidence_refs: z.array(z.string()),
  support: z.string(),
});

const explanationOutputSchema = z.object({
  summary: z.string(),
  reasoning_steps: z.array(reasoningStepSchema),
  assumptions: z.array(z.string()),
  caveats: z.array(z.string()),
  missing_evidence: z.array(z.string()),
  abstain: z.boolean(),
  abstain_reason: z.string().nullable(),
});

export const explanationSummarySchema = z.object({
  id: z.string(),
  decision_id: z.string(),
  generation_mode: z.string(),
  provider: z.string(),
  model: z.string(),
  prompt_version: z.string(),
  schema_version: z.string(),
  evidence_pack_hash: z.string(),
  artifact_hash: z.string(),
  status: z.string(),
  created_at: z.string(),
});

export type ExplanationSummary = z.infer<typeof explanationSummarySchema>;

const verificationStepSchema = z
  .object({
    step: z.number().optional(),
    cited: z.array(z.string()).optional(),
    valid: z.boolean().optional(),
    claim: z.string().optional(),
    verdict: z.string().optional(),
  })
  .passthrough();

export const evidenceIndexEntrySchema = z.object({
  id: z.string(),
  type: z.string(),
  label: z.string(),
  redacted: z.boolean(),
  span_id: z.string().nullable().optional(),
  parent_span_id: z.string().nullable().optional(),
});

export type EvidenceIndexEntry = z.infer<typeof evidenceIndexEntrySchema>;

const verificationSchema = z
  .object({
    method: z.string().optional(),
    schema_valid: z.boolean().optional(),
    citation_coverage: z.number().optional(),
    steps: z.array(verificationStepSchema).optional(),
    entailment_checked: z.boolean().optional(),
    evidence_index: z.array(evidenceIndexEntrySchema).optional(),
    injection_flags: z.array(z.string()).optional(),
    fallback_reason: z.string().nullable().optional(),
    unsupported_steps_removed: z.number().optional(),
  })
  .passthrough();

export const explanationDetailSchema = explanationSummarySchema.extend({
  output: explanationOutputSchema,
  verification: verificationSchema,
});

export type ExplanationDetail = z.infer<typeof explanationDetailSchema>;

const explanationListSchema = z.object({
  items: z.array(explanationSummarySchema),
});

export function fetchExplanations(
  decisionId: string,
  signal?: AbortSignal,
): Promise<ExplanationSummary[]> {
  return apiRequest(
    `/v1/decisions/${encodeURIComponent(decisionId)}/explanations`,
    explanationListSchema,
    signal === undefined ? {} : { signal },
  ).then((data) => data.items);
}

export function fetchExplanation(
  explanationId: string,
  signal?: AbortSignal,
): Promise<ExplanationDetail> {
  return apiRequest(
    `/v1/explanations/${encodeURIComponent(explanationId)}`,
    explanationDetailSchema,
    signal === undefined ? {} : { signal },
  );
}

export function generateExplanation(
  decisionId: string,
  force: boolean,
): Promise<ExplanationDetail> {
  const token = csrfToken();
  return apiRequest(
    `/v1/decisions/${encodeURIComponent(decisionId)}/explain`,
    explanationDetailSchema,
    {
      method: "POST",
      body: { force },
      ...(token === undefined ? {} : { csrfToken: token }),
    },
  );
}
