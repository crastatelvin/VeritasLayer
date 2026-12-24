/** Authentication, invitation and API-key API helpers for the console. */

import { z } from "zod";

import { apiRequest, apiVoid, type RequestOptions } from "./api";
import { csrfToken, sessionSchema, type Session } from "./session";

function withCsrf(method: string, body?: unknown): RequestOptions {
  const token = csrfToken();
  if (body === undefined) {
    return token === undefined ? { method } : { method, csrfToken: token };
  }
  return token === undefined ? { method, body } : { method, body, csrfToken: token };
}

export function registerAccount(input: {
  email: string;
  password: string;
  name: string;
  orgName: string;
}): Promise<Session> {
  return apiRequest("/v1/auth/register", sessionSchema, {
    method: "POST",
    body: {
      email: input.email,
      password: input.password,
      name: input.name,
      org_name: input.orgName,
    },
  });
}

export async function requestPasswordReset(email: string): Promise<void> {
  await apiRequest("/v1/auth/password/forgot", z.object({ status: z.literal("accepted") }), {
    method: "POST",
    body: { email },
  });
}

export function resetPassword(token: string, password: string): Promise<void> {
  return apiVoid("/v1/auth/password/reset", {
    method: "POST",
    body: { token, password },
  });
}

export function acceptInvitation(input: {
  token: string;
  password: string;
  name: string;
}): Promise<Session> {
  return apiRequest("/v1/auth/invitations/accept", sessionSchema, {
    method: "POST",
    body: input,
  });
}

export const invitationSchema = z.object({
  id: z.string(),
  email: z.string(),
  role: z.string(),
  invited_by: z.string().nullable(),
  expires_at: z.string(),
  accepted_at: z.string().nullable(),
  revoked_at: z.string().nullable(),
  created_at: z.string(),
});

export type Invitation = z.infer<typeof invitationSchema>;

export const invitationListSchema = z.object({
  items: z.array(invitationSchema),
});

export function fetchInvitations(signal?: AbortSignal): Promise<z.infer<typeof invitationListSchema>> {
  return apiRequest(
    "/v1/members/invitations",
    invitationListSchema,
    signal === undefined ? {} : { signal },
  );
}

export function createInvitation(email: string, role: string): Promise<Invitation> {
  return apiRequest("/v1/members/invitations", invitationSchema, withCsrf("POST", { email, role }));
}

export const apiKeyCreatedSchema = z.object({
  id: z.string(),
  name: z.string(),
  key_prefix: z.string(),
  scopes: z.array(z.string()),
  project_id: z.string().nullable(),
  expires_at: z.string().nullable(),
  last_used_at: z.string().nullable(),
  revoked_at: z.string().nullable(),
  created_at: z.string(),
  key: z.string(),
  key_last4: z.string(),
});

export type ApiKeyCreated = z.infer<typeof apiKeyCreatedSchema>;

export function createApiKey(name: string, scopes: string[]): Promise<ApiKeyCreated> {
  return apiRequest("/v1/api-keys", apiKeyCreatedSchema, withCsrf("POST", { name, scopes }));
}
