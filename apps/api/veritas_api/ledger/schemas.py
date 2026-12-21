"""Response models for ledger and decision read APIs."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel


class LedgerEventSummary(BaseModel):
    event_id: str
    event_type: str
    stream_id: str
    seq: int
    global_seq: int
    occurred_at: datetime
    received_at: datetime
    trace_id: str | None = None
    span_id: str | None = None
    actor: dict[str, Any] | None = None
    decision: dict[str, Any] | None = None


class LedgerEventDetail(LedgerEventSummary):
    project_id: uuid.UUID
    event_hash: str
    prev_hash: str
    payload_ref: str | None = None
    plaintext_hash: str | None = None
    ciphertext_hash: str | None = None
    key_id: uuid.UUID | None = None
    envelope: dict[str, Any]


class LedgerEventList(BaseModel):
    items: list[LedgerEventSummary]
    next_cursor: str | None = None


class LedgerStream(BaseModel):
    stream_id: str
    event_count: int
    first_seq: int
    head_seq: int
    last_event_at: datetime | None
    checkpointed_seq: int


class LedgerStreamList(BaseModel):
    items: list[LedgerStream]
    next_cursor: str | None = None


class CheckpointSummary(BaseModel):
    stream_id: str
    to_seq: int
    from_seq: int
    event_count: int
    merkle_root: str
    head_event_hash: str
    prev_checkpoint_hash: str
    checkpoint_hash: str
    algorithm: str
    signing_key_id: uuid.UUID
    signature: str
    created_at: datetime


class CheckpointList(BaseModel):
    items: list[CheckpointSummary]
    next_cursor: str | None = None


class SigningKeySummary(BaseModel):
    id: uuid.UUID
    algorithm: str
    fingerprint: str
    public_key: str
    status: str
    valid_from: datetime | None
    valid_until: datetime | None
    created_at: datetime
    retired_at: datetime | None


class SigningKeyList(BaseModel):
    items: list[SigningKeySummary]
    next_cursor: str | None = None


class InclusionProof(BaseModel):
    mode: str = "inclusion"
    event_id: str
    event_hash: str
    index: int
    tree_size: int
    merkle_root: str
    audit_path: list[str]
    checkpoint: dict[str, Any]


class ConsistencyProof(BaseModel):
    mode: str = "consistency"
    stream_id: str
    first_to_seq: int
    second_to_seq: int
    first_root: str
    second_root: str
    consistency_path: list[str]
    first_checkpoint: dict[str, Any]
    second_checkpoint: dict[str, Any]


class DecisionSummary(BaseModel):
    decision_id: str
    decision_type: str
    outcome: str | None
    risk: str
    status: str
    summary: str | None
    project_id: uuid.UUID
    agent_id: uuid.UUID | None
    trace_id: str | None
    ledger_event_id: str | None
    occurred_at: datetime
    created_at: datetime


class DecisionList(BaseModel):
    items: list[DecisionSummary]
    next_cursor: str | None = None


class DecisionEvidenceItem(BaseModel):
    kind: str
    label: str
    content_ref: str | None
    content_hash: str | None
    source_event_id: str | None
    created_at: datetime


class DecisionDetail(DecisionSummary):
    subject_ref_hash: str | None
    attributes: dict[str, Any]
    evidence: list[DecisionEvidenceItem]


class TraceSpan(BaseModel):
    span_id: str
    parent_span_id: str | None
    kind: str
    name: str | None
    status: str
    started_at: datetime
    ended_at: datetime | None
    attributes: dict[str, Any]


class DecisionTrace(BaseModel):
    trace_id: str
    name: str | None
    status: str
    started_at: datetime
    ended_at: datetime | None
    attributes: dict[str, Any]
    spans: list[TraceSpan]
    events: list[LedgerEventSummary]
