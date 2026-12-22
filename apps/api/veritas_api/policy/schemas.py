"""Request/response models for the policy governance API."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .engine import EvaluationContext
from .spec import PolicyActionName

PolicyStatus = Literal["draft", "active", "retired"]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class PolicyCreateRequest(_Strict):
    """Create a policy with its first draft version from YAML or a JSON spec."""

    yaml: str | None = Field(default=None, max_length=128 * 1024)
    spec: dict[str, Any] | None = None
    project_id: uuid.UUID | None = None

    @model_validator(mode="after")
    def _one_source(self) -> PolicyCreateRequest:
        if (self.yaml is None) == (self.spec is None):
            raise ValueError("provide exactly one of 'yaml' or 'spec'")
        return self


class PolicyVersionRequest(_Strict):
    """Add a draft version from YAML, JSON, or a copy of an earlier version."""

    yaml: str | None = Field(default=None, max_length=128 * 1024)
    spec: dict[str, Any] | None = None
    copy_from_version: int | None = Field(default=None, ge=1)

    @model_validator(mode="after")
    def _one_source(self) -> PolicyVersionRequest:
        sources = sum(value is not None for value in (self.yaml, self.spec, self.copy_from_version))
        if sources != 1:
            raise ValueError("provide exactly one of 'yaml', 'spec' or 'copy_from_version'")
        return self


class PolicyUpdateRequest(_Strict):
    """Patch metadata and/or create a new draft version from a spec."""

    name: str | None = Field(default=None, min_length=1, max_length=200)
    project_id: uuid.UUID | None = None
    yaml: str | None = Field(default=None, max_length=128 * 1024)
    spec: dict[str, Any] | None = None

    @model_validator(mode="after")
    def _has_change(self) -> PolicyUpdateRequest:
        if not self.model_fields_set:
            raise ValueError("at least one field must be provided")
        if self.yaml is not None and self.spec is not None:
            raise ValueError("provide at most one of 'yaml' or 'spec'")
        return self


class PolicyActivateRequest(_Strict):
    version: int | None = Field(default=None, ge=1)


class PolicyRetireRequest(_Strict):
    version: int | None = Field(default=None, ge=1)


class PolicyRollbackRequest(_Strict):
    version: int = Field(ge=1)


class PolicyVersionSummary(BaseModel):
    id: uuid.UUID
    version: int
    status: PolicyStatus
    spec: dict[str, Any]
    compiled_ast: dict[str, Any]
    created_by: uuid.UUID | None
    created_at: datetime
    activated_by: uuid.UUID | None
    activated_at: datetime | None


class PolicyDetail(BaseModel):
    id: str
    name: str
    project_id: uuid.UUID | None
    current_version: int
    active_version: int | None
    created_by: uuid.UUID | None
    created_at: datetime
    versions: list[PolicyVersionSummary]


class PolicySummary(BaseModel):
    id: str
    name: str
    project_id: uuid.UUID | None
    current_version: int
    active_version: int | None
    created_by: uuid.UUID | None
    created_at: datetime


class PolicyList(BaseModel):
    items: list[PolicySummary]
    next_cursor: str | None = None


class EvaluateRequest(_Strict):
    """Hot-path evaluation input: the CEL context plus optional audit correlation."""

    context: EvaluationContext
    project_id: uuid.UUID | None = None
    decision_id: str | None = Field(default=None, min_length=1, max_length=128)


class PolicyOutcomeModel(BaseModel):
    policy_id: str
    version: int
    action: PolicyActionName
    reasons: list[str]
    matched: bool = False
    error: str | None = None


class EvaluateResponse(BaseModel):
    evaluation_id: str
    action: PolicyActionName
    results: list[PolicyOutcomeModel]
    audit_recorded: bool
    elapsed_ms: float
