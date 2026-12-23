import { z } from "zod";

import { apiRequest, withQuery } from "./api";

/** Audit-of-auditors API: access and governance events for the organization. */

export const auditEventSchema = z.object({
  event_id: z.string(),
  event_type: z.string(),
  stream_id: z.string(),
  seq: z.number(),
  global_seq: z.number(),
  occurred_at: z.string(),
  received_at: z.string(),
  trace_id: z.string().nullable(),
  span_id: z.string().nullable(),
  actor: z.record(z.string(), z.unknown()).nullable(),
  decision: z.record(z.string(), z.unknown()).nullable(),
});

export type AuditEvent = z.infer<typeof auditEventSchema>;

export const auditEventListSchema = z.object({
  items: z.array(auditEventSchema),
  next_cursor: z.string().nullable(),
});

export type AuditEventList = z.infer<typeof auditEventListSchema>;

export const auditEventDetailSchema = auditEventSchema.extend({
  project_id: z.string(),
  event_hash: z.string(),
  prev_hash: z.string(),
  payload_ref: z.string().nullable(),
  plaintext_hash: z.string().nullable(),
  ciphertext_hash: z.string().nullable(),
  key_id: z.string().nullable(),
  envelope: z.record(z.string(), z.unknown()),
});

export type AuditEventDetail = z.infer<typeof auditEventDetailSchema>;

export interface AuditFilters {
  streamId?: "access" | "governance" | undefined;
  eventType?: string | undefined;
}

export function fetchAuditLog(
  filters: AuditFilters,
  cursor: string | null,
  signal?: AbortSignal,
): Promise<AuditEventList> {
  return apiRequest(
    withQuery("/v1/audit-log", {
      stream_id: filters.streamId,
      event_type: filters.eventType,
      cursor: cursor ?? undefined,
      limit: 50,
    }),
    auditEventListSchema,
    signal === undefined ? {} : { signal },
  );
}

export function fetchAuditEvent(eventId: string, signal?: AbortSignal): Promise<AuditEventDetail> {
  return apiRequest(
    `/v1/audit-log/${encodeURIComponent(eventId)}`,
    auditEventDetailSchema,
    signal === undefined ? {} : { signal },
  );
}
