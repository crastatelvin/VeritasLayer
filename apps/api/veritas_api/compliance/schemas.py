"""Request/response models for the compliance center."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_serializer, model_validator

from ..timeutil import isoformat_z

ComplianceStatus = Literal["met", "partial", "gap"]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class _UtcTimestamps(BaseModel):
    """Serialize every timestamp as UTC with a ``Z`` suffix, in JSON mode only."""

    @field_serializer(
        "period_start",
        "period_end",
        "computed_at",
        "observed_at",
        "expires_at",
        "attested_at",
        "freshness",
        "updated_at",
        "generated_at",
        check_fields=False,
        when_used="json",
    )
    def _serialize_utc(self, value: datetime | None) -> str | None:
        return None if value is None else isoformat_z(value)


class FrameworkSummary(_UtcTimestamps):
    id: uuid.UUID
    key: str
    name: str
    version: str
    authority: str
    source_url: str | None = None
    description: str
    sort_order: int
    control_count: int


class FrameworkList(BaseModel):
    items: list[FrameworkSummary]


class EvidenceReference(BaseModel):
    kind: str
    id: str
    label: str
    href: str | None = None


class AutomationEvidence(_UtcTimestamps):
    status: ComplianceStatus
    summary: str
    counts: dict[str, int] = Field(default_factory=dict)
    references: list[EvidenceReference] = Field(default_factory=list)
    observed_at: datetime | None = None


class AttestationView(_UtcTimestamps):
    status: Literal["met", "partial"]
    narrative: str
    narrative_hash: str
    owner_id: uuid.UUID
    owner_name: str | None = None
    attested_by: uuid.UUID
    attested_by_name: str | None = None
    attested_at: datetime
    expires_at: datetime
    expired: bool
    signature: str
    signing_key_id: str
    algorithm: str
    signed_payload: dict[str, Any]
    ledger_event_id: str | None = None


class ControlAssessment(_UtcTimestamps):
    id: uuid.UUID
    framework_key: str
    framework_name: str
    ref: str
    title: str
    description: str
    automation_key: str | None
    evidence_expectations: list[str]
    sort_order: int
    status: ComplianceStatus
    status_source: Literal["automation", "attestation", "none"]
    automation: AutomationEvidence | None = None
    attestation: AttestationView | None = None
    evidence_count: int
    freshness: datetime | None = None
    owner_id: uuid.UUID | None = None
    owner_name: str | None = None
    updated_at: datetime | None = None


class StatusSummary(BaseModel):
    met: int
    partial: int
    gap: int
    total: int
    attested: int
    stale_attestations: int


class ControlList(_UtcTimestamps):
    framework: FrameworkSummary | None = None
    period_start: datetime
    period_end: datetime
    computed_at: datetime
    summary: StatusSummary
    items: list[ControlAssessment]


class AttestRequest(_Strict):
    status: Literal["met", "partial"] = "met"
    narrative: str = Field(min_length=10, max_length=5000)
    owner_id: uuid.UUID
    expires_at: datetime
    period_start: datetime | None = None
    period_end: datetime | None = None

    @model_validator(mode="after")
    def _period_pair(self) -> AttestRequest:
        if (self.period_start is None) != (self.period_end is None):
            raise ValueError("period_start and period_end must be provided together")
        return self


class ReportRequest(_Strict):
    framework: str = Field(min_length=1, max_length=80)
    period_start: datetime
    period_end: datetime

    @model_validator(mode="after")
    def _ordered_period(self) -> ReportRequest:
        if self.period_end <= self.period_start:
            raise ValueError("period_end must be after period_start")
        return self


class ReportGap(BaseModel):
    control_id: uuid.UUID
    ref: str
    title: str
    status: ComplianceStatus
    reason: str


class ComplianceReport(_UtcTimestamps):
    id: str
    framework: FrameworkSummary
    period_start: datetime
    period_end: datetime
    generated_at: datetime
    generated_by: dict[str, str]
    summary: StatusSummary
    controls: list[ControlAssessment]
    gaps: list[ReportGap]
    attestations: list[ControlAssessment]
    report_hash: str
    ledger_event_id: str | None = None
    disclaimer: str
