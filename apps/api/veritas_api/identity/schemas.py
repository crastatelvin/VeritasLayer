"""Request/response models for identity, authentication and API keys."""

from __future__ import annotations

import re
import uuid
from datetime import UTC, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from .tokens import API_KEY_SCOPES

JIT_ROLES = (
    "admin",
    "compliance_officer",
    "approver",
    "developer",
    "auditor",
    "viewer",
)
_DOMAIN_RE = re.compile(r"^[a-z0-9]([a-z0-9-]*[a-z0-9])?(?:\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)+$")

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


def _normalise_domains(domains: list[str]) -> list[str]:
    cleaned = sorted({item.strip().lower().lstrip("@") for item in domains if item.strip()})
    for domain in cleaned:
        if not _DOMAIN_RE.match(domain):
            raise ValueError(f"invalid email domain: {domain!r}")
    return cleaned


def _normalise_group_map(mapping: dict[str, str]) -> dict[str, str]:
    for group, role in mapping.items():
        if role not in JIT_ROLES:
            raise ValueError(f"group {group!r} maps to an invalid role: {role!r}")
    return dict(mapping)


class SsoProviderCreateRequest(_Strict):
    issuer: str = Field(min_length=8, max_length=2048)
    client_id: str = Field(min_length=1, max_length=255)
    client_secret: str = Field(min_length=1, max_length=1024)
    scopes: str = Field(default="openid email profile", max_length=255)
    allowed_domains: list[str] = Field(min_length=1, max_length=20)
    default_role: Literal[
        "admin", "compliance_officer", "approver", "developer", "auditor", "viewer"
    ] = "viewer"
    group_role_map: dict[str, str] = Field(default_factory=dict, max_length=100)
    enabled: bool = True

    @field_validator("issuer", "client_id", "client_secret", "scopes")
    @classmethod
    def _strip(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("must not be blank")
        return stripped

    @field_validator("allowed_domains")
    @classmethod
    def _domains(cls, value: list[str]) -> list[str]:
        return _normalise_domains(value)

    @field_validator("group_role_map")
    @classmethod
    def _groups(cls, value: dict[str, str]) -> dict[str, str]:
        return _normalise_group_map(value)


class SsoProviderUpdateRequest(_Strict):
    issuer: str | None = Field(default=None, min_length=8, max_length=2048)
    client_id: str | None = Field(default=None, min_length=1, max_length=255)
    client_secret: str | None = Field(default=None, min_length=1, max_length=1024)
    scopes: str | None = Field(default=None, max_length=255)
    allowed_domains: list[str] | None = Field(default=None, max_length=20)
    default_role: (
        Literal["admin", "compliance_officer", "approver", "developer", "auditor", "viewer"] | None
    ) = None
    group_role_map: dict[str, str] | None = Field(default=None, max_length=100)
    enabled: bool | None = None

    @field_validator("allowed_domains")
    @classmethod
    def _domains(cls, value: list[str] | None) -> list[str] | None:
        return None if value is None else _normalise_domains(value)

    @field_validator("group_role_map")
    @classmethod
    def _groups(cls, value: dict[str, str] | None) -> dict[str, str] | None:
        return None if value is None else _normalise_group_map(value)

    @field_validator("issuer", "client_id", "client_secret", "scopes")
    @classmethod
    def _strip(cls, value: str | None) -> str | None:
        if value is None:
            return None
        stripped = value.strip()
        if not stripped:
            raise ValueError("must not be blank")
        return stripped

    @model_validator(mode="after")
    def _something(self) -> SsoProviderUpdateRequest:
        if not self.model_fields_set:
            raise ValueError("nothing to update")
        return self


class SsoProviderView(BaseModel):
    id: uuid.UUID
    issuer: str
    client_id: str
    scopes: str
    allowed_domains: list[str]
    default_role: str
    group_role_map: dict[str, str]
    enabled: bool
    created_at: datetime
    updated_at: datetime


class SsoProviderList(BaseModel):
    items: list[SsoProviderView]


class SsoStartResponse(BaseModel):
    authorization_url: str
    issuer: str


class InvitationCreateRequest(_Strict):
    email: str
    role: Literal["admin", "compliance_officer", "approver", "developer", "auditor", "viewer"] = (
        "viewer"
    )

    @field_validator("email")
    @classmethod
    def _valid_email(cls, value: str) -> str:
        return _normalize_email(value)


class InvitationView(BaseModel):
    id: uuid.UUID
    email: str
    role: str
    invited_by: uuid.UUID | None
    expires_at: datetime
    accepted_at: datetime | None
    revoked_at: datetime | None
    created_at: datetime


class InvitationList(BaseModel):
    items: list[InvitationView]


class AcceptInvitationRequest(_Strict):
    token: str = Field(min_length=8, max_length=512)
    password: str = Field(min_length=12, max_length=256)
    name: str = Field(min_length=1, max_length=120)


class ForgotPasswordRequest(_Strict):
    email: str

    @field_validator("email")
    @classmethod
    def _valid_email(cls, value: str) -> str:
        return _normalize_email(value)


class ResetPasswordRequest(_Strict):
    token: str = Field(min_length=8, max_length=512)
    password: str = Field(min_length=12, max_length=256)


class EmailAcceptedResponse(BaseModel):
    status: Literal["accepted"] = "accepted"
