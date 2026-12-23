/**
 * VeritasLayer TypeScript SDK configuration (alpha).
 *
 * Every field is optional: the API key and base URL also come from
 * `VERITAS_API_KEY` / `VERITAS_BASE_URL`. `fetch`, `sleep` and `now` are
 * injectable so tests run against a mock server with no real timers.
 */

export interface RedactionOptions {
  /** Redact values whose key looks sensitive (password, token, api_key, ...). */
  sensitiveKeys?: boolean;
  /** Redact email / JWT / API-key / phone-like values inside strings. */
  patterns?: boolean;
}

export interface VeritasConfig {
  apiKey?: string;
  baseUrl?: string;
  timeoutMs?: number;
  maxRetries?: number;
  /** Maximum events per HTTP request; larger traces are split. */
  batchSize?: number;
  /** Auto-flush interval in ms; 0 disables the timer. */
  flushIntervalMs?: number;
  redaction?: RedactionOptions;
  fetch?: typeof fetch;
  sleep?: (ms: number) => Promise<void>;
  now?: () => Date;
  /** Called when a background flush ultimately fails. */
  onError?: (error: unknown) => void;
}

export interface ResolvedConfig {
  apiKey: string | undefined;
  baseUrl: string;
  timeoutMs: number;
  maxRetries: number;
  batchSize: number;
  flushIntervalMs: number;
  redaction: Required<RedactionOptions>;
  fetch: typeof fetch;
  sleep: (ms: number) => Promise<void>;
  now: () => Date;
  onError: ((error: unknown) => void) | undefined;
}

const DEFAULT_BASE_URL = "http://127.0.0.1:8000";

function env(name: string): string | undefined {
  const value = process.env[name];
  return value === undefined || value === "" ? undefined : value;
}

export function resolveConfig(config: VeritasConfig = {}): ResolvedConfig {
  const apiKey = config.apiKey ?? env("VERITAS_API_KEY");
  const baseUrl = (config.baseUrl ?? env("VERITAS_BASE_URL") ?? DEFAULT_BASE_URL).replace(
    /\/+$/,
    "",
  );
  const batchSize = config.batchSize ?? 100;
  if (batchSize < 1) {
    throw new Error("batchSize must be at least 1");
  }
  return {
    apiKey,
    baseUrl,
    timeoutMs: config.timeoutMs ?? 10_000,
    maxRetries: config.maxRetries ?? 3,
    batchSize,
    flushIntervalMs: config.flushIntervalMs ?? 2_000,
    redaction: {
      sensitiveKeys: config.redaction?.sensitiveKeys ?? true,
      patterns: config.redaction?.patterns ?? true,
    },
    fetch: config.fetch ?? globalThis.fetch,
    sleep:
      config.sleep ?? ((ms: number) => new Promise((resolve) => setTimeout(resolve, ms))),
    now: config.now ?? (() => new Date()),
    onError: config.onError,
  };
}
