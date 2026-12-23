import { z } from "zod";

import { apiRequest, withQuery } from "./api";
import { csrfToken } from "./session";

/** Compliance center API: frameworks, control evidence, attestations and reports. */

export const complianceStatusSchema = z.enum(["met", "partial", "gap"]);
export type ComplianceStatus = z.infer<typeof complianceStatusSchema>;

export const frameworkSummarySchema = z.object({
  id: z.string(),
  key: z.string(),
  name: z.string(),
  version: z.string(),
  authority: z.string(),
  source_url: z.string().nullable(),
  description: z.string(),
  sort_order: z.number(),
  control_count: z.number(),
});

export type FrameworkSummary = z.infer<typeof frameworkSummarySchema>;

export const frameworkListSchema = z.object({
  items: z.array(frameworkSummarySchema),
});

export const evidenceReferenceSchema = z.object({
  kind: z.string(),
  id: z.string(),
  label: z.string(),
  href: z.string().nullish(),
});

export type EvidenceReference = z.infer<typeof evidenceReferenceSchema>;

export const automationEvidenceSchema = z.object({
  status: complianceStatusSchema,
  summary: z.string(),
  counts: z.record(z.string(), z.number()),
  references: z.array(evidenceReferenceSchema),
  observed_at: z.string().nullable(),
});

export type AutomationEvidence = z.infer<typeof automationEvidenceSchema>;

export const attestationSchema = z.object({
  status: z.enum(["met", "partial"]),
  narrative: z.string(),
  narrative_hash: z.string(),
  owner_id: z.string(),
  owner_name: z.string().nullish(),
  attested_by: z.string(),
  attested_by_name: z.string().nullish(),
  attested_at: z.string(),
  expires_at: z.string(),
  expired: z.boolean(),
  signature: z.string(),
  signing_key_id: z.string(),
  algorithm: z.string(),
  signed_payload: z.record(z.string(), z.unknown()),
  ledger_event_id: z.string().nullable(),
});

export type Attestation = z.infer<typeof attestationSchema>;

export const controlAssessmentSchema = z.object({
  id: z.string(),
  framework_key: z.string(),
  framework_name: z.string(),
  ref: z.string(),
  title: z.string(),
  description: z.string(),
  automation_key: z.string().nullable(),
  evidence_expectations: z.array(z.string()),
  sort_order: z.number(),
  status: complianceStatusSchema,
  status_source: z.enum(["automation", "attestation", "none"]),
  automation: automationEvidenceSchema.nullable(),
  attestation: attestationSchema.nullable(),
  evidence_count: z.number(),
  freshness: z.string().nullable(),
  owner_id: z.string().nullable(),
  owner_name: z.string().nullable(),
  updated_at: z.string().nullable(),
});

export type ControlAssessment = z.infer<typeof controlAssessmentSchema>;

export const statusSummarySchema = z.object({
  met: z.number(),
  partial: z.number(),
  gap: z.number(),
  total: z.number(),
  attested: z.number(),
  stale_attestations: z.number(),
});

export type StatusSummary = z.infer<typeof statusSummarySchema>;

export const controlListSchema = z.object({
  framework: frameworkSummarySchema.nullable(),
  period_start: z.string(),
  period_end: z.string(),
  computed_at: z.string(),
  summary: statusSummarySchema,
  items: z.array(controlAssessmentSchema),
});

export type ControlList = z.infer<typeof controlListSchema>;

export interface ControlFilters {
  framework: string;
  periodStart: string;
  periodEnd: string;
}

export function fetchFrameworks(signal?: AbortSignal): Promise<{ items: FrameworkSummary[] }> {
  return apiRequest(
    "/v1/frameworks",
    frameworkListSchema,
    signal === undefined ? {} : { signal },
  );
}

export function fetchControls(
  filters: ControlFilters,
  signal?: AbortSignal,
): Promise<ControlList> {
  return apiRequest(
    withQuery("/v1/compliance/controls", {
      framework: filters.framework,
      period_start: filters.periodStart,
      period_end: filters.periodEnd,
    }),
    controlListSchema,
    signal === undefined ? {} : { signal },
  );
}

function mutationOptions(): { csrfToken?: string } {
  const token = csrfToken();
  return token === undefined ? {} : { csrfToken: token };
}

export interface AttestationInput {
  status: "met" | "partial";
  narrative: string;
  owner_id: string;
  expires_at: string;
}

export function attestControl(
  controlId: string,
  input: AttestationInput,
): Promise<ControlAssessment> {
  return apiRequest(
    `/v1/compliance/controls/${encodeURIComponent(controlId)}/attest`,
    controlAssessmentSchema,
    { method: "POST", body: input, ...mutationOptions() },
  );
}

export const reportGapSchema = z.object({
  control_id: z.string(),
  ref: z.string(),
  title: z.string(),
  status: complianceStatusSchema,
  reason: z.string(),
});

export type ReportGap = z.infer<typeof reportGapSchema>;

export const complianceReportSchema = z.object({
  id: z.string(),
  framework: frameworkSummarySchema,
  period_start: z.string(),
  period_end: z.string(),
  generated_at: z.string(),
  generated_by: z.record(z.string(), z.string()),
  summary: statusSummarySchema,
  controls: z.array(controlAssessmentSchema),
  gaps: z.array(reportGapSchema),
  attestations: z.array(controlAssessmentSchema),
  report_hash: z.string(),
  ledger_event_id: z.string().nullable(),
  disclaimer: z.string(),
});

export type ComplianceReport = z.infer<typeof complianceReportSchema>;

export interface ReportInput {
  framework: string;
  period_start: string;
  period_end: string;
}

export function generateReport(input: ReportInput): Promise<ComplianceReport> {
  return apiRequest("/v1/compliance/reports", complianceReportSchema, {
    method: "POST",
    body: input,
    ...mutationOptions(),
  });
}
