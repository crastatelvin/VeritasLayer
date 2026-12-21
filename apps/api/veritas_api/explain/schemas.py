"""Request/response models for explanation endpoints."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict


class ExplainRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    force: bool = False


class ExplanationSummary(BaseModel):
    id: uuid.UUID
    decision_id: str
    generation_mode: str
    provider: str
    model: str
    prompt_version: str
    schema_version: str
    evidence_pack_hash: str
    artifact_hash: str
    status: str
    created_at: datetime


class ExplanationDetail(ExplanationSummary):
    output: dict[str, Any]
    verification: dict[str, Any]


class ExplanationList(BaseModel):
    items: list[ExplanationSummary]
