import { z } from "zod";

import { apiRequest, withQuery } from "./api";

const actorSchema = z.record(z.string(), z.unknown()).nullable();

export const ledgerEventSummarySchema = z.object({
  global_seq: z.number(),
  event_id: z.string(),
  event_type: z.string(),
  stream_id: z.string(),
  seq: z.number(),
  occurred_at: z.string(),
  received_at: z.string(),
  trace_id: z.string().nullable(),
  span_id: z.string().nullable(),
  actor: actorSchema,
  decision: z.record(z.string(), z.unknown()).nullable(),
});

export type LedgerEventSummary = z.infer<typeof ledgerEventSummarySchema>;

export const ledgerEventListSchema = z.object({
  items: z.array(ledgerEventSummarySchema),
  next_cursor: z.string().nullable(),
});

export const ledgerEventDetailSchema = ledgerEventSummarySchema.extend({
  project_id: z.string(),
  prev_hash: z.string(),
  event_hash: z.string(),
  payload_ref: z.string().nullable(),
  plaintext_hash: z.string().nullable(),
  ciphertext_hash: z.string().nullable(),
  key_id: z.string().nullable(),
  envelope: z.record(z.string(), z.unknown()),
});

export type LedgerEventDetail = z.infer<typeof ledgerEventDetailSchema>;

export const ledgerStreamSchema = z.object({
  stream_id: z.string(),
  event_count: z.number(),
  first_seq: z.number(),
  head_seq: z.number(),
  last_event_at: z.string().nullable(),
  checkpointed_seq: z.number(),
});

export type LedgerStream = z.infer<typeof ledgerStreamSchema>;

export const ledgerStreamListSchema = z.object({
  items: z.array(ledgerStreamSchema),
  next_cursor: z.string().nullable(),
});

export const checkpointSchema = z.object({
  stream_id: z.string(),
  to_seq: z.number(),
  from_seq: z.number(),
  event_count: z.number(),
  merkle_root: z.string(),
  head_event_hash: z.string(),
  prev_checkpoint_hash: z.string(),
  checkpoint_hash: z.string(),
  algorithm: z.string(),
  signing_key_id: z.string(),
  signature: z.string(),
  created_at: z.string(),
});

export type Checkpoint = z.infer<typeof checkpointSchema>;

export const checkpointListSchema = z.object({
  items: z.array(checkpointSchema),
  next_cursor: z.string().nullable(),
});

export const signingKeySchema = z.object({
  id: z.string(),
  algorithm: z.string(),
  fingerprint: z.string(),
  public_key: z.string(),
  status: z.string(),
  valid_from: z.string().nullable(),
  valid_until: z.string().nullable(),
  created_at: z.string(),
  retired_at: z.string().nullable(),
});

export type SigningKey = z.infer<typeof signingKeySchema>;

export const signingKeyListSchema = z.object({
  items: z.array(signingKeySchema),
  next_cursor: z.string().nullable(),
});

export const inclusionProofSchema = z.object({
  mode: z.literal("inclusion"),
  event_id: z.string(),
  event_hash: z.string(),
  index: z.number(),
  tree_size: z.number(),
  merkle_root: z.string(),
  audit_path: z.array(z.string()),
  checkpoint: z.record(z.string(), z.unknown()),
});

export type InclusionProof = z.infer<typeof inclusionProofSchema>;

export interface EventFilters {
  stream_id?: string | undefined;
  event_type?: string | undefined;
  cursor?: string | undefined;
  limit?: number | undefined;
}

export function fetchLedgerEvents(
  filters: EventFilters,
  signal?: AbortSignal,
): Promise<z.infer<typeof ledgerEventListSchema>> {
  return apiRequest(
    withQuery("/v1/ledger/events", { ...filters }),
    ledgerEventListSchema,
    signal === undefined ? {} : { signal },
  );
}

export function fetchLedgerEvent(eventId: string, signal?: AbortSignal): Promise<LedgerEventDetail> {
  return apiRequest(
    `/v1/ledger/events/${encodeURIComponent(eventId)}`,
    ledgerEventDetailSchema,
    signal === undefined ? {} : { signal },
  );
}

export function fetchLedgerStreams(signal?: AbortSignal): Promise<z.infer<typeof ledgerStreamListSchema>> {
  return apiRequest(
    withQuery("/v1/ledger/streams", { limit: 200 }),
    ledgerStreamListSchema,
    signal === undefined ? {} : { signal },
  );
}

export function fetchCheckpoints(
  streamId?: string,
  signal?: AbortSignal,
): Promise<z.infer<typeof checkpointListSchema>> {
  return apiRequest(
    withQuery("/v1/ledger/checkpoints", { stream_id: streamId, limit: 200 }),
    checkpointListSchema,
    signal === undefined ? {} : { signal },
  );
}

export function fetchSigningKeys(signal?: AbortSignal): Promise<z.infer<typeof signingKeyListSchema>> {
  return apiRequest(
    withQuery("/v1/ledger/keys", { limit: 200 }),
    signingKeyListSchema,
    signal === undefined ? {} : { signal },
  );
}

export function fetchInclusionProof(eventId: string, signal?: AbortSignal): Promise<InclusionProof> {
  return apiRequest(
    withQuery("/v1/ledger/proof", { event_id: eventId }),
    inclusionProofSchema,
    signal === undefined ? {} : { signal },
  );
}
