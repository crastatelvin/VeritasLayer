/** VeritasLayer TypeScript SDK for the /v1 ingest API. */

export { Veritas, SpanHandle, TraceHandle, VeritasApiError, type VeritasOptions } from "./client.ts";
export {
  resolveConfig,
  type RedactionOptions,
  type ResolvedConfig,
  type VeritasConfig,
} from "./config.ts";
export { redactString, redactValue } from "./redact.ts";
export type {
  AgentInput,
  DecisionInput,
  IngestRequest,
  IngestResponse,
  Receipt,
  Risk,
  RiskClass,
  SpanInput,
  SpanKind,
  SpanStatus,
  TraceInput,
} from "./types.ts";
