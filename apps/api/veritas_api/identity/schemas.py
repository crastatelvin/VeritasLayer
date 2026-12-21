"""Request/response models for identity, authentication and API keys."""

from __future__ import annotations

import re
import uuid
from datetime import UTC, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from .tokens import API_KEY_SCOPES

_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


def _normalize_email(value: str) -> str:
    normalized = value.strip().lower()
    if len(normalized) > 254 or not _EMAIL_RE.match(normalized):
        raise ValueError("must be a valid email address")
    return normalized


class RegisterRequest(_Strict):
    email: str
    password: str = Field(min_length=12, max_length=256)
    name: str = Field(min_length=1, max_length=120)
    org_name: str = Field(min_length=1, max_length=120)

    @field_validator("email")
    @classmethod
    def _valid_email(cls, value: str) -> str:
        return _normalize_email(value)


class LoginRequest(_Strict):
    email: str
    password: str = Field(min_length=1, max_length=256)
    org_id: uuid.UUID | None = None

    @field_validator("email")
    @classmethod
    def _valid_email(cls, value: str) -> str:
        return _normalize_email(value)


class ApiKeyCreateRequest(_Strict):
    name: str = Field(min_length=1, max_length=120)
    scopes: list[str] = Field(default_factory=lambda: ["read"], min_length=1)
    project_id: uuid.UUID | None = None
    expires_at: datetime | None = None

    @field_validator("scopes")
    @classmethod
    def _valid_scopes(cls, value: list[str]) -> list[str]:
        unknown = sorted(set(value) - API_KEY_SCOPES)
        if unknown:
            raise ValueError(f"unknown scopes: {', '.join(unknown)}")
        return sorted(set(value))

    @field_validator("expires_at")
    @classmethod
    def _future_expiry(cls, value: datetime | None) -> datetime | None:
        if value is None:
            return None
        if value.tzinfo is None:
            raise ValueError("expires_at must include a timezone")
        if value <= datetime.now(UTC):
            raise ValueError("expires_at must be in the future")
        return value


class UserSummary(BaseModel):
    id: uuid.UUID
    email: str
    name: str


class OrgSummary(BaseModel):
    id: uuid.UUID
    name: str
    slug: str
    role: str | None = None


class AuthContext(BaseModel):
    auth: Literal["session", "api_key"]
    user: UserSummary | None
    org: OrgSummary
    scopes: list[str]
    session_expires_at: datetime | None = None


class ApiKeySummary(BaseModel):
    id: uuid.UUID
    name: str
    key_prefix: str
    scopes: list[str]
    project_id: uuid.UUID | None
    expires_at: datetime | None
    last_used_at: datetime | None
    revoked_at: datetime | None
    created_at: datetime


class ApiKeyCreated(ApiKeySummary):
    key: str
    key_last4: str


class ApiKeyList(BaseModel):
    items: list[ApiKeySummary]
    next_cursor: str | None = None
