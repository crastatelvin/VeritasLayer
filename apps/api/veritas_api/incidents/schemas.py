"""Request/response models for the incident register."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_serializer, model_validator

from ..timeutil import isoformat_z

IncidentSeverity = Literal["low", "medium", "high", "critical"]
IncidentStatus = Literal["open", "investigating", "mitigated", "reported", "closed"]
ClockKind = Literal["none", "general", "death", "widespread"]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class IncidentCreateRequest(_Strict):
    title: str = Field(min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=10_000)
    severity: IncidentSeverity = "medium"
    reportable: bool = False
    clock_kind: ClockKind | None = None
    awareness_at: datetime | None = None
    project_id: uuid.UUID | None = None
    owner_id: uuid.UUID | None = None


class IncidentUpdateRequest(_Strict):
    title: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=10_000)
    severity: IncidentSeverity | None = None
    status: IncidentStatus | None = None
    reportable: bool | None = None
    clock_kind: ClockKind | None = None
    awareness_at: datetime | None = None
    owner_id: uuid.UUID | None = None

    @model_validator(mode="after")
    def _has_change(self) -> IncidentUpdateRequest:
        if not self.model_fields_set:
            raise ValueError("at least one field must be provided")
        return self


class IncidentCommentRequest(_Strict):
    body: str = Field(min_length=1, max_length=5000)


class IncidentLinkRequest(_Strict):
    decision_id: str = Field(min_length=1, max_length=128)


class _UtcTimestamps(BaseModel):
    """Serialize every timestamp as UTC with a ``Z`` suffix, in JSON mode only."""

    @field_serializer(
        "awareness_at",
        "deadline_at",
        "created_at",
        "updated_at",
        check_fields=False,
        when_used="json",
    )
    def _serialize_utc(self, value: datetime | None) -> str | None:
        return None if value is None else isoformat_z(value)


class IncidentEventView(_UtcTimestamps):
    id: uuid.UUID
    kind: str
    actor_type: str
    actor_id: str | None
    payload: dict[str, Any]
    ledger_event_id: str | None
    created_at: datetime


class IncidentLinkView(_UtcTimestamps):
    id: uuid.UUID
    decision_id: str
    created_by: uuid.UUID | None
    created_at: datetime


class IncidentView(_UtcTimestamps):
    id: uuid.UUID
    project_id: uuid.UUID | None
    title: str
    description: str | None
    severity: str
    status: str
    reportable: bool
    clock_kind: str
    awareness_at: datetime | None
    deadline_at: datetime | None
    owner_id: uuid.UUID | None
    created_by: uuid.UUID | None
    created_at: datetime
    updated_at: datetime
    events: list[IncidentEventView] = Field(default_factory=list)
    links: list[IncidentLinkView] = Field(default_factory=list)


class IncidentList(BaseModel):
    items: list[IncidentView]
    next_cursor: str | None = None
