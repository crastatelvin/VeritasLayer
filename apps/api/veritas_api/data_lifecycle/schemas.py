"""Request/response models for retention, legal holds and DSAR workflows."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    field_serializer,
    field_validator,
    model_validator,
)

from ..timeutil import isoformat_z

DEFAULT_RETENTION_CLASS = "default"
DATA_CLASS_RE = r"^[A-Za-z0-9._:-]+$"


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class _UtcTimestamps(BaseModel):
    @field_serializer(
        "created_at",
        "updated_at",
        "released_at",
        "approved_at",
        "rejected_at",
        "completed_at",
        "effective_from",
        "retention_until",
        "requested_retention_until",
        "from_time",
        "to_time",
        when_used="json",
        check_fields=False,
    )
    def _serialize_utc(self, value: datetime | None) -> str | None:
        return None if value is None else isoformat_z(value)


def _aware(value: datetime | None) -> datetime | None:
    if value is not None and value.tzinfo is None:
        raise ValueError("timestamps must include a timezone")
    return value


# --- Retention ---------------------------------------------------------------


class RetentionPolicyCreateRequest(_Strict):
    project_id: uuid.UUID | None = None
    agent_id: uuid.UUID | None = None
    data_class: str = Field(
        default=DEFAULT_RETENTION_CLASS,
        min_length=1,
        max_length=64,
        pattern=DATA_CLASS_RE,
    )
    retention_days: int = Field(ge=1, le=36500)
    legal_basis: str | None = Field(default=None, max_length=500)

    @model_validator(mode="after")
    def _agent_needs_project(self) -> RetentionPolicyCreateRequest:
        if self.agent_id is not None and self.project_id is None:
            raise ValueError("project_id is required when agent_id is set")
        if self.legal_basis is not None:
            self.legal_basis = self.legal_basis.strip() or None
        return self


class RetentionPolicyPreviewRequest(_Strict):
    project_id: uuid.UUID | None = None
    agent_id: uuid.UUID | None = None
    data_class: str = Field(
        default=DEFAULT_RETENTION_CLASS,
        min_length=1,
        max_length=64,
        pattern=DATA_CLASS_RE,
    )
    retention_days: int = Field(ge=1, le=36500)

    @model_validator(mode="after")
    def _agent_needs_project(self) -> RetentionPolicyPreviewRequest:
        if self.agent_id is not None and self.project_id is None:
            raise ValueError("project_id is required when agent_id is set")
        return self


class RetentionPolicyView(_UtcTimestamps):
    id: uuid.UUID
    project_id: uuid.UUID | None
    agent_id: uuid.UUID | None
    data_class: str
    retention_days: int
    legal_basis: str | None
    created_at: datetime
    updated_at: datetime


class RetentionProjectView(_UtcTimestamps):
    id: uuid.UUID
    name: str
    plan: str
    retention_days: int
    default_days: int
    high_risk: bool
    eu_floor_days: int | None
    high_risk_agent_count: int


class RetentionAgentView(_UtcTimestamps):
    id: uuid.UUID
    project_id: uuid.UUID
    name: str
    version: str
    risk_class: str


class RetentionPolicyList(BaseModel):
    items: list[RetentionPolicyView]
    projects: list[RetentionProjectView]
    agents: list[RetentionAgentView]


class RetentionPreview(_UtcTimestamps):
    project_id: uuid.UUID | None
    agent_id: uuid.UUID | None
    data_class: str
    requested_days: int
    resolved_days: int
    floor_days: int | None
    floor_applies: bool
    below_floor: bool
    warning: str | None
    effective_from: datetime
    requested_retention_until: datetime
    retention_until: datetime


# --- Legal holds -------------------------------------------------------------


class LegalHoldCreateRequest(_Strict):
    project_id: uuid.UUID
    reason: str = Field(min_length=3, max_length=2000)
    agent: str | None = Field(default=None, max_length=120)
    subject_ref: str | None = Field(default=None, max_length=512)
    decision_id: str | None = Field(default=None, max_length=128)
    from_time: datetime | None = None
    to_time: datetime | None = None

    _aware = field_validator("from_time", "to_time")(_aware)

    @model_validator(mode="after")
    def _normalise(self) -> LegalHoldCreateRequest:
        self.reason = self.reason.strip()
        if len(self.reason) < 3:
            raise ValueError("reason must contain at least 3 characters")
        for field in ("agent", "subject_ref", "decision_id"):
            value = getattr(self, field)
            if value is not None:
                stripped = value.strip()
                setattr(self, field, stripped or None)
        if (
            self.from_time is not None
            and self.to_time is not None
            and self.from_time > self.to_time
        ):
            raise ValueError("from_time must not be after to_time")
        return self


class LegalHoldView(_UtcTimestamps):
    id: uuid.UUID
    project_id: uuid.UUID
    project_name: str | None = None
    scope: dict[str, Any]
    reason: str
    created_by: uuid.UUID | None
    created_at: datetime
    released_by: uuid.UUID | None
    released_at: datetime | None
    active: bool


class LegalHoldList(BaseModel):
    items: list[LegalHoldView]


# --- DSAR --------------------------------------------------------------------


class DsarCreateRequest(_Strict):
    kind: Literal["access", "erasure"]
    subject_ref: str = Field(min_length=1, max_length=512)
    display_ref: str | None = Field(default=None, max_length=256)
    legal_basis: str | None = Field(default=None, max_length=500)

    @model_validator(mode="after")
    def _trim(self) -> DsarCreateRequest:
        self.subject_ref = self.subject_ref.strip()
        if not self.subject_ref:
            raise ValueError("subject_ref must not be blank")
        if self.display_ref is not None:
            self.display_ref = self.display_ref.strip() or None
        if self.legal_basis is not None:
            self.legal_basis = self.legal_basis.strip() or None
        return self


class DsarApproveRequest(_Strict):
    legal_basis: str | None = Field(default=None, max_length=500)

    @model_validator(mode="after")
    def _trim(self) -> DsarApproveRequest:
        if self.legal_basis is not None:
            self.legal_basis = self.legal_basis.strip() or None
        return self


class DsarRejectRequest(_Strict):
    reason: str = Field(min_length=3, max_length=2000)

    @model_validator(mode="after")
    def _trim(self) -> DsarRejectRequest:
        self.reason = self.reason.strip()
        if len(self.reason) < 3:
            raise ValueError("reason must contain at least 3 characters")
        return self


class DsarView(_UtcTimestamps):
    id: uuid.UUID
    kind: Literal["access", "erasure"]
    subject_id: uuid.UUID
    subject_ref_hash: str
    display_ref: str | None
    status: Literal[
        "received",
        "verifying",
        "approved",
        "rejected",
        "executing",
        "completed",
        "partially_completed",
    ]
    requested_by: uuid.UUID | None
    approved_by: uuid.UUID | None
    legal_basis: str | None
    result: dict[str, Any]
    created_at: datetime
    approved_at: datetime | None
    rejected_at: datetime | None
    rejection_reason: str | None
    completed_at: datetime | None


class DsarList(BaseModel):
    items: list[DsarView]
