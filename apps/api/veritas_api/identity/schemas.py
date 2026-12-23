"""Request/response models for identity, authentication and API keys."""

from __future__ import annotations

import re
import uuid
from datetime import UTC, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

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
    totp_code: str | None = Field(default=None, max_length=16)
    recovery_code: str | None = Field(default=None, max_length=64)

    @field_validator("email")
    @classmethod
    def _valid_email(cls, value: str) -> str:
        return _normalize_email(value)

    @model_validator(mode="after")
    def _one_mfa_code(self) -> LoginRequest:
        if self.totp_code is not None and self.recovery_code is not None:
            raise ValueError("provide either totp_code or recovery_code, not both")
        return self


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


class MfaEnrollResponse(BaseModel):
    secret: str
    otpauth_uri: str


class MfaVerifyRequest(_Strict):
    code: str = Field(min_length=6, max_length=16)


class MfaVerifyResponse(BaseModel):
    """Recovery codes are returned once at enrollment; only hashes are stored."""

    enabled: bool = True
    recovery_codes: list[str]


class MfaDisableRequest(_Strict):
    password: str = Field(min_length=1, max_length=256)
    code: str = Field(min_length=6, max_length=64)


class MfaRecoveryCodesRequest(_Strict):
    password: str = Field(min_length=1, max_length=256)
    code: str = Field(min_length=6, max_length=64)


class MfaRecoveryCodesResponse(BaseModel):
    recovery_codes: list[str]


class MfaPolicyRequest(_Strict):
    required_roles: list[str] = Field(default_factory=list, max_length=7)

    @field_validator("required_roles")
    @classmethod
    def _known_roles(cls, value: list[str]) -> list[str]:
        known = {
            "owner",
            "admin",
            "compliance_officer",
            "approver",
            "developer",
            "auditor",
            "viewer",
        }
        unknown = sorted(set(value) - known)
        if unknown:
            raise ValueError(f"unknown roles: {unknown}")
        return sorted(set(value))


class MfaPolicyResponse(BaseModel):
    required_roles: list[str]


class SessionSummary(BaseModel):
    id: uuid.UUID
    org_id: uuid.UUID
    ip: str | None
    user_agent: str | None
    created_at: datetime
    last_used_at: datetime
    expires_at: datetime
    current: bool


class SessionList(BaseModel):
    items: list[SessionSummary]


class RevokeAllSessionsRequest(_Strict):
    keep_current: bool = True
