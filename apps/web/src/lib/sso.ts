import { z } from "zod";

import { apiRequest, apiVoid } from "./api";
import { csrfToken } from "./session";

/** OIDC SSO provider configuration and login entry points. */

export const ssoProviderSchema = z.object({
  id: z.string(),
  issuer: z.string(),
  client_id: z.string(),
  scopes: z.string(),
  allowed_domains: z.array(z.string()),
  default_role: z.string(),
  group_role_map: z.record(z.string(), z.string()),
  enabled: z.boolean(),
  created_at: z.string(),
  updated_at: z.string(),
});

export type SsoProvider = z.infer<typeof ssoProviderSchema>;

export const ssoProviderListSchema = z.object({
  items: z.array(ssoProviderSchema),
});

export const ssoStartSchema = z.object({
  authorization_url: z.string(),
  issuer: z.string(),
});

export type SsoStart = z.infer<typeof ssoStartSchema>;

export const JIT_ROLES = [
  "admin",
  "compliance_officer",
  "approver",
  "developer",
  "auditor",
  "viewer",
] as const;

export interface SsoProviderInput {
  issuer: string;
  client_id: string;
  client_secret?: string | undefined;
  allowed_domains: string[];
  default_role: string;
  group_role_map: Record<string, string>;
  enabled: boolean;
}

function mutationOptions(): { csrfToken?: string } {
  const token = csrfToken();
  return token === undefined ? {} : { csrfToken: token };
}

export function fetchSsoProviders(signal?: AbortSignal): Promise<{ items: SsoProvider[] }> {
  return apiRequest(
    "/v1/auth/sso/providers",
    ssoProviderListSchema,
    signal === undefined ? {} : { signal },
  );
}

export function createSsoProvider(input: SsoProviderInput): Promise<SsoProvider> {
  return apiRequest("/v1/auth/sso/providers", ssoProviderSchema, {
    method: "POST",
    body: input,
    ...mutationOptions(),
  });
}

export function updateSsoProvider(
  id: string,
  input: Partial<SsoProviderInput>,
): Promise<SsoProvider> {
  return apiRequest(`/v1/auth/sso/providers/${encodeURIComponent(id)}`, ssoProviderSchema, {
    method: "PATCH",
    body: input,
    ...mutationOptions(),
  });
}

export function deleteSsoProvider(id: string): Promise<void> {
  return apiVoid(`/v1/auth/sso/providers/${encodeURIComponent(id)}`, {
    method: "DELETE",
    ...mutationOptions(),
  });
}

export function startSso(orgSlug: string, domain?: string): Promise<SsoStart> {
  const params = new URLSearchParams({ org_slug: orgSlug });
  if (domain !== undefined && domain !== "") {
    params.set("domain", domain);
  }
  return apiRequest(`/v1/auth/sso/start?${params.toString()}`, ssoStartSchema);
}

export function ssoCallbackUrl(): string {
  return `${window.location.origin}/v1/auth/sso/callback`;
}
