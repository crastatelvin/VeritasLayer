"""Response models for the onboarding wizard."""

from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel


class OnboardingEvent(BaseModel):
    event_id: str
    event_type: str
    stream_id: str
    seq: int
    event_hash: str
    prev_hash: str
    occurred_at: datetime
    decision_id: str | None = None
    decision_type: str | None = None
    outcome: str | None = None
    risk: str | None = None
    summary: str | None = None
    agent_name: str | None = None


class OnboardingCheckpoint(BaseModel):
    stream_id: str
    from_seq: int
    to_seq: int
    event_count: int
    merkle_root: str
    checkpoint_hash: str
    algorithm: str
    signing_key_id: uuid.UUID
    created_at: datetime


class OnboardingState(BaseModel):
    completed: bool
    completed_at: datetime | None = None
    org_name: str
    org_slug: str
    project_id: uuid.UUID | None = None
    project_name: str | None = None
    project_slug: str | None = None
    first_event: OnboardingEvent | None = None
    checkpoint: OnboardingCheckpoint | None = None
