"""Central RBAC registry and FastAPI enforcement (DESIGN §7).

One source of truth for permissions:

- :class:`Permission` enumerates every capability the API exposes.
- :data:`ORG_ROLE_PERMISSIONS` maps organization roles to permissions
  (the DESIGN §7 capability matrix).
- :data:`PROJECT_ROLE_PERMISSIONS` maps project grants; effective permissions are
  the union of the org role and any project role (DESIGN §7).
- :data:`API_KEY_SCOPES` states which API-key scopes a permission requires
  (``admin`` implies every scope; an empty set means a human session is required).
- :data:`ROUTE_PERMISSIONS` declares the permission of every non-public route.
  :func:`enforce_route_permission` runs as an application dependency and denies
  any route that is neither public nor declared, so an undeclared route fails
  closed (and the RBAC matrix test fails in CI).
"""

from __future__ import annotations

from enum import StrEnum
from typing import Annotated

from fastapi import Depends, Request

from ..errors import Forbidden


class Permission(StrEnum):
    SELF_READ = "self:read"
    ORG_READ = "org:read"
    LEDGER_READ = "ledger:read"
    DECISION_READ = "decision:read"
    SEARCH = "search:read"
    STREAM = "stream:read"
    EXPLAIN_READ = "explain:read"
    EXPLAIN_WRITE = "explain:write"
    INGEST = "ingest:write"
    EXPORT = "export:read"
    AUDIT_LOG_READ = "audit_log:read"
    POLICY_READ = "policy:read"
    POLICY_WRITE = "policy:write"
    POLICY_ACTIVATE = "policy:activate"
    POLICY_EVALUATE = "policy:evaluate"
    APPROVAL_READ = "approval:read"
    APPROVAL_REQUEST = "approval:request"
    APPROVAL_DECIDE = "approval:decide"
    INCIDENT_READ = "incident:read"
    INCIDENT_WRITE = "incident:write"
    COMPLIANCE_READ = "compliance:read"
    COMPLIANCE_ATTEST = "compliance:attest"
    COMPLIANCE_REPORT = "compliance:report"
    LIFECYCLE_READ = "lifecycle:read"
    LIFECYCLE_WRITE = "lifecycle:write"
    LIFECYCLE_ADMIN = "lifecycle:admin"
    DSAR_EXECUTE = "dsar:execute"
    WEBHOOK_READ = "webhook:read"
    WEBHOOK_MANAGE = "webhook:manage"
    API_KEY_READ = "api_key:read"
    API_KEY_MANAGE = "api_key:manage"
    ORG_MANAGE = "org:manage"


_ALL = frozenset(Permission)
# The policy hot path is API-key only (never a cookie session).
_ALL_SESSION = _ALL - {Permission.POLICY_EVALUATE}

_READ_ONLY = frozenset(
    {
        Permission.SELF_READ,
        Permission.ORG_READ,
        Permission.LEDGER_READ,
        Permission.DECISION_READ,
        Permission.SEARCH,
        Permission.STREAM,
        Permission.EXPLAIN_READ,
        Permission.POLICY_READ,
        Permission.APPROVAL_READ,
        Permission.INCIDENT_READ,
        Permission.COMPLIANCE_READ,
        Permission.LIFECYCLE_READ,
        Permission.WEBHOOK_READ,
    }
)

ORG_ROLE_PERMISSIONS: dict[str, frozenset[Permission]] = {
    "owner": _ALL_SESSION,
    "admin": _ALL_SESSION,
    "compliance_officer": _READ_ONLY
    | {
        Permission.INCIDENT_WRITE,
        Permission.LIFECYCLE_WRITE,
        Permission.DSAR_EXECUTE,
    },
    "approver": _READ_ONLY
    | {
        Permission.EXPLAIN_WRITE,
        Permission.APPROVAL_REQUEST,
        Permission.APPROVAL_DECIDE,
    },
    "developer": _READ_ONLY
    | {
        Permission.EXPLAIN_WRITE,
        Permission.INGEST,
        Permission.EXPORT,
        Permission.POLICY_WRITE,
        Permission.APPROVAL_REQUEST,
    },
    "auditor": _READ_ONLY
    | {
        Permission.EXPLAIN_WRITE,
        Permission.EXPORT,
        Permission.AUDIT_LOG_READ,
        Permission.COMPLIANCE_ATTEST,
        Permission.COMPLIANCE_REPORT,
    },
    "viewer": _READ_ONLY,
}

PROJECT_ROLE_PERMISSIONS: dict[str, frozenset[Permission]] = {
    "project_admin": _READ_ONLY
    | {
        Permission.EXPLAIN_WRITE,
        Permission.INGEST,
        Permission.POLICY_WRITE,
        Permission.APPROVAL_REQUEST,
        Permission.INCIDENT_WRITE,
    },
    "editor": _READ_ONLY
    | {
        Permission.EXPLAIN_WRITE,
        Permission.INGEST,
        Permission.APPROVAL_REQUEST,
    },
    "viewer": _READ_ONLY,
}

# API-key scopes required for a permission. ``None`` = any authenticated key,
# empty = a human session is required.
API_KEY_SCOPES: dict[Permission, frozenset[str] | None] = {
    Permission.SELF_READ: None,
    Permission.ORG_READ: frozenset({"read"}),
    Permission.LEDGER_READ: frozenset({"read"}),
    Permission.DECISION_READ: frozenset({"read"}),
    Permission.SEARCH: frozenset({"read"}),
    Permission.STREAM: frozenset({"read"}),
    Permission.EXPLAIN_READ: frozenset({"read"}),
    Permission.EXPLAIN_WRITE: frozenset({"write"}),
    Permission.INGEST: frozenset({"ingest"}),
    Permission.EXPORT: frozenset({"read"}),
    Permission.AUDIT_LOG_READ: frozenset({"admin"}),
    Permission.POLICY_READ: frozenset({"read"}),
    Permission.POLICY_WRITE: frozenset({"write"}),
    Permission.POLICY_ACTIVATE: frozenset({"policy:activate"}),
    Permission.POLICY_EVALUATE: frozenset({"policy:evaluate"}),
    Permission.APPROVAL_READ: frozenset({"read"}),
    Permission.APPROVAL_REQUEST: frozenset({"write"}),
    Permission.APPROVAL_DECIDE: frozenset(),
    Permission.INCIDENT_READ: frozenset({"read"}),
    Permission.INCIDENT_WRITE: frozenset({"write"}),
    Permission.COMPLIANCE_READ: frozenset({"read"}),
    Permission.COMPLIANCE_ATTEST: frozenset(),
    Permission.COMPLIANCE_REPORT: frozenset({"read"}),
    Permission.LIFECYCLE_READ: frozenset({"read"}),
    Permission.LIFECYCLE_WRITE: frozenset({"write"}),
    Permission.LIFECYCLE_ADMIN: frozenset(),
    Permission.DSAR_EXECUTE: frozenset({"payload:reveal", "write"}),
    Permission.WEBHOOK_READ: frozenset({"read"}),
    Permission.WEBHOOK_MANAGE: frozenset({"admin"}),
    Permission.API_KEY_READ: frozenset({"read"}),
    Permission.API_KEY_MANAGE: frozenset({"admin"}),
    Permission.ORG_MANAGE: frozenset({"admin"}),
}

# Routes reachable without authentication. Everything else must be declared.
PUBLIC_ROUTES: frozenset[tuple[str, str]] = frozenset(
    {
        ("GET", "/healthz"),
        ("GET", "/readyz"),
        ("GET", "/metrics"),
        ("GET", "/v1/version"),
        ("POST", "/v1/auth/register"),
        ("POST", "/v1/auth/login"),
        ("POST", "/v1/auth/invitations/accept"),
        ("POST", "/v1/auth/password/forgot"),
        ("POST", "/v1/auth/password/reset"),
        ("GET", "/v1/auth/sso/start"),
        ("GET", "/v1/auth/sso/callback"),
        ("GET", "/docs"),
        ("GET", "/docs/oauth2-redirect"),
        ("GET", "/redoc"),
        ("GET", "/openapi.json"),
    }
)

# Routes with a dedicated, stricter auth dependency that already enforces their
# declared permission (the policy hot path is API-key only and measured at p99).
CENTRAL_EXEMPT_ROUTES: frozenset[tuple[str, str]] = frozenset({("POST", "/v1/policies/evaluate")})

ROUTE_PERMISSIONS: dict[tuple[str, str], Permission] = {
    # Identity and keys
    ("POST", "/v1/auth/logout"): Permission.SELF_READ,
    ("GET", "/v1/auth/me"): Permission.SELF_READ,
    ("GET", "/v1/onboarding"): Permission.ORG_READ,
    ("POST", "/v1/onboarding/complete"): Permission.ORG_MANAGE,
    ("POST", "/v1/auth/mfa/enroll"): Permission.SELF_READ,
    ("POST", "/v1/auth/mfa/verify"): Permission.SELF_READ,
    ("POST", "/v1/auth/mfa/disable"): Permission.SELF_READ,
    ("POST", "/v1/auth/mfa/recovery-codes"): Permission.SELF_READ,
    ("PUT", "/v1/auth/mfa-policy"): Permission.ORG_MANAGE,
    ("GET", "/v1/auth/sessions"): Permission.SELF_READ,
    ("POST", "/v1/auth/sessions/revoke-all"): Permission.SELF_READ,
    ("POST", "/v1/auth/sessions/rotate"): Permission.SELF_READ,
    ("GET", "/v1/auth/sso/providers"): Permission.ORG_MANAGE,
    ("POST", "/v1/auth/sso/providers"): Permission.ORG_MANAGE,
    ("PATCH", "/v1/auth/sso/providers/{provider_id}"): Permission.ORG_MANAGE,
    ("DELETE", "/v1/auth/sso/providers/{provider_id}"): Permission.ORG_MANAGE,
    ("GET", "/v1/members/invitations"): Permission.ORG_MANAGE,
    ("POST", "/v1/members/invitations"): Permission.ORG_MANAGE,
    ("DELETE", "/v1/members/invitations/{invitation_id}"): Permission.ORG_MANAGE,
    ("GET", "/v1/api-keys"): Permission.API_KEY_READ,
    ("POST", "/v1/api-keys"): Permission.API_KEY_MANAGE,
    ("DELETE", "/v1/api-keys/{key_id}"): Permission.API_KEY_MANAGE,
    # Ingest and ledger reads
    ("POST", "/v1/ingest"): Permission.INGEST,
    ("POST", "/v1/otlp/v1/traces"): Permission.INGEST,
    ("GET", "/v1/ledger/events"): Permission.LEDGER_READ,
    ("GET", "/v1/ledger/events/{event_id}"): Permission.LEDGER_READ,
    ("GET", "/v1/ledger/streams"): Permission.LEDGER_READ,
    ("GET", "/v1/ledger/checkpoints"): Permission.LEDGER_READ,
    ("GET", "/v1/ledger/keys"): Permission.LEDGER_READ,
    ("GET", "/v1/ledger/proof"): Permission.LEDGER_READ,
    # Decisions and explanations
    ("GET", "/v1/decisions"): Permission.DECISION_READ,
    ("GET", "/v1/decisions/{decision_id}"): Permission.DECISION_READ,
    ("GET", "/v1/decisions/{decision_id}/trace"): Permission.DECISION_READ,
    ("POST", "/v1/decisions/{decision_id}/explain"): Permission.EXPLAIN_WRITE,
    ("GET", "/v1/decisions/{decision_id}/explanations"): Permission.EXPLAIN_READ,
    ("GET", "/v1/explanations/{explanation_id}"): Permission.EXPLAIN_READ,
    # Exports and audit
    ("GET", "/v1/exports"): Permission.EXPORT,
    ("POST", "/v1/exports"): Permission.EXPORT,
    ("GET", "/v1/exports/{export_id}"): Permission.EXPORT,
    ("GET", "/v1/exports/{export_id}/download"): Permission.EXPORT,
    ("GET", "/v1/audit-log"): Permission.AUDIT_LOG_READ,
    ("GET", "/v1/audit-log/{event_id}"): Permission.AUDIT_LOG_READ,
    # Policies
    ("GET", "/v1/policies"): Permission.POLICY_READ,
    ("POST", "/v1/policies"): Permission.POLICY_WRITE,
    ("POST", "/v1/policies/evaluate"): Permission.POLICY_EVALUATE,
    ("GET", "/v1/policies/{policy_id}"): Permission.POLICY_READ,
    ("PATCH", "/v1/policies/{policy_id}"): Permission.POLICY_WRITE,
    ("POST", "/v1/policies/{policy_id}/versions"): Permission.POLICY_WRITE,
    ("POST", "/v1/policies/{policy_id}/simulate"): Permission.POLICY_WRITE,
    ("GET", "/v1/policies/{policy_id}/simulations/{simulation_id}"): Permission.POLICY_READ,
    ("POST", "/v1/policies/{policy_id}/activate"): Permission.POLICY_ACTIVATE,
    ("POST", "/v1/policies/{policy_id}/retire"): Permission.POLICY_ACTIVATE,
    ("POST", "/v1/policies/{policy_id}/rollback"): Permission.POLICY_ACTIVATE,
    # Approvals
    ("GET", "/v1/approvals"): Permission.APPROVAL_READ,
    ("POST", "/v1/approvals"): Permission.APPROVAL_REQUEST,
    ("GET", "/v1/approvals/{approval_id}"): Permission.APPROVAL_READ,
    ("POST", "/v1/approvals/{approval_id}/decide"): Permission.APPROVAL_DECIDE,
    ("POST", "/v1/approvals/{approval_id}/cancel"): Permission.APPROVAL_REQUEST,
    # Incidents
    ("GET", "/v1/incidents"): Permission.INCIDENT_READ,
    ("POST", "/v1/incidents"): Permission.INCIDENT_WRITE,
    ("GET", "/v1/incidents/{incident_id}"): Permission.INCIDENT_READ,
    ("PATCH", "/v1/incidents/{incident_id}"): Permission.INCIDENT_WRITE,
    ("POST", "/v1/incidents/{incident_id}/comments"): Permission.INCIDENT_WRITE,
    ("POST", "/v1/incidents/{incident_id}/export"): Permission.INCIDENT_WRITE,
    ("POST", "/v1/incidents/{incident_id}/links"): Permission.INCIDENT_WRITE,
    ("DELETE", "/v1/incidents/{incident_id}/links/{decision_id}"): Permission.INCIDENT_WRITE,
    # Compliance
    ("GET", "/v1/frameworks"): Permission.COMPLIANCE_READ,
    ("GET", "/v1/compliance/controls"): Permission.COMPLIANCE_READ,
    ("POST", "/v1/compliance/controls/{control_id}/attest"): Permission.COMPLIANCE_ATTEST,
    ("POST", "/v1/compliance/reports"): Permission.COMPLIANCE_REPORT,
    # Data lifecycle
    ("GET", "/v1/retention-policies"): Permission.LIFECYCLE_READ,
    ("POST", "/v1/retention-policies"): Permission.LIFECYCLE_WRITE,
    ("POST", "/v1/retention-policies/preview"): Permission.LIFECYCLE_READ,
    ("GET", "/v1/legal-holds"): Permission.LIFECYCLE_READ,
    ("POST", "/v1/legal-holds"): Permission.LIFECYCLE_WRITE,
    ("POST", "/v1/legal-holds/{hold_id}/release"): Permission.LIFECYCLE_ADMIN,
    ("GET", "/v1/dsar"): Permission.LIFECYCLE_READ,
    ("POST", "/v1/dsar"): Permission.LIFECYCLE_WRITE,
    ("GET", "/v1/dsar/{dsar_id}"): Permission.LIFECYCLE_READ,
    ("POST", "/v1/dsar/{dsar_id}/approve"): Permission.LIFECYCLE_ADMIN,
    ("POST", "/v1/dsar/{dsar_id}/reject"): Permission.LIFECYCLE_ADMIN,
    ("POST", "/v1/dsar/{dsar_id}/execute"): Permission.DSAR_EXECUTE,
    ("GET", "/v1/dsar/{dsar_id}/bundle"): Permission.DSAR_EXECUTE,
    # Search, streaming, webhooks, usage
    ("GET", "/v1/search"): Permission.SEARCH,
    ("GET", "/v1/stream"): Permission.STREAM,
    ("GET", "/v1/webhooks"): Permission.WEBHOOK_READ,
    ("POST", "/v1/webhooks"): Permission.WEBHOOK_MANAGE,
    ("PATCH", "/v1/webhooks/{webhook_id}"): Permission.WEBHOOK_MANAGE,
    ("DELETE", "/v1/webhooks/{webhook_id}"): Permission.WEBHOOK_MANAGE,
    ("POST", "/v1/webhooks/{webhook_id}/test"): Permission.WEBHOOK_MANAGE,
    ("GET", "/v1/webhooks/{webhook_id}/deliveries"): Permission.WEBHOOK_READ,
    ("GET", "/v1/usage"): Permission.ORG_READ,
    ("GET", "/v1/plan"): Permission.ORG_READ,
}


def effective_permissions(
    org_role: str | None, project_role: str | None = None
) -> frozenset[Permission]:
    """DESIGN §7: effective permission = org role permissions ∪ project role permissions."""
    granted = set(ORG_ROLE_PERMISSIONS.get(org_role or "", frozenset()))
    if project_role is not None:
        granted |= PROJECT_ROLE_PERMISSIONS.get(project_role, frozenset())
    return frozenset(granted)


def has_permission(principal: object, permission: Permission) -> bool:
    """Check a principal (``session`` or ``api_key``) against the registry."""
    kind = getattr(principal, "kind", None)
    if kind == "session":
        role = getattr(principal, "role", None)
        return permission in ORG_ROLE_PERMISSIONS.get(role or "", frozenset())
    scopes: frozenset[str] = getattr(principal, "scopes", frozenset())
    required = API_KEY_SCOPES[permission]
    if required is None:
        return True  # any authenticated key
    if not required:
        return False  # human-only permission
    if "admin" in scopes:
        return True
    return required <= set(scopes)


async def _principal(request: Request) -> object:
    # Imported lazily to avoid a cycle at module import time.
    from .dependencies import get_principal

    return await get_principal(request)


def require_permission(permission: Permission) -> object:
    """Build a dependency that enforces one declared permission."""

    async def dependency(request: Request) -> object:
        principal = await _principal(request)
        if not has_permission(principal, permission):
            raise Forbidden(f"missing permission: {permission}")
        return principal

    return dependency


PermissionDep = Annotated[object, Depends(_principal)]


def _route_key(request: Request) -> tuple[str, str] | None:
    route = request.scope.get("route")
    path = getattr(route, "path", None)
    if not isinstance(path, str):
        return None
    method = request.method.upper()
    if method == "HEAD":
        method = "GET"
    return method, path


async def enforce_route_permission(request: Request) -> None:
    """Application dependency: fail closed on undeclared routes, else check the matrix."""
    key = _route_key(request)
    if key is None or key in PUBLIC_ROUTES:
        return
    permission = ROUTE_PERMISSIONS.get(key)
    if permission is None:
        raise Forbidden("this route has no declared permission")
    if key in CENTRAL_EXEMPT_ROUTES:
        return
    principal = await _principal(request)
    if not has_permission(principal, permission):
        raise Forbidden(f"missing permission: {permission}")
    if getattr(principal, "mfa_required", False) and permission is not Permission.SELF_READ:
        raise Forbidden(
            "MFA is required for your role in this organization; enroll at /security first"
        )


__all__ = [
    "API_KEY_SCOPES",
    "CENTRAL_EXEMPT_ROUTES",
    "ORG_ROLE_PERMISSIONS",
    "PROJECT_ROLE_PERMISSIONS",
    "PUBLIC_ROUTES",
    "ROUTE_PERMISSIONS",
    "Permission",
    "PermissionDep",
    "effective_permissions",
    "enforce_route_permission",
    "has_permission",
    "require_permission",
]
