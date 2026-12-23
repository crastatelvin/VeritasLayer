/** SDK input and API response types (mirrors the v2 ingest schema). */

export type SpanKind = "internal" | "llm" | "tool" | "retrieval" | "agent" | "chain";
export type SpanStatus = "running" | "ok" | "error";
export type RiskClass = "minimal" | "limited" | "high" | "unacceptable" | "standard";
export type Risk = "low" | "medium" | "high" | "critical" | "unknown";

export interface AgentInput {
  name: string;
  version: string;
  framework?: string;
  risk_class?: RiskClass;
}

export interface TraceInput {
  trace_id?: string;
  name?: string;
  status?: SpanStatus;
  started_at?: string | Date;
  ended_at?: string | Date;
  attributes?: Record<string, unknown>;
}

export interface SpanInput {
  span_id?: string;
  parent_span_id?: string;
  kind?: SpanKind;
  name?: string;
  status?: SpanStatus;
  started_at?: string | Date;
  ended_at?: string | Date;
  attributes?: Record<string, unknown>;
}

export interface DecisionInput {
  decision_id?: string;
  decision_type: string;
  subject_ref?: string;
  outcome?: string;
  risk?: Risk;
  summary?: string;
  rationale?: string;
  attributes?: Record<string, unknown>;
  occurred_at?: string | Date;
}

export interface IngestRequest {
  agent: AgentInput;
  environment: string;
  trace?: {
    trace_id: string;
    name?: string;
    status: SpanStatus;
    started_at: string;
    ended_at?: string;
    attributes: Record<string, unknown>;
  };
  spans: Array<{
    span_id: string;
    parent_span_id?: string;
    kind: SpanKind;
    name?: string;
    status: SpanStatus;
    started_at: string;
    ended_at?: string;
    attributes: Record<string, unknown>;
  }>;
  decisions: Array<{
    decision_id?: string;
    decision_type: string;
    subject_ref?: string;
    outcome?: string;
    risk: Risk;
    summary?: string;
    rationale?: string;
    attributes: Record<string, unknown>;
    occurred_at?: string;
  }>;
}

export interface Receipt {
  event_id: string;
  event_type: string;
  stream_id: string;
  seq: number;
  event_hash: string;
  occurred_at: string;
}

export interface IngestResponse {
  receipts: Receipt[];
}
