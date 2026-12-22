import { z } from "zod";

import { apiRequest, apiVoid, withQuery } from "./api";
import { csrfToken } from "./session";

/** Incident register API: timeline, links, status and packet export. */

export const incidentEventSchema = z.object({
  id: z.string(),
  kind: z.string(),
  actor_type: z.string(),
  actor_id: z.string().nullable(),
  payload: z.record(z.string(), z.unknown()),
  ledger_event_id: z.string().nullable(),
  created_at: z.string(),
});

export type IncidentEvent = z.infer<typeof incidentEventSchema>;

export const incidentLinkSchema = z.object({
  id: z.string(),
  decision_id: z.string(),
  created_by: z.string().nullable(),
  created_at: z.string(),
});

export const incidentSchema = z.object({
  id: z.string(),
  project_id: z.string().nullable(),
  title: z.string(),
  description: z.string().nullable(),
  severity: z.enum(["low", "medium", "high", "critical"]),
  status: z.enum(["open", "investigating", "mitigated", "reported", "closed"]),
  reportable: z.boolean(),
  clock_kind: z.enum(["none", "general", "death", "widespread"]),
  awareness_at: z.string().nullable(),
  deadline_at: z.string().nullable(),
  owner_id: z.string().nullable(),
  created_by: z.string().nullable(),
  created_at: z.string(),
  updated_at: z.string(),
  events: z.array(incidentEventSchema).default([]),
  links: z.array(incidentLinkSchema).default([]),
});

export type Incident = z.infer<typeof incidentSchema>;

export const incidentListSchema = z.object({
  items: z.array(incidentSchema),
  next_cursor: z.string().nullable(),
});

export type IncidentList = z.infer<typeof incidentListSchema>;

export interface IncidentFilters {
  status?: string | undefined;
  severity?: string | undefined;
}

function mutationOptions(): { csrfToken?: string } {
  const token = csrfToken();
  return token === undefined ? {} : { csrfToken: token };
}

export function fetchIncidents(
  filters: IncidentFilters,
  cursor: string | null,
  signal?: AbortSignal,
): Promise<IncidentList> {
  return apiRequest(
    withQuery("/v1/incidents", { ...filters, cursor: cursor ?? undefined, limit: 50 }),
    incidentListSchema,
    signal === undefined ? {} : { signal },
  );
}

export function fetchIncident(incidentId: string, signal?: AbortSignal): Promise<Incident> {
  return apiRequest(
    `/v1/incidents/${encodeURIComponent(incidentId)}`,
    incidentSchema,
    signal === undefined ? {} : { signal },
  );
}

export interface IncidentCreateInput {
  title: string;
  description?: string | undefined;
  severity: "low" | "medium" | "high" | "critical";
  reportable: boolean;
  awareness_at?: string | undefined;
  clock_kind?: "none" | "general" | "death" | "widespread" | undefined;
}

export function createIncident(input: IncidentCreateInput): Promise<Incident> {
  return apiRequest("/v1/incidents", incidentSchema, {
    method: "POST",
    body: input,
    ...mutationOptions(),
  });
}

export interface IncidentUpdateInput {
  status?: string | undefined;
  severity?: string | undefined;
  reportable?: boolean | undefined;
  clock_kind?: string | undefined;
  awareness_at?: string | undefined;
  title?: string | undefined;
  description?: string | undefined;
}

export function updateIncident(id: string, input: IncidentUpdateInput): Promise<Incident> {
  return apiRequest(`/v1/incidents/${encodeURIComponent(id)}`, incidentSchema, {
    method: "PATCH",
    body: input,
    ...mutationOptions(),
  });
}

export function addIncidentComment(id: string, body: string): Promise<Incident> {
  return apiRequest(`/v1/incidents/${encodeURIComponent(id)}/comments`, incidentSchema, {
    method: "POST",
    body: { body },
    ...mutationOptions(),
  });
}

export function linkIncidentDecision(id: string, decisionId: string): Promise<Incident> {
  return apiRequest(`/v1/incidents/${encodeURIComponent(id)}/links`, incidentSchema, {
    method: "POST",
    body: { decision_id: decisionId },
    ...mutationOptions(),
  });
}

export function unlinkIncidentDecision(id: string, decisionId: string): Promise<void> {
  return apiVoid(`/v1/incidents/${encodeURIComponent(id)}/links/${encodeURIComponent(decisionId)}`, {
    method: "DELETE",
    ...mutationOptions(),
  });
}

export function exportIncidentPacket(id: string): Promise<Record<string, unknown>> {
  return apiRequest(
    `/v1/incidents/${encodeURIComponent(id)}/export`,
    z.record(z.string(), z.unknown()),
    { method: "POST", ...mutationOptions() },
  );
}
