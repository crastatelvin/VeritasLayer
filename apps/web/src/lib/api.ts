import { z } from "zod";

const API_BASE_URL: string = import.meta.env["VITE_API_BASE_URL"] ?? "";

export interface ProblemDetails {
  type: string;
  title: string;
  status: number;
  detail?: string | undefined;
  code?: string | undefined;
  request_id?: string | undefined;
  errors?: Array<{ field?: string | undefined; message: string }> | undefined;
}

const problemSchema = z
  .object({
    type: z.string().optional(),
    title: z.string().optional(),
    status: z.number().optional(),
    detail: z.string().optional(),
    code: z.string().optional(),
    request_id: z.string().optional(),
    errors: z
      .array(
        z.object({
          field: z.string().optional(),
          message: z.string(),
        }),
      )
      .optional(),
  })
  .passthrough();

export class ApiError extends Error {
  readonly status: number;
  readonly code: string | undefined;
  readonly requestId: string | undefined;
  readonly detail: string | undefined;
  readonly problem: ProblemDetails | null;

  constructor(
    message: string,
    options: {
      status: number;
      code?: string | undefined;
      requestId?: string | undefined;
      detail?: string | undefined;
      problem?: ProblemDetails | null | undefined;
    },
  ) {
    super(message);
    this.name = "ApiError";
    this.status = options.status;
    this.code = options.code;
    this.requestId = options.requestId;
    this.detail = options.detail;
    this.problem = options.problem ?? null;
  }
}

export function isUnauthenticated(error: unknown): boolean {
  return error instanceof ApiError && error.status === 401;
}

export interface RequestOptions {
  method?: string;
  body?: unknown;
  /** CSRF token for cookie-authenticated mutations (never stored in localStorage). */
  csrfToken?: string;
  signal?: AbortSignal;
  headers?: Record<string, string>;
}

/** Append defined, non-empty query parameters to a path. */
export function withQuery(
  path: string,
  params: Record<string, string | number | undefined | null>,
): string {
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value !== undefined && value !== null && value !== "") {
      search.set(key, String(value));
    }
  }
  const query = search.toString();
  return query ? `${path}?${query}` : path;
}

function parseProblem(raw: unknown, status: number): ProblemDetails | null {
  const parsed = problemSchema.safeParse(raw);
  if (!parsed.success) {
    return null;
  }
  const data = parsed.data;
  const problem: ProblemDetails = {
    type: data.type ?? "about:blank",
    title: data.title ?? "Request failed",
    status: data.status ?? status,
  };
  if (data.detail !== undefined) problem.detail = data.detail;
  if (data.code !== undefined) problem.code = data.code;
  if (data.request_id !== undefined) problem.request_id = data.request_id;
  if (data.errors !== undefined) problem.errors = data.errors;
  return problem;
}

async function apiFetch(path: string, options: RequestOptions): Promise<Response> {
  const headers = new Headers(options.headers);
  headers.set("Accept", "application/json");
  if (options.body !== undefined) {
    headers.set("Content-Type", "application/json");
  }
  if (options.csrfToken !== undefined) {
    headers.set("X-VL-CSRF", options.csrfToken);
  }

  const init: RequestInit = {
    method: options.method ?? "GET",
    headers,
    credentials: "same-origin",
  };
  if (options.body !== undefined) {
    init.body = JSON.stringify(options.body);
  }
  if (options.signal !== undefined) {
    init.signal = options.signal;
  }

  let response: Response;
  try {
    response = await fetch(`${API_BASE_URL}${path}`, init);
  } catch (error) {
    if (error instanceof DOMException && error.name === "AbortError") {
      throw error;
    }
    throw new ApiError("Cannot reach the VeritasLayer API. Is the API server running?", {
      status: 0,
    });
  }

  if (!response.ok) {
    let raw: unknown = null;
    try {
      raw = await response.json();
    } catch {
      // Non-JSON error body (proxy error, HTML page, empty response).
    }
    const problem = parseProblem(raw, response.status);
    const message =
      problem?.detail ?? problem?.title ?? `Request failed with status ${response.status}`;
    throw new ApiError(message, {
      status: response.status,
      code: problem?.code,
      requestId: problem?.request_id,
      detail: problem?.detail,
      problem,
    });
  }
  return response;
}

/**
 * Typed fetch wrapper. Parses RFC 9457 problem+json errors into ApiError and
 * validates successful responses with the provided Zod schema.
 */
export async function apiRequest<T>(
  path: string,
  schema: z.ZodType<T>,
  options: RequestOptions = {},
): Promise<T> {
  const response = await apiFetch(path, options);
  const payload: unknown = await response.json();
  return schema.parse(payload);
}

/** Fetch wrapper for endpoints with no response body (204). */
export async function apiVoid(path: string, options: RequestOptions = {}): Promise<void> {
  const response = await apiFetch(path, options);
  if (response.status !== 204) {
    await response.text();
  }
}
