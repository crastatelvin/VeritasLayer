"""FastAPI dependencies: authentication, CSRF and API-key permissions."""

from __future__ import annotations

import secrets
import uuid
from dataclasses import dataclass, field
from datetime import datetime
from typing import Annotated, Literal

from fastapi import Depends, Request

from ..db import tenant_connection
from ..errors import Forbidden, Unauthenticated
from ..settings import Settings
from .service import resolve_api_key, resolve_session
from .tokens import CSRF_COOKIE, SESSION_COOKIE, sha256_hex

_SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})


@dataclass(frozen=True)
class Principal:
    """The authenticated caller of one request."""

    kind: Literal["session", "api_key"]
    org_id: uuid.UUID
    org_name: str
    org_slug: str
    user_id: uuid.UUID | None = None
    email: str | None = None
    name: str | None = None
    role: str | None = None
    scopes: frozenset[str] = field(default_factory=frozenset)
    session_id: uuid.UUID | None = None
    csrf_hash: str | None = None
    session_expires_at: datetime | None = None
    api_key_id: uuid.UUID | None = None
    project_id: uuid.UUID | None = None


def _bearer_token(request: Request) -> str | None:
    authorization = request.headers.get("Authorization")
    if not authorization:
        return None
    scheme, _, token = authorization.partition(" ")
    if scheme.lower() != "bearer" or not token:
        raise Unauthenticated("invalid Authorization header")
    return token


def _check_csrf(request: Request, principal: Principal, settings: Settings) -> None:
    if principal.kind != "session" or request.method in _SAFE_METHODS:
        return
    header = request.headers.get("X-VL-CSRF")
    cookie = request.cookies.get(CSRF_COOKIE)
    if not header or not cookie or not secrets.compare_digest(header, cookie):
        raise Forbidden("missing or mismatched CSRF token")
    if principal.csrf_hash is None or not secrets.compare_digest(
        sha256_hex(header), principal.csrf_hash
    ):
        raise Forbidden("CSRF token does not match the session")
    origin = request.headers.get("Origin")
    if origin is not None and origin.rstrip("/") not in settings.cors_origin_list:
        raise Forbidden("origin not allowed")


async def get_principal(request: Request) -> Principal:
    """Resolve the session cookie or API key and enforce CSRF for cookie mutations."""
    settings: Settings = request.app.state.settings
    bearer = _bearer_token(request)
    async with tenant_connection(settings) as conn:
        if bearer is not None:
            key_auth = await resolve_api_key(conn, settings, bearer)
            if key_auth is None:
                raise Unauthenticated("invalid or expired API key")
            principal = Principal(
                kind="api_key",
                org_id=key_auth.org_id,
                org_name=key_auth.org_name,
                org_slug=key_auth.org_slug,
                scopes=key_auth.scopes,
                api_key_id=key_auth.key_id,
                project_id=key_auth.project_id,
            )
        else:
            token = request.cookies.get(SESSION_COOKIE)
            if not token:
                raise Unauthenticated("authentication required")
            session = await resolve_session(conn, settings, token)
            if session is None:
                raise Unauthenticated("invalid or expired session")
            principal = Principal(
                kind="session",
                org_id=session.org_id,
                org_name=session.org_name,
                org_slug=session.org_slug,
                user_id=session.user_id,
                email=session.email,
                name=session.name,
                role=session.role,
                session_id=session.session_id,
                csrf_hash=session.csrf_hash,
                session_expires_at=session.expires_at,
            )
    _check_csrf(request, principal, settings)
    return principal


PrincipalDep = Annotated[Principal, Depends(get_principal)]


def has_scope(principal: Principal, scope: str) -> bool:
    """``admin`` implies every scope; otherwise the scope must be granted explicitly."""
    return "admin" in principal.scopes or scope in principal.scopes


def _require_key_read(principal: Principal) -> None:
    if principal.kind == "session":
        if principal.role not in ("owner", "admin"):
            raise Forbidden("your role cannot manage API keys")
        return
    if not has_scope(principal, "read"):
        raise Forbidden("API key lacks the 'read' scope")


def _require_key_manage(principal: Principal) -> None:
    if principal.kind == "session":
        if principal.role not in ("owner", "admin"):
            raise Forbidden("your role cannot manage API keys")
        return
    if not has_scope(principal, "admin"):
        raise Forbidden("API key lacks the 'admin' scope")


async def require_api_key_read(principal: PrincipalDep) -> Principal:
    _require_key_read(principal)
    return principal


def scoped_project_id(principal: Principal, requested: uuid.UUID | None) -> uuid.UUID | None:
    """Force a project-bound API key's project; reject conflicting requests."""
    if principal.project_id is None:
        return requested
    if requested is not None and requested != principal.project_id:
        from ..errors import ValidationFailed

        raise ValidationFailed("this API key is bound to a different project")
    return principal.project_id


async def require_read(principal: PrincipalDep) -> Principal:
    """Any authenticated console member, or an API key with the ``read`` scope.

    The full role matrix lands in M4.1; until then all org roles can read and
    API keys are limited by their scopes.
    """
    if principal.kind == "api_key" and not has_scope(principal, "read"):
        raise Forbidden("API key lacks the 'read' scope")
    return principal


async def require_api_key_manage(principal: PrincipalDep) -> Principal:
    _require_key_manage(principal)
    return principal


ApiKeyReadDep = Annotated[Principal, Depends(require_api_key_read)]
ApiKeyManageDep = Annotated[Principal, Depends(require_api_key_manage)]
ReadDep = Annotated[Principal, Depends(require_read)]


async def require_export(principal: PrincipalDep) -> Principal:
    """Export bundles: Owner/Admin/Auditor/Developer sessions or a read-scoped key."""
    if principal.kind == "session":
        if principal.role not in ("owner", "admin", "auditor", "developer"):
            raise Forbidden("your role cannot export evidence")
    elif not has_scope(principal, "read"):
        raise Forbidden("API key lacks the 'read' scope")
    return principal


ExportDep = Annotated[Principal, Depends(require_export)]


async def require_audit_log(principal: PrincipalDep) -> Principal:
    """Audit log: Owner/Admin/Auditor sessions or an admin-scoped key."""
    if principal.kind == "session":
        if principal.role not in ("owner", "admin", "auditor"):
            raise Forbidden("your role cannot view the audit log")
    elif not has_scope(principal, "admin"):
        raise Forbidden("API key lacks the 'admin' scope")
    return principal


AuditLogDep = Annotated[Principal, Depends(require_audit_log)]


async def require_explain(principal: PrincipalDep) -> Principal:
    """Request an explanation: Owner/Admin/Auditor/Approver/Developer or a write key."""
    if principal.kind == "session":
        if principal.role not in ("owner", "admin", "auditor", "approver", "developer"):
            raise Forbidden("your role cannot request explanations")
    elif not has_scope(principal, "write"):
        raise Forbidden("API key lacks the 'write' scope")
    return principal


ExplainDep = Annotated[Principal, Depends(require_explain)]
