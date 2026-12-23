"""Request/response models for verifiable exports."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ExportCreateRequest(_Strict):
    kind: Literal["evidence_bundle", "proof_bundle", "audit_packet"] = "proof_bundle"
    project_id: uuid.UUID | None = None
    stream_ids: list[str] = Field(default_factory=list, max_length=100)
    decision_ids: list[str] = Field(default_factory=list, max_length=1000)
    from_time: datetime | None = None
    to_time: datetime | None = None
    include_payloads: Literal["none", "redacted"] = "none"

    @model_validator(mode="after")
    def _scope_required(self) -> ExportCreateRequest:
        if not (self.stream_ids or self.decision_ids or self.from_time or self.to_time):
            raise ValueError(
                "an export scope is required: stream_ids, decision_ids or a time range"
            )
        for value in (self.from_time, self.to_time):
            if value is not None and value.tzinfo is None:
                raise ValueError("timestamps must include a timezone")
        if self.from_time and self.to_time and self.from_time > self.to_time:
            raise ValueError("from_time must not be after to_time")
        self.stream_ids = sorted(set(self.stream_ids))
        self.decision_ids = sorted(set(self.decision_ids))
        return self


class ExportSummary(BaseModel):
    id: uuid.UUID
    kind: str
    status: str
    project_id: uuid.UUID | None
    params: dict[str, Any]
    manifest_hash: str | None
    error: str | None
    requested_by: uuid.UUID | None
    created_at: datetime
    completed_at: datetime | None
    expires_at: datetime | None


class ExportList(BaseModel):
    items: list[ExportSummary]
    next_cursor: str | None = None
