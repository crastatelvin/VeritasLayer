import { z } from "zod";

import { apiRequest } from "./api";

export const versionResponseSchema = z.object({
  name: z.string(),
  service: z.string(),
  version: z.string(),
  api_version: z.string(),
  environment: z.string(),
  event_spec_version: z.string(),
});

export type VersionResponse = z.infer<typeof versionResponseSchema>;

export function fetchVersion(signal?: AbortSignal): Promise<VersionResponse> {
  return apiRequest(
    "/v1/version",
    versionResponseSchema,
    signal === undefined ? {} : { signal },
  );
}
