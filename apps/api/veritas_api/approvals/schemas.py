"""Request/response models for the approval queue API."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

ApprovalStatus = Literal["pending", "approved", "denied", "expired", "cancelled"]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ApprovalCreateRequest(_Strict):
    """Manual/API approval request. Decision and project are optional."""

    decision_id: str | None = Field(default=None, min_length=1, max_length=128)
    project_id: uuid.UUID | None = None
    title: str = Field(min_length=1, max_length=200)
    summary: str | None = Field(default=None, max_length=2000)
    required_role: str = Field(min_length=2, max_length=64)
    required_approvals: int = Field(default=1, ge=1, le=10)
    escalation_role: str | None = Field(default=None, min_length=2, max_length=64)
    assignee_id: uuid.UUID | None = None
    require_separate_requester: bool = True
    sla_minutes: int = Field(default=60, ge=1, le=43_200)
    on_timeout: Literal["allow", "deny"] = "deny"


class ApprovalDecideRequest(_Strict):
    """One approver's vote; reasons are required and hashed into the attestation."""

    decision: Literal["approve", "deny"]
    reason: str = Field(min_length=10, max_length=2000)


class ApprovalCancelRequest(_Strict):
    reason: str = Field(min_length=10, max_length=2000)


class ApprovalActionView(BaseModel):
    id: uuid.UUID
    action: str
    actor_type: str
    actor_id: str | None
    reason: str | None
    attestation: str | None
    attestation_key_id: uuid.UUID | None
    created_at: datetime


class ApprovalView(BaseModel):
    id: uuid.UUID
    project_id: uuid.UUID
    decision_id: str | None
    policy_id: str | None
    policy_version_id: uuid.UUID | None
    evaluation_id: str | None
    title: str
    summary: str | None
    required_role: str
    escalation_role: str | None
    assignee_id: uuid.UUID | None
    requester_id: uuid.UUID | None
    require_separate_requester: bool
    status: ApprovalStatus
    on_timeout: Literal["allow", "deny"]
    required_approvals: int
    approval_count: int
    due_at: datetime
    escalation_at: datetime | None
    escalated_at: datetime | None
    decided_at: datetime | None
    decided_by: uuid.UUID | None
    created_at: datetime
    updated_at: datetime
    actions: list[ApprovalActionView] = Field(default_factory=list)


class ApprovalList(BaseModel):
    items: list[ApprovalView]
    next_cursor: str | None = None
