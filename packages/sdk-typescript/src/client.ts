/**
 * VeritasLayer TypeScript SDK client for the /v1 ingest API.
 *
 * ```ts
 * const client = new Veritas({ apiKey: process.env.VERITAS_API_KEY });
 * const trace = client.startTrace({ name: "support-agent" });
 * const span = trace.span({ kind: "llm", name: "draft-answer" });
 * trace.recordDecision({ decision_type: "refund", outcome: "approve" });
 * span.end();
 * await client.close();
 * ```
 *
 * Events are buffered per trace and sent in batches on `flushIntervalMs`,
 * `flush()` or `close()`. Failed batches retry with exponential backoff
 * (honouring `Retry-After`) while reusing the same `Idempotency-Key`, so a retry
 * can never duplicate a batch.
 */

import { randomBytes, randomUUID } from "node:crypto";

import { resolveConfig, type VeritasConfig, type ResolvedConfig } from "./config.ts";
import { redactValue } from "./redact.ts";
import type {
  AgentInput,
  DecisionInput,
  IngestRequest,
  IngestResponse,
  SpanInput,
  TraceInput,
} from "./types.ts";

export class VeritasApiError extends Error {
  readonly status: number;
  readonly requestId: string | undefined;

  constructor(status: number, message: string, requestId?: string) {
    super(message);
    this.name = "VeritasApiError";
    this.status = status;
    this.requestId = requestId;
  }
}

function hexId(bytes: number): string {
  return randomBytes(bytes).toString("hex");
}

function toIso(value: string | Date | undefined, fallback: () => Date): string {
  if (value === undefined) {
    return fallback().toISOString();
  }
  return (value instanceof Date ? value : new Date(value)).toISOString();
}

interface TraceState {
  request: IngestRequest;
}

type PendingItem =
  | { kind: "span"; value: IngestRequest["spans"][number] }
  | { kind: "decision"; value: IngestRequest["decisions"][number] };

export class SpanHandle {
  readonly spanId: string;
  readonly #item: IngestRequest["spans"][number];
  readonly #now: () => Date;

  constructor(item: IngestRequest["spans"][number], now: () => Date) {
    this.spanId = item.span_id;
    this.#item = item;
    this.#now = now;
  }

  end(attributes?: Record<string, unknown>, redactor?: (value: unknown) => unknown): void {
    this.#item.ended_at = this.#now().toISOString();
    this.#item.status = "ok";
    if (attributes !== undefined) {
      const extra = redactor === undefined ? attributes : redactor(attributes);
      this.#item.attributes = {
        ...this.#item.attributes,
        ...(extra as Record<string, unknown>),
      };
    }
  }
}

export class TraceHandle {
  readonly id: string;
  readonly #client: Veritas;
  readonly #state: TraceState;

  constructor(client: Veritas, state: TraceState) {
    this.#client = client;
    this.#state = state;
    this.id = state.request.trace?.trace_id ?? "";
  }

  span(input: SpanInput = {}): SpanHandle {
    return this.#client._addSpan(this.#state, input);
  }

  recordDecision(input: DecisionInput): void {
    this.#client._addDecision(this.#state, input);
  }

  flush(): Promise<void> {
    return this.#client.flush();
  }
}

export interface VeritasOptions {
  agent?: AgentInput;
  environment?: string;
}

export class Veritas {
  readonly config: ResolvedConfig;
  readonly agent: AgentInput;
  readonly environment: string;
  #traces = new Map<string, TraceState>();
  #loose: IngestRequest["decisions"] = [];
  #timer: ReturnType<typeof setInterval> | undefined;
  #chain: Promise<void> = Promise.resolve();

  constructor(config: VeritasConfig = {}, options: VeritasOptions = {}) {
    this.config = resolveConfig(config);
    this.agent = options.agent ?? { name: "typescript-sdk", version: "1.0.0" };
    this.environment = options.environment ?? "production";
    if (this.config.flushIntervalMs > 0) {
      this.#timer = setInterval(() => {
        void this.flush().catch((error: unknown) => this.config.onError?.(error));
      }, this.config.flushIntervalMs);
      this.#timer.unref?.();
    }
  }

  startTrace(input: TraceInput = {}): TraceHandle {
    const traceId = input.trace_id ?? hexId(16);
    const request: IngestRequest = {
      agent: this.agent,
      environment: this.environment,
      trace: {
        trace_id: traceId,
        ...(input.name === undefined ? {} : { name: input.name }),
        status: input.status ?? "ok",
        started_at: toIso(input.started_at, this.config.now),
        attributes: this.#redact(input.attributes ?? {}) as Record<string, unknown>,
      },
      spans: [],
      decisions: [],
    };
    if (input.ended_at !== undefined) {
      request.trace!.ended_at = toIso(input.ended_at, this.config.now);
    }
    const state: TraceState = { request };
    this.#traces.set(traceId, state);
    return new TraceHandle(this, state);
  }

  recordDecision(input: DecisionInput): void {
    this.#loose.push(this.#decision(input));
  }

  _addSpan(state: TraceState, input: SpanInput): SpanHandle {
    const item: IngestRequest["spans"][number] = {
      span_id: input.span_id ?? hexId(8),
      ...(input.parent_span_id === undefined ? {} : { parent_span_id: input.parent_span_id }),
      kind: input.kind ?? "internal",
      ...(input.name === undefined ? {} : { name: input.name }),
      status: input.status ?? "running",
      started_at: toIso(input.started_at, this.config.now),
      attributes: this.#redact(input.attributes ?? {}) as Record<string, unknown>,
    };
    if (input.ended_at !== undefined) {
      item.ended_at = toIso(input.ended_at, this.config.now);
    }
    state.request.spans.push(item);
    return new SpanHandle(item, this.config.now);
  }

  _addDecision(state: TraceState, input: DecisionInput): void {
    state.request.decisions.push(this.#decision(input));
  }

  #decision(input: DecisionInput): IngestRequest["decisions"][number] {
    return {
      ...(input.decision_id === undefined ? {} : { decision_id: input.decision_id }),
      decision_type: input.decision_type,
      ...(input.subject_ref === undefined ? {} : { subject_ref: input.subject_ref }),
      ...(input.outcome === undefined ? {} : { outcome: input.outcome }),
      risk: input.risk ?? "unknown",
      ...(input.summary === undefined ? {} : { summary: input.summary }),
      ...(input.rationale === undefined ? {} : { rationale: input.rationale }),
      attributes: this.#redact(input.attributes ?? {}) as Record<string, unknown>,
      ...(input.occurred_at === undefined
        ? {}
        : { occurred_at: toIso(input.occurred_at, this.config.now) }),
    };
  }

  #redact(value: unknown): unknown {
    return redactValue(value, this.config.redaction);
  }

  flush(): Promise<void> {
    this.#chain = this.#chain.then(() => this.#flushOnce());
    return this.#chain;
  }

  async #flushOnce(): Promise<void> {
    for (const state of this.#traces.values()) {
      const pending: PendingItem[] = [
        ...state.request.spans.map((value) => ({ kind: "span" as const, value })),
        ...state.request.decisions.map((value) => ({ kind: "decision" as const, value })),
      ];
      while (pending.length > 0) {
        const chunk = pending.slice(0, this.config.batchSize);
        const request: IngestRequest = {
          agent: state.request.agent,
          environment: state.request.environment,
          trace: state.request.trace,
          spans: chunk.filter((item) => item.kind === "span").map((item) => item.value as IngestRequest["spans"][number]),
          decisions: chunk
            .filter((item) => item.kind === "decision")
            .map((item) => item.value as IngestRequest["decisions"][number]),
        };
        await this.#post(request);
        pending.splice(0, chunk.length);
        state.request.spans = pending
          .filter((item) => item.kind === "span")
          .map((item) => item.value as IngestRequest["spans"][number]);
        state.request.decisions = pending
          .filter((item) => item.kind === "decision")
          .map((item) => item.value as IngestRequest["decisions"][number]);
      }
    }
    if (this.#loose.length > 0) {
      while (this.#loose.length > 0) {
        const chunk = this.#loose.splice(0, this.config.batchSize);
        await this.#post({ agent: this.agent, environment: this.environment, spans: [], decisions: chunk });
      }
    }
  }

  async #post(request: IngestRequest): Promise<IngestResponse> {
    if (this.config.apiKey === undefined) {
      throw new Error("VeritasLayer API key is required (apiKey or VERITAS_API_KEY)");
    }
    const body = JSON.stringify(request);
    const idempotencyKey = randomUUID();
    let attempt = 0;
    for (;;) {
      const controller = new AbortController();
      const timer = setTimeout(() => controller.abort(), this.config.timeoutMs);
      try {
        const response = await this.config.fetch(`${this.config.baseUrl}/v1/ingest`, {
          method: "POST",
          headers: {
            Authorization: `Bearer ${this.config.apiKey}`,
            "Content-Type": "application/json",
            "Idempotency-Key": idempotencyKey,
          },
          body,
          signal: controller.signal,
        });
        if (response.ok) {
          return (await response.json()) as IngestResponse;
        }
        const retryable = response.status === 429 || response.status >= 500;
        if (retryable && attempt < this.config.maxRetries) {
          const retryAfter = Number(response.headers.get("retry-after"));
          const delay = Number.isFinite(retryAfter) && retryAfter > 0
            ? retryAfter * 1000
            : this.#backoff(attempt);
          attempt += 1;
          await this.config.sleep(delay);
          continue;
        }
        const requestId = response.headers.get("x-request-id") ?? undefined;
        throw new VeritasApiError(
          response.status,
          `VeritasLayer ingest failed with status ${response.status}: ${(await response.text()).slice(0, 300)}`,
          requestId,
        );
      } catch (error) {
        if (error instanceof VeritasApiError) {
          throw error;
        }
        if (attempt < this.config.maxRetries) {
          attempt += 1;
          await this.config.sleep(this.#backoff(attempt));
          continue;
        }
        throw error;
      } finally {
        clearTimeout(timer);
      }
    }
  }

  #backoff(attempt: number): number {
    return Math.min(30_000, 250 * 2 ** attempt);
  }

  async close(): Promise<void> {
    if (this.#timer !== undefined) {
      clearInterval(this.#timer);
      this.#timer = undefined;
    }
    await this.flush();
  }
}
