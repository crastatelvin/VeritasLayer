"""FastAPI dependencies: authentication, CSRF and API-key permissions."""

from __future__ import annotations

import secrets
import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from datetime import datetime
from typing import Annotated, Literal

from fastapi import Depends, Request

from ..db import DbConnection, pooled_connection, pooled_tenant, tenant_connection
from ..errors import Forbidden, RateLimited, Unauthenticated
from ..ratelimit import fixed_window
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
    api_key_created_by: uuid.UUID | None = None
    project_id: uuid.UUID | None = None
    mfa_required: bool = False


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
    """Resolve the session cookie or API key and enforce CSRF for cookie mutations.

    The result is cached on the request so the central permission dependency and
    per-route dependencies share one authentication lookup.
    """
    cached = getattr(request.state, "principal", None)
    if isinstance(cached, Principal):
        return cached
    settings: Settings = request.app.state.settings
    pool = request.app.state.db_pool
    bearer = _bearer_token(request)
    async with pooled_tenant(settings, pool) as conn:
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
                api_key_created_by=key_auth.created_by,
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
                mfa_required=session.mfa_required,
            )
        _check_csrf(request, principal, settings)
        allowed, retry_after = await fixed_window(
            conn,
            [f"org:{principal.org_id}"],
            settings.rate_limit_org_per_min,
            durable=False,
        )
        if not allowed:
            # Commit the counter before rejecting, or the rollback would undo it.
            await conn.commit()
            raise RateLimited("organization request rate limit exceeded", retry_after=retry_after)
    request.state.principal = principal
    return principal


PrincipalDep = Annotated[Principal, Depends(get_principal)]


def principal_creator_id(principal: Principal) -> uuid.UUID | None:
    """The human user accountable for this principal's actions.

    Session principals act as themselves; an API key acts on behalf of the user
    who created it (propagated through API-key-created keys) so the two-person
    policy rule applies consistently to session and key callers.
    """
    if principal.kind == "session":
        return principal.user_id
    return principal.api_key_created_by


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


async def require_webhook_manage(principal: PrincipalDep) -> Principal:
    """Webhook management: Owner/Admin sessions or an admin-scoped key."""
    if principal.kind == "session":
        if principal.role not in ("owner", "admin"):
            raise Forbidden("your role cannot manage webhooks")
    elif not has_scope(principal, "admin"):
        raise Forbidden("API key lacks the 'admin' scope")
    return principal


WebhookManageDep = Annotated[Principal, Depends(require_webhook_manage)]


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


async def require_policy_author(principal: PrincipalDep) -> Principal:
    """Author policies: Owner/Admin/Developer sessions or a write-scoped key."""
    if principal.kind == "session":
        if principal.role not in ("owner", "admin", "developer"):
            raise Forbidden("your role cannot author policies")
    elif not has_scope(principal, "write"):
        raise Forbidden("API key lacks the 'write' scope")
    return principal


PolicyAuthorDep = Annotated[Principal, Depends(require_policy_author)]


async def require_policy_activate(principal: PrincipalDep) -> Principal:
    """Activate/retire/roll back policies: Owner/Admin sessions or policy:activate keys."""
    if principal.kind == "session":
        if principal.role not in ("owner", "admin"):
            raise Forbidden("your role cannot activate policies")
    elif not has_scope(principal, "policy:activate"):
        raise Forbidden("API key lacks the 'policy:activate' scope")
    return principal


PolicyActivateDep = Annotated[Principal, Depends(require_policy_activate)]


async def require_approval_request(principal: PrincipalDep) -> Principal:
    """Request an approval: governance roles or a write-scoped API key."""
    if principal.kind == "session":
        if principal.role not in ("owner", "admin", "approver", "developer"):
            raise Forbidden("your role cannot request approvals")
    elif not has_scope(principal, "write"):
        raise Forbidden("API key lacks the 'write' scope")
    return principal


ApprovalRequestDep = Annotated[Principal, Depends(require_approval_request)]


async def require_incident_write(principal: PrincipalDep) -> Principal:
    """Manage incidents: Owner/Admin/Compliance Officer sessions or a write key."""
    if principal.kind == "session":
        if principal.role not in ("owner", "admin", "compliance_officer"):
            raise Forbidden("your role cannot manage incidents")
    elif not has_scope(principal, "write"):
        raise Forbidden("API key lacks the 'write' scope")
    return principal


IncidentWriteDep = Annotated[Principal, Depends(require_incident_write)]


async def require_compliance_attest(principal: PrincipalDep) -> Principal:
    """Attest compliance controls: Owner/Admin/Auditor signed-in users only."""
    if principal.kind != "session":
        raise Forbidden("compliance attestations require a signed-in user")
    if principal.role not in ("owner", "admin", "auditor"):
        raise Forbidden("your role cannot attest compliance controls")
    return principal


ComplianceAttestDep = Annotated[Principal, Depends(require_compliance_attest)]


async def require_human(principal: PrincipalDep) -> Principal:
    """Approval decisions are human acts: an API key can never decide."""
    if principal.kind != "session":
        raise Forbidden("approval decisions require a signed-in user")
    return principal


HumanDep = Annotated[Principal, Depends(require_human)]


async def require_lifecycle_write(principal: PrincipalDep) -> Principal:
    """Manage retention, legal holds and DSAR intake: governance roles or a write key."""
    if principal.kind == "session":
        if principal.role not in ("owner", "admin", "compliance_officer"):
            raise Forbidden("your role cannot manage data lifecycle records")
    elif not has_scope(principal, "write"):
        raise Forbidden("API key lacks the 'write' scope")
    return principal


LifecycleWriteDep = Annotated[Principal, Depends(require_lifecycle_write)]


async def require_lifecycle_admin(principal: PrincipalDep) -> Principal:
    """Release legal holds and approve/reject DSARs: Owner/Admin signed-in users only."""
    if principal.kind != "session":
        raise Forbidden("this data lifecycle action requires a signed-in user")
    if principal.role not in ("owner", "admin"):
        raise Forbidden("your role cannot perform this data lifecycle action")
    return principal


LifecycleAdminDep = Annotated[Principal, Depends(require_lifecycle_admin)]


async def require_dsar_execute(principal: PrincipalDep) -> Principal:
    """Execute a DSAR (including payload reveal): DPO/Admin/Owner or a payload:reveal key."""
    if principal.kind == "session":
        if principal.role not in ("owner", "admin", "compliance_officer"):
            raise Forbidden("your role cannot execute DSAR requests")
    elif not (has_scope(principal, "payload:reveal") and has_scope(principal, "write")):
        raise Forbidden("API key lacks the 'payload:reveal' and 'write' scopes")
    return principal


DsarExecuteDep = Annotated[Principal, Depends(require_dsar_execute)]


@dataclass(frozen=True)
class PolicyEvaluateAuth:
    """Authenticated API key plus the request-scoped tenant connection.

    The hot path reuses this single connection for authentication and the
    bounded ``policy.evaluated`` ledger write, keeping p99 latency well under
    the 50 ms target without opening two connections per evaluation.
    """

    principal: Principal
    conn: DbConnection


async def policy_evaluate_auth(request: Request) -> AsyncIterator[PolicyEvaluateAuth]:
    """Authenticate an ``policy:evaluate`` API key and yield its tenant connection.

    Only API keys with the ``policy:evaluate`` scope (or ``admin``) may call the
    hot path. The connection is committed after authentication so any
    ``last_used_at`` touch persists independently, then reused by the route for
    project validation and the bounded audit transaction.
    """
    settings: Settings = request.app.state.settings
    bearer = _bearer_token(request)
    if bearer is None:
        session_token = request.cookies.get(SESSION_COOKIE)
        if not session_token:
            raise Unauthenticated("authentication required")
        async with tenant_connection(settings) as conn:
            session = await resolve_session(conn, settings, session_token)
        if session is None:
            raise Unauthenticated("invalid or expired session")
        raise Forbidden("policy evaluation requires an API key")

    async with pooled_connection(request.app.state.db_pool, settings) as conn:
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
            api_key_created_by=key_auth.created_by,
            project_id=key_auth.project_id,
        )
        await conn.commit()
        if not has_scope(principal, "policy:evaluate"):
            raise Forbidden("API key lacks the 'policy:evaluate' scope")
        yield PolicyEvaluateAuth(principal=principal, conn=conn)


PolicyEvaluateContextDep = Annotated[PolicyEvaluateAuth, Depends(policy_evaluate_auth)]
