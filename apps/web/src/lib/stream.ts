import { z } from "zod";

/** SSE live tail: redacted ledger event frames from `GET /v1/stream`. */

export const liveEventSchema = z.object({
  global_seq: z.number(),
  event_id: z.string(),
  event_type: z.string(),
  stream_id: z.string(),
  seq: z.number(),
  occurred_at: z.string(),
  trace_id: z.string().nullable(),
  decision: z.record(z.string(), z.unknown()).nullable(),
});

export type LiveEvent = z.infer<typeof liveEventSchema>;

/** Event names the server may use in the SSE `event:` field (frame_category). */
export const SSE_EVENT_NAMES = [
  "access",
  "approval",
  "checkpoint",
  "data",
  "decision",
  "dsar",
  "explain",
  "export",
  "governance",
  "incident",
  "job",
  "key",
  "ledger",
  "legal_hold",
  "policy",
  "retention",
  "span",
  "trace",
  "webhook",
] as const;
