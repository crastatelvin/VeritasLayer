import { z } from "zod";

import { apiRequest } from "./api";
import { sampleIngestBody, type OnboardingSample } from "./onboardingSamples";
import { csrfToken } from "./session";

/** Onboarding state and first-event sample helpers. */

export const ONBOARDING_QUERY_KEY = ["onboarding"] as const;

export const onboardingEventSchema = z.object({
  event_id: z.string(),
  event_type: z.string(),
  stream_id: z.string(),
  seq: z.number(),
  event_hash: z.string(),
  prev_hash: z.string(),
  occurred_at: z.string(),
  decision_id: z.string().nullable(),
  decision_type: z.string().nullable(),
  outcome: z.string().nullable(),
  risk: z.string().nullable(),
  summary: z.string().nullable(),
  agent_name: z.string().nullable(),
});
export type OnboardingEvent = z.infer<typeof onboardingEventSchema>;

export const onboardingCheckpointSchema = z.object({
  stream_id: z.string(),
  from_seq: z.number(),
  to_seq: z.number(),
  event_count: z.number(),
  merkle_root: z.string(),
  checkpoint_hash: z.string(),
  algorithm: z.string(),
  signing_key_id: z.string(),
  created_at: z.string(),
});
export type OnboardingCheckpoint = z.infer<typeof onboardingCheckpointSchema>;

export const onboardingStateSchema = z.object({
  completed: z.boolean(),
  completed_at: z.string().nullable(),
  org_name: z.string(),
  org_slug: z.string(),
  project_id: z.string().nullable(),
  project_name: z.string().nullable(),
  project_slug: z.string().nullable(),
  first_event: onboardingEventSchema.nullable(),
  checkpoint: onboardingCheckpointSchema.nullable(),
});
export type OnboardingState = z.infer<typeof onboardingStateSchema>;

export function fetchOnboarding(signal?: AbortSignal): Promise<OnboardingState> {
  return apiRequest(
    "/v1/onboarding",
    onboardingStateSchema,
    signal === undefined ? {} : { signal },
  );
}

export function completeOnboarding(): Promise<OnboardingState> {
  const token = csrfToken();
  return apiRequest("/v1/onboarding/complete", onboardingStateSchema, {
    method: "POST",
    ...(token === undefined ? {} : { csrfToken: token }),
  });
}

export const ingestReceiptSchema = z.object({
  event_id: z.string(),
  event_type: z.string(),
  stream_id: z.string(),
  seq: z.number(),
  event_hash: z.string(),
  occurred_at: z.string(),
});
export type IngestReceipt = z.infer<typeof ingestReceiptSchema>;

const ingestResponseSchema = z.object({
  receipts: z.array(ingestReceiptSchema),
});

function newIdempotencyKey(): string {
  const suffix =
    typeof crypto !== "undefined" && typeof crypto.randomUUID === "function"
      ? crypto.randomUUID()
      : `${Date.now()}-${Math.random().toString(16).slice(2)}`;
  return `onboarding-${suffix}`;
}

/** Send a real sample decision through POST /v1/ingest using the onboarding API key. */
export async function sendSampleDecision(
  apiKey: string,
  sample: OnboardingSample,
): Promise<IngestReceipt[]> {
  const response = await apiRequest("/v1/ingest", ingestResponseSchema, {
    method: "POST",
    body: sampleIngestBody(sample),
    headers: {
      Authorization: `Bearer ${apiKey}`,
      "Idempotency-Key": newIdempotencyKey(),
    },
  });
  return response.receipts;
}
