import { z } from "zod";

import { apiRequest, apiVoid } from "./api";

export const sessionSchema = z.object({
  auth: z.enum(["session", "api_key"]),
  user: z
    .object({
      id: z.string(),
      email: z.string(),
      name: z.string(),
    })
    .nullable(),
  org: z.object({
    id: z.string(),
    name: z.string(),
    slug: z.string(),
    role: z.string().nullable(),
  }),
  scopes: z.array(z.string()),
  session_expires_at: z.string().nullable(),
});

export type Session = z.infer<typeof sessionSchema>;

export function fetchSession(signal?: AbortSignal): Promise<Session> {
  return apiRequest("/v1/auth/me", sessionSchema, signal === undefined ? {} : { signal });
}

export function sessionQueryOptions() {
  return {
    queryKey: ["session"] as const,
    queryFn: ({ signal }: { signal: AbortSignal }) => fetchSession(signal),
    retry: false,
    staleTime: 60_000,
  };
}

/** Double-submit CSRF token from the JS-readable cookie (never persisted elsewhere). */
export function csrfToken(): string | undefined {
  const entry = document.cookie
    .split("; ")
    .find((cookie) => cookie.startsWith("vl_csrf="));
  return entry?.slice("vl_csrf=".length);
}

export async function login(email: string, password: string): Promise<Session> {
  return apiRequest("/v1/auth/login", sessionSchema, {
    method: "POST",
    body: { email, password },
  });
}

export async function logout(): Promise<void> {
  const token = csrfToken();
  await apiVoid("/v1/auth/logout", token === undefined ? { method: "POST" } : { method: "POST", csrfToken: token });
}
