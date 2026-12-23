import { z } from "zod";

import { apiRequest, withQuery } from "./api";

/** Ledger search over redacted projections (never encrypted payloads). */

export const searchKindSchema = z.enum(["decision", "trace", "agent"]);
export type SearchKind = z.infer<typeof searchKindSchema>;

export const searchResultSchema = z.object({
  kind: searchKindSchema,
  id: z.string(),
  title: z.string(),
  subtitle: z.string().nullable(),
  project_id: z.string(),
  occurred_at: z.string(),
  snippet: z.string().nullable(),
  href: z.string().nullable(),
});

export type SearchResult = z.infer<typeof searchResultSchema>;

export const searchResultListSchema = z.object({
  query: z.string(),
  items: z.array(searchResultSchema),
  next_cursor: z.string().nullable(),
});

export type SearchResultList = z.infer<typeof searchResultListSchema>;

export interface SearchFilters {
  q: string;
  kind?: SearchKind | undefined;
}

export function fetchSearch(
  filters: SearchFilters,
  cursor: string | null,
  signal?: AbortSignal,
): Promise<SearchResultList> {
  return apiRequest(
    withQuery("/v1/search", {
      q: filters.q,
      kind: filters.kind,
      cursor: cursor ?? undefined,
      limit: 50,
    }),
    searchResultListSchema,
    signal === undefined ? {} : { signal },
  );
}
