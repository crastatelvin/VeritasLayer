"""Request/response models for ``POST /v1/ingest`` (strict: unknown fields rejected)."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

RiskClass = Literal["minimal", "limited", "high", "unacceptable", "standard"]
SpanKind = Literal["internal", "llm", "tool", "retrieval", "agent", "chain"]
SpanStatus = Literal["running", "ok", "error"]
Risk = Literal["low", "medium", "high", "critical", "unknown"]

_NAME_RE = r"^[A-Za-z0-9._-]+$"


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


def _require_aware(value: datetime | None) -> datetime | None:
    if value is not None and value.tzinfo is None:
        raise ValueError("timestamps must include a timezone")
    return value


class AgentIn(_Strict):
    name: str = Field(min_length=1, max_length=120, pattern=_NAME_RE)
    version: str = Field(min_length=1, max_length=64, pattern=_NAME_RE)
    framework: str | None = Field(default=None, max_length=64)
    risk_class: RiskClass | None = None


class TraceIn(_Strict):
    trace_id: str = Field(min_length=1, max_length=64)
    name: str | None = Field(default=None, max_length=200)
    status: SpanStatus = "running"
    started_at: datetime
    ended_at: datetime | None = None
    attributes: dict[str, Any] = Field(default_factory=dict)

    _aware = field_validator("started_at", "ended_at")(_require_aware)

    @model_validator(mode="after")
    def _ordered(self) -> TraceIn:
        if self.ended_at is not None and self.ended_at < self.started_at:
            raise ValueError("ended_at must not precede started_at")
        return self


class SpanIn(_Strict):
    span_id: str = Field(min_length=1, max_length=64)
    parent_span_id: str | None = Field(default=None, max_length=64)
    kind: SpanKind = "internal"
    name: str | None = Field(default=None, max_length=200)
    status: SpanStatus = "running"
    started_at: datetime
    ended_at: datetime | None = None
    attributes: dict[str, Any] = Field(default_factory=dict)

    _aware = field_validator("started_at", "ended_at")(_require_aware)

    @model_validator(mode="after")
    def _ordered(self) -> SpanIn:
        if self.ended_at is not None and self.ended_at < self.started_at:
            raise ValueError("ended_at must not precede started_at")
        return self


class EvidenceIn(_Strict):
    kind: str = Field(min_length=1, max_length=64)
    label: str = Field(min_length=1, max_length=200)
    content: Any = None
    source_uri: str | None = Field(default=None, max_length=2048)


class DecisionIn(_Strict):
    decision_id: str | None = Field(default=None, pattern=r"^dec_[0-9A-Za-z]{1,64}$")
    decision_type: str = Field(min_length=1, max_length=120)
    subject_ref: str | None = Field(default=None, max_length=512)
    outcome: str | None = Field(default=None, max_length=120)
    risk: Risk = "unknown"
    summary: str | None = Field(default=None, max_length=4000)
    rationale: str | None = Field(default=None, max_length=20_000)
    evidence: list[EvidenceIn] = Field(default_factory=list)
    attributes: dict[str, Any] = Field(default_factory=dict)
    occurred_at: datetime | None = None

    _aware = field_validator("occurred_at")(_require_aware)


class IngestRequest(_Strict):
    agent: AgentIn
    environment: str = Field(default="production", min_length=1, max_length=64, pattern=_NAME_RE)
    trace: TraceIn | None = None
    spans: list[SpanIn] = Field(default_factory=list)
    decisions: list[DecisionIn] = Field(default_factory=list)

    @model_validator(mode="after")
    def _consistent_batch(self) -> IngestRequest:
        if self.trace is None and not self.spans and not self.decisions:
            raise ValueError("provide at least one of trace, spans or decisions")
        if self.spans and self.trace is None:
            raise ValueError("spans require a trace")
        span_ids = [span.span_id for span in self.spans]
        if len(span_ids) != len(set(span_ids)):
            raise ValueError("span_id values must be unique within a batch")
        decision_ids = [d.decision_id for d in self.decisions if d.decision_id is not None]
        if len(decision_ids) != len(set(decision_ids)):
            raise ValueError("decision_id values must be unique within a batch")
        return self


class Receipt(BaseModel):
    event_id: str
    event_type: str
    stream_id: str
    seq: int
    event_hash: str
    occurred_at: str


class IngestResponse(BaseModel):
    receipts: list[Receipt]
