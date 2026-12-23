"""RBAC matrix: route declarations, role enforcement, tenant isolation and RLS.

The registry in ``veritas_api.identity.permissions`` is the single source of truth.
These tests fail CI when a route is added without a declared permission, when a
role can reach a route it lacks the permission for, when a tenant can read another
tenant's resources through the API, or when a tenant table is missing forced RLS.
"""

from __future__ import annotations

import re
import uuid
from typing import Any

import httpx
import psycopg
import pytest

from veritas_api.db import fetchone, tenant_connection
from veritas_api.identity.permissions import (
    API_KEY_SCOPES,
    ORG_ROLE_PERMISSIONS,
    PROJECT_ROLE_PERMISSIONS,
    PUBLIC_ROUTES,
    ROUTE_PERMISSIONS,
    Permission,
    effective_permissions,
)
from veritas_api.main import create_app

from .helpers import (
    PASSWORD,
    create_api_key,
    csrf_headers,
    ingest_body,
    register_user,
)
from .helpers import ingest as _ingest

# Long-lived stream (covered by the live-tail Playwright spec) and logout (it would
# revoke the session used for the rest of the matrix).
_MATRIX_EXCLUDED = {("GET", "/v1/stream"), ("POST", "/v1/auth/logout")}

_PATH_PARAM = re.compile(r"\{([^}]+)\}")


def _concrete_path(path: str) -> str:
    return _PATH_PARAM.sub(lambda _match: str(uuid.uuid4()), path)


async def _second_member(
    other_client: httpx.AsyncClient,
    db_conn: Any,
    org_id: str,
    *,
    role: str,
) -> dict[str, Any]:
    second = await register_user(other_client)
    with db_conn.cursor() as cur:
        cur.execute(
            "INSERT INTO org_memberships (org_id, user_id, role) VALUES (%s, %s, %s)",
            (org_id, second["user"]["id"], role),
        )
    db_conn.commit()
    login = await other_client.post(
        "/v1/auth/login",
        json={"email": second["user"]["email"], "password": PASSWORD, "org_id": org_id},
    )
    assert login.status_code == 200, login.text
    return second


def test_every_route_declares_a_permission_or_is_public(api_settings) -> None:
    schema = create_app(api_settings).openapi()
    actual = {
        (method.upper(), path)
        for path, operations in schema["paths"].items()
        for method in operations
    }
    undeclared = actual - set(ROUTE_PERMISSIONS) - set(PUBLIC_ROUTES)
    assert undeclared == set(), f"routes without a declared permission: {sorted(undeclared)}"
    stale = set(ROUTE_PERMISSIONS) - actual
    assert stale == set(), f"declared permissions for missing routes: {sorted(stale)}"


def test_registry_invariants() -> None:
    permissions = set(Permission)
    for role, granted in ORG_ROLE_PERMISSIONS.items():
        assert granted <= permissions, role
    for role, granted in PROJECT_ROLE_PERMISSIONS.items():
        assert granted <= permissions, role
    assert set(API_KEY_SCOPES) == permissions
    assert set(ROUTE_PERMISSIONS.values()) <= permissions
    session_permissions = frozenset(Permission) - {Permission.POLICY_EVALUATE}
    assert ORG_ROLE_PERMISSIONS["owner"] == session_permissions
    assert ORG_ROLE_PERMISSIONS["admin"] == session_permissions
    assert PROJECT_ROLE_PERMISSIONS["viewer"] <= PROJECT_ROLE_PERMISSIONS["editor"]
    assert PROJECT_ROLE_PERMISSIONS["editor"] <= PROJECT_ROLE_PERMISSIONS["project_admin"]
    # Human-only permissions are never granted to API keys.
    known_scopes = {
        "read",
        "write",
        "admin",
        "ingest",
        "policy:activate",
        "policy:evaluate",
        "payload:reveal",
    }
    for scopes in API_KEY_SCOPES.values():
        if scopes is not None:
            assert scopes <= known_scopes


async def test_route_role_matrix(
    api_client: httpx.AsyncClient, client_factory: Any, db_conn: Any
) -> None:
    user = await register_user(api_client)
    org_id = user["org"]["id"]
    clients = {"owner": api_client}
    for role in ("admin", "compliance_officer", "approver", "developer", "auditor", "viewer"):
        client = client_factory()
        await _second_member(client, db_conn, org_id, role=role)
        clients[role] = client

    failures: list[str] = []
    for (method, path), permission in sorted(ROUTE_PERMISSIONS.items()):
        if (method, path) in _MATRIX_EXCLUDED:
            continue
        url = _concrete_path(path)
        for role, client in clients.items():
            allowed = permission in ORG_ROLE_PERMISSIONS[role]
            headers = {} if method == "GET" else csrf_headers(client)
            response = await client.request(method, url, headers=headers)
            if not allowed and response.status_code != 403:
                failures.append(
                    f"{role} reached {method} {path} without {permission}: {response.status_code}"
                )
            if allowed and response.status_code == 403:
                failures.append(
                    f"{role} was denied {method} {path} despite {permission}: "
                    f"{response.json().get('detail')}"
                )
    assert failures == [], "\n".join(failures)


async def test_cross_tenant_resources_return_404(
    api_client: httpx.AsyncClient, client_factory: Any
) -> None:
    await register_user(api_client)
    key = await create_api_key(api_client, ["ingest"], name="rbac cross-tenant ingest")
    ingest = await _ingest(api_client, key["key"], ingest_body(f"rbac-{uuid.uuid4().hex[:8]}"))
    assert ingest.status_code == 201, ingest.text
    decision_id = (await api_client.get("/v1/decisions")).json()["items"][0]["decision_id"]

    policy = await api_client.post(
        "/v1/policies",
        json={
            "spec": {
                "id": f"rbac_{uuid.uuid4().hex[:8]}",
                "name": "RBAC Policy",
                "when": "true",
                "then": {"action": "deny", "reason": "rbac"},
            }
        },
        headers=csrf_headers(api_client),
    )
    assert policy.status_code == 201, policy.text
    policy_id = policy.json()["id"]

    incident = await api_client.post(
        "/v1/incidents",
        json={"title": "RBAC cross-tenant incident", "severity": "low"},
        headers=csrf_headers(api_client),
    )
    assert incident.status_code == 201, incident.text
    incident_id = incident.json()["id"]

    approval = await api_client.post(
        "/v1/approvals",
        json={"title": "RBAC cross-tenant approval", "required_role": "approver"},
        headers=csrf_headers(api_client),
    )
    assert approval.status_code == 201, approval.text
    approval_id = approval.json()["id"]

    export = await api_client.post(
        "/v1/exports",
        json={"kind": "proof_bundle", "decision_ids": [decision_id]},
        headers=csrf_headers(api_client),
    )
    assert export.status_code == 201, export.text
    export_id = export.json()["id"]

    dsar = await api_client.post(
        "/v1/dsar",
        json={"kind": "access", "subject_ref": "customer:rbac-cross"},
        headers=csrf_headers(api_client),
    )
    assert dsar.status_code == 201, dsar.text
    dsar_id = dsar.json()["id"]

    webhook = await api_client.post(
        "/v1/webhooks",
        json={"url": "http://localhost:9917/hook"},
        headers=csrf_headers(api_client),
    )
    assert webhook.status_code == 201, webhook.text
    webhook_id = webhook.json()["id"]

    outsider = client_factory()
    await register_user(outsider)
    checks = [
        await outsider.get(f"/v1/decisions/{decision_id}"),
        await outsider.get(f"/v1/policies/{policy_id}"),
        await outsider.get(f"/v1/incidents/{incident_id}"),
        await outsider.get(f"/v1/approvals/{approval_id}"),
        await outsider.get(f"/v1/exports/{export_id}"),
        await outsider.get(f"/v1/exports/{export_id}/download"),
        await outsider.get(f"/v1/dsar/{dsar_id}"),
        await outsider.get(f"/v1/dsar/{dsar_id}/bundle"),
        await outsider.get(f"/v1/webhooks/{webhook_id}/deliveries"),
    ]
    assert [response.status_code for response in checks] == [404] * len(checks)
    # Lists never leak another tenant's rows.
    assert (await outsider.get("/v1/decisions")).json()["items"] == []
    assert (await outsider.get("/v1/dsar")).json()["items"] == []
    assert (await outsider.get("/v1/webhooks")).json()["items"] == []


async def test_tenant_tables_force_rls_with_org_policies(db_conn: Any) -> None:
    with db_conn.cursor() as cur:
        cur.execute(
            """
            SELECT c.relname, c.relrowsecurity, c.relforcerowsecurity
            FROM pg_class c
            JOIN pg_namespace n ON n.oid = c.relnamespace
            WHERE n.nspname = 'public' AND c.relkind = 'r'
              AND EXISTS (
                  SELECT 1 FROM information_schema.columns col
                  WHERE col.table_schema = 'public' AND col.table_name = c.relname
                    AND col.column_name = 'org_id'
              )
            ORDER BY c.relname
            """
        )
        tables = cur.fetchall()
    assert tables
    problems: list[str] = []
    for name, rls, forced in tables:
        if not rls or not forced:
            problems.append(f"{name}: rls={rls} forced={forced}")
            continue
        with db_conn.cursor() as cur:
            cur.execute(
                """
                SELECT pg_get_expr(polqual, polrelid), pg_get_expr(polwithcheck, polrelid)
                FROM pg_policy WHERE polrelid = %s::regclass
                """,
                (f"public.{name}",),
            )
            policies = cur.fetchall()
        if not any(
            using and check and "app.org_id" in using and "app.org_id" in check
            for using, check in policies
        ):
            problems.append(f"{name}: missing USING + WITH CHECK org policy")
    assert problems == [], "\n".join(problems)


async def test_raw_sql_rls_isolates_tenants(
    api_client: httpx.AsyncClient, client_factory: Any, api_settings
) -> None:
    user = await register_user(api_client)
    org_a = user["org"]["id"]
    key = await create_api_key(api_client, ["ingest"], name="rls ingest")
    assert (await _ingest(api_client, key["key"], ingest_body("rls-a"))).status_code == 201

    outsider = client_factory()
    other = await register_user(outsider)
    org_b = other["org"]["id"]
    other_key = await create_api_key(outsider, ["ingest"], name="rls ingest b")
    assert (await _ingest(outsider, other_key["key"], ingest_body("rls-b"))).status_code == 201
    assert org_a != org_b

    tables = ["ledger_events", "decisions", "usage_meters", "agents", "traces"]
    # A dedicated runtime-role connection: the local dev role is a superuser and
    # superusers bypass RLS, so the test must run as veritas_app.
    runtime = await psycopg.AsyncConnection.connect(api_settings.database_url, autocommit=True)
    try:
        await runtime.execute("SET ROLE veritas_app")
        await runtime.execute("SELECT set_config('app.org_id', %s, false)", (org_a,))
        for table in tables:
            async with runtime.cursor() as cur:
                await cur.execute(
                    f"SELECT count(*) FROM {table} WHERE org_id <> %s",  # noqa: S608 - fixed list
                    (org_a,),
                )
                leaked = (await cur.fetchone())[0]
                await cur.execute(f"SELECT count(*) FROM {table}")  # noqa: S608 - fixed list
                visible = (await cur.fetchone())[0]
            assert leaked == 0, f"{table}: RLS leaked {leaked} foreign rows"
            assert visible > 0, f"{table}: runtime role sees no own rows"
    finally:
        await runtime.close()


@pytest.mark.parametrize("table", ["webhooks", "webhook_deliveries", "usage_meters"])
async def test_runtime_role_has_grants_on_new_tenant_tables(api_settings, table: str) -> None:
    async with tenant_connection(api_settings) as conn:
        row = await fetchone(conn, f"SELECT count(*) AS count FROM {table}")  # noqa: S608
    assert row is not None


async def test_project_roles_extend_org_permissions() -> None:
    viewer = effective_permissions("viewer")
    editor = effective_permissions("viewer", "editor")
    admin = effective_permissions("viewer", "project_admin")
    assert Permission.INGEST not in viewer
    assert Permission.INGEST in editor
    assert Permission.POLICY_WRITE in admin
    assert editor < admin
    # A project role never removes the org role's permissions.
    assert viewer <= editor
