import { z } from "zod";

import { apiRequest, withQuery } from "./api";
import { csrfToken } from "./session";

/** Export API: verifiable evidence/proof bundles and audit packets. */

export const exportKindSchema = z.enum(["evidence_bundle", "proof_bundle", "audit_packet"]);
export type ExportKind = z.infer<typeof exportKindSchema>;

export const exportStatusSchema = z.enum(["queued", "building", "ready", "failed"]);
export type ExportStatus = z.infer<typeof exportStatusSchema>;

export const exportSummarySchema = z.object({
  id: z.string(),
  kind: z.string(),
  status: z.string(),
  project_id: z.string().nullable(),
  params: z.record(z.string(), z.unknown()),
  manifest_hash: z.string().nullable(),
  error: z.string().nullable(),
  requested_by: z.string().nullable(),
  created_at: z.string(),
  completed_at: z.string().nullable(),
  expires_at: z.string().nullable(),
});

export type ExportSummary = z.infer<typeof exportSummarySchema>;

export const exportListSchema = z.object({
  items: z.array(exportSummarySchema),
  next_cursor: z.string().nullable(),
});

export type ExportList = z.infer<typeof exportListSchema>;

export interface ExportCreateInput {
  kind: ExportKind;
  stream_ids?: string[] | undefined;
  decision_ids?: string[] | undefined;
  from_time?: string | undefined;
  to_time?: string | undefined;
  include_payloads: "none" | "redacted";
}

function mutationOptions(): { csrfToken?: string } {
  const token = csrfToken();
  return token === undefined ? {} : { csrfToken: token };
}

export function fetchExports(
  cursor: string | null,
  signal?: AbortSignal,
): Promise<ExportList> {
  return apiRequest(
    withQuery("/v1/exports", { limit: 50, cursor: cursor ?? undefined }),
    exportListSchema,
    signal === undefined ? {} : { signal },
  );
}

export function createExport(input: ExportCreateInput): Promise<ExportSummary> {
  return apiRequest("/v1/exports", exportSummarySchema, {
    method: "POST",
    body: input,
    ...mutationOptions(),
  });
}

export interface ExportDownload {
  blob: Blob;
  filename: string;
}

export async function downloadExport(id: string): Promise<ExportDownload> {
  const response = await fetch(`/v1/exports/${encodeURIComponent(id)}/download`, {
    credentials: "same-origin",
  });
  if (!response.ok) {
    let detail = `Download failed with status ${response.status}.`;
    try {
      const body: unknown = await response.json();
      if (
        typeof body === "object" &&
        body !== null &&
        "detail" in body &&
        typeof body.detail === "string"
      ) {
        detail = body.detail;
      }
    } catch {
      // Non-JSON error body.
    }
    throw new Error(detail);
  }
  return { blob: await response.blob(), filename: `veritas-export-${id}.zip` };
}

export function isExpired(exported: ExportSummary): boolean {
  return exported.expires_at !== null && new Date(exported.expires_at).getTime() <= Date.now();
}
