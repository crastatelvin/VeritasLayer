/**
 * Basic client-side redaction (alpha). Runs before anything leaves the process;
 * the API redacts again server-side. Not reversible and not a substitute for
 * structured redaction policies.
 */

import type { RedactionOptions } from "./config.ts";

const SENSITIVE_KEY =
  /^(password|passwd|secret|token|access_token|refresh_token|api_?key|authorization|cookie|set-cookie|private_key|client_secret)$/i;

const PATTERNS: ReadonlyArray<readonly [RegExp, string]> = [
  [/\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\b/g, "[REDACTED:jwt]"],
  [/\bvl_live_[A-Za-z0-9_]{16,}\b/g, "[REDACTED:api_key]"],
  [/\bsk-[A-Za-z0-9_-]{16,}\b/g, "[REDACTED:api_key]"],
  [/\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b/g, "[REDACTED:email]"],
  [/\+\d{8,15}\b/g, "[REDACTED:phone]"],
];

const MAX_DEPTH = 32;

export function redactString(value: string, options: Required<RedactionOptions>): string {
  if (!options.patterns) {
    return value;
  }
  let result = value;
  for (const [pattern, replacement] of PATTERNS) {
    result = result.replace(pattern, replacement);
  }
  return result;
}

export function redactValue(
  value: unknown,
  options: Required<RedactionOptions>,
  depth = 0,
): unknown {
  if (depth > MAX_DEPTH) {
    return "[REDACTED:depth]";
  }
  if (typeof value === "string") {
    return redactString(value, options);
  }
  if (Array.isArray(value)) {
    return value.map((item) => redactValue(item, options, depth + 1));
  }
  if (value !== null && typeof value === "object") {
    const output: Record<string, unknown> = {};
    for (const [key, item] of Object.entries(value as Record<string, unknown>)) {
      output[key] =
        options.sensitiveKeys && SENSITIVE_KEY.test(key)
          ? "[REDACTED:secret]"
          : redactValue(item, options, depth + 1);
    }
    return output;
  }
  return value;
}
