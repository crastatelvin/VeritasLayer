"""Policy lifecycle persistence: authoring, versions, activation, retire, rollback.

All SQL for policies lives here. Every function receives a tenant-scoped
connection (forced RLS on ``policies``/``policy_versions``/``policy_evaluations``)
and explicit ``org_id`` filters as defense in depth.

Rules enforced here:

* policy identity (the spec ``id``) is unique per organization and immutable;
* every edit produces a new draft version (``current_version`` is a monotonic
  counter of the latest version; activation never edits an activated spec);
* activation requires permission at the route layer and, when
  ``require_two_person_policy`` is set, a caller different from the version
  author;
* activation supersedes the previously active version (active -> retired);
* rollback creates a new version from an old spec and activates it under the
  same two-person rule, preserving the old author as the version author;
* activation, retirement and rollback append governance ledger events and send
  a transactional ``policy.changed`` NOTIFY for cache invalidation.
"""

from __future__ import annotations

import json
import uuid
from typing import Any

from psycopg.types.json import Jsonb

from ..db import DbConnection, DbRow, execute, fetchall, fetchone
from ..errors import Conflict, Forbidden, NotFound, ValidationFailed
from ..identity.dependencies import Principal, principal_creator_id, scoped_project_id
from ..ledger.access import append_access_event, append_inline_event, default_project_id
from ..log import current_request_id
from ..settings import Settings
from .cel import CelEngine
from .schemas import PolicyCreateRequest, PolicyUpdateRequest, PolicyVersionRequest
from .spec import (
    MAX_SPEC_BYTES,
    PolicySpec,
    PolicySpecError,
    load_policy_yaml,
    validate_policy_spec,
)

__all__ = [
    "activate_policy_version",
    "create_policy",
    "create_policy_version",
    "get_policy_detail",
    "get_simulation_target",
    "list_policies",
    "load_visible_policy",
    "notify_policy_changed",
    "retire_policy_version",
    "rollback_policy",
    "update_policy",
]


def _actor(principal: Principal) -> dict[str, str]:
    if principal.kind == "api_key":
        return {"type": "api_key", "id": str(principal.api_key_id)}
    return {"type": "user", "id": str(principal.user_id)}


def _user_id(principal: Principal) -> uuid.UUID | None:
    return principal_creator_id(principal)


def _version_dict(row: DbRow) -> dict[str, Any]:
    return {
        "id": row["id"],
        "version": row["version"],
        "status": row["status"],
        "spec": row["spec"],
        "compiled_ast": row["compiled_ast"],
        "created_by": row["created_by"],
        "created_at": row["created_at"],
        "activated_by": row["activated_by"],
        "activated_at": row["activated_at"],
    }


def _detail(policy_row: DbRow, versions: list[DbRow]) -> dict[str, Any]:
    active_version = next((row["version"] for row in versions if row["status"] == "active"), None)
    return {
        "id": policy_row["id"],
        "name": policy_row["name"],
        "project_id": policy_row["project_id"],
        "current_version": policy_row["current_version"],
        "active_version": active_version,
        "created_by": policy_row["created_by"],
        "created_at": policy_row["created_at"],
        "versions": [_version_dict(row) for row in versions],
    }


def _parse_spec(
    *,
    yaml_text: str | None,
    spec_data: dict[str, Any] | None,
    version: int,
    cel: CelEngine,
    expected_id: str | None = None,
) -> tuple[PolicySpec, dict[str, Any], dict[str, Any]]:
    if yaml_text is not None and spec_data is not None:
        raise ValueError("yaml and spec are mutually exclusive")
    if spec_data is not None:
        try:
            encoded = json.dumps(spec_data, separators=(",", ":")).encode("utf-8")
        except (TypeError, ValueError) as exc:
            raise ValidationFailed(
                "invalid policy spec",
                errors=[{"path": "$", "code": "not_json", "message": str(exc)}],
            ) from exc
        if len(encoded) > MAX_SPEC_BYTES:
            raise ValidationFailed(
                "invalid policy spec",
                errors=[
                    {
                        "path": "$",
                        "code": "too_large",
                        "message": f"policy document exceeds {MAX_SPEC_BYTES} bytes",
                    }
                ],
            )
    try:
        if yaml_text is not None:
            spec = load_policy_yaml(yaml_text, cel=cel)
        else:
            assert spec_data is not None
            spec = validate_policy_spec(spec_data, cel=cel)
    except PolicySpecError as exc:
        raise ValidationFailed("invalid policy spec", errors=exc.to_errors()) from exc

    if expected_id is not None and spec.id != expected_id:
        raise ValidationFailed(
            "policy id is immutable",
            errors=[
                {
                    "path": "id",
                    "code": "id_mismatch",
                    "message": f"spec id must match {expected_id!r}",
                }
            ],
        )

    # The server owns the version counter; a submitted version is ignored.
    spec = spec.model_copy(update={"version": version})
    compiled = cel.compile(spec.when)
    compiled_ast = {
        "source": spec.when,
        "ast_nodes": compiled.nodes,
        "ast_depth": compiled.depth,
        "macros": compiled.macros,
    }
    return spec, spec.model_dump(mode="json"), compiled_ast


async def _ensure_project(conn: DbConnection, org_id: uuid.UUID, project_id: uuid.UUID) -> None:
    row = await fetchone(
        conn,
        "SELECT 1 AS ok FROM projects WHERE id = %s AND org_id = %s",
        (project_id, org_id),
    )
    if row is None:
        raise NotFound("Project not found")


async def _lock_policy(conn: DbConnection, org_id: uuid.UUID, policy_id: str) -> DbRow:
    row = await fetchone(
        conn,
        "SELECT * FROM policies WHERE org_id = %s AND id = %s FOR UPDATE",
        (org_id, policy_id),
    )
    if row is None:
        raise NotFound("Policy not found")
    return row


def _assert_visible(policy: DbRow, project_scope: uuid.UUID | None) -> None:
    if project_scope is not None and policy["project_id"] not in (None, project_scope):
        raise NotFound("Policy not found")


async def _versions(conn: DbConnection, org_id: uuid.UUID, policy_id: str) -> list[DbRow]:
    return await fetchall(
        conn,
        """
        SELECT * FROM policy_versions
        WHERE org_id = %s AND policy_id = %s
        ORDER BY version
        """,
        (org_id, policy_id),
    )


async def _event_project(conn: DbConnection, org_id: uuid.UUID, policy: DbRow) -> uuid.UUID:
    project_id = policy["project_id"]
    if project_id is not None:
        return uuid.UUID(str(project_id))
    return await default_project_id(conn, org_id)


async def notify_policy_changed(conn: DbConnection, org_id: uuid.UUID) -> None:
    """Publish a transactional cache-invalidation signal (delivered on commit)."""
    await fetchone(conn, "SELECT pg_notify('policy.changed', %s)", (str(org_id),))


async def create_policy(
    conn: DbConnection, principal: Principal, payload: PolicyCreateRequest
) -> dict[str, Any]:
    """Create a policy and its first draft version (version 1)."""
    org_id = principal.org_id
    project_id = scoped_project_id(principal, payload.project_id)
    if project_id is not None:
        await _ensure_project(conn, org_id, project_id)
    cel = CelEngine()
    spec, spec_json, compiled_ast = _parse_spec(
        yaml_text=payload.yaml, spec_data=payload.spec, version=1, cel=cel
    )
    author = _user_id(principal)
    policy = await fetchone(
        conn,
        """
        INSERT INTO policies (org_id, project_id, id, name, current_version, created_by)
        VALUES (%s, %s, %s, %s, 1, %s)
        ON CONFLICT (org_id, id) DO NOTHING
        RETURNING *
        """,
        (org_id, project_id, spec.id, spec.name, author),
    )
    if policy is None:
        raise Conflict(f"policy {spec.id!r} already exists")
    version_row = await fetchone(
        conn,
        """
        INSERT INTO policy_versions (
            org_id, policy_id, version, spec, compiled_ast, status, created_by
        ) VALUES (%s, %s, 1, %s, %s, 'draft', %s)
        RETURNING *
        """,
        (org_id, spec.id, Jsonb(spec_json), Jsonb(compiled_ast), author),
    )
    assert version_row is not None
    await append_access_event(
        conn,
        org_id=org_id,
        project_id=await _event_project(conn, org_id, policy),
        actor=_actor(principal),
        action="policy.created",
        resource=f"policy:{spec.id}",
        request_id=current_request_id(),
    )
    return _detail(policy, [version_row])


async def list_policies(
    conn: DbConnection,
    org_id: uuid.UUID,
    *,
    limit: int,
    after: tuple[Any, str] | None,
    project_scope: uuid.UUID | None,
) -> list[DbRow]:
    cursor_ts, cursor_id = after if after is not None else (None, None)
    return await fetchall(
        conn,
        """
        SELECT p.*,
               (SELECT v.version FROM policy_versions v
                WHERE v.org_id = p.org_id AND v.policy_id = p.id AND v.status = 'active'
                LIMIT 1) AS active_version
        FROM policies p
        WHERE p.org_id = %s
          AND (%s::uuid IS NULL OR p.project_id IS NULL OR p.project_id = %s::uuid)
          AND (%s::timestamptz IS NULL OR (p.created_at, p.id) < (%s, %s))
        ORDER BY p.created_at DESC, p.id DESC
        LIMIT %s
        """,
        (org_id, project_scope, project_scope, cursor_ts, cursor_ts, cursor_id, limit),
    )


async def load_visible_policy(
    conn: DbConnection,
    org_id: uuid.UUID,
    policy_id: str,
    *,
    project_scope: uuid.UUID | None = None,
) -> DbRow:
    """Fetch a policy or raise a non-leaking 404 for invisible/unknown ids."""
    policy = await fetchone(
        conn, "SELECT * FROM policies WHERE org_id = %s AND id = %s", (org_id, policy_id)
    )
    if policy is None:
        raise NotFound("Policy not found")
    _assert_visible(policy, project_scope)
    return policy


async def get_policy_detail(
    conn: DbConnection,
    org_id: uuid.UUID,
    policy_id: str,
    *,
    project_scope: uuid.UUID | None = None,
) -> dict[str, Any]:
    policy = await load_visible_policy(conn, org_id, policy_id, project_scope=project_scope)
    return _detail(policy, await _versions(conn, org_id, policy_id))


async def get_simulation_target(
    conn: DbConnection, principal: Principal, policy_id: str, version: int | None
) -> DbRow:
    """The version to dry-run: explicit, else the newest version of the policy."""
    await load_visible_policy(conn, principal.org_id, policy_id, project_scope=principal.project_id)
    if version is not None:
        target = await fetchone(
            conn,
            """
            SELECT * FROM policy_versions
            WHERE org_id = %s AND policy_id = %s AND version = %s
            """,
            (principal.org_id, policy_id, version),
        )
    else:
        target = await fetchone(
            conn,
            """
            SELECT * FROM policy_versions
            WHERE org_id = %s AND policy_id = %s
            ORDER BY version DESC LIMIT 1
            """,
            (principal.org_id, policy_id),
        )
    if target is None:
        raise NotFound("Policy version not found")
    return target


async def _create_version_locked(
    conn: DbConnection,
    policy: DbRow,
    principal: Principal,
    *,
    yaml_text: str | None = None,
    spec_data: dict[str, Any] | None = None,
    copy_from_version: int | None = None,
    created_by_override: uuid.UUID | None = None,
    use_override: bool = False,
) -> tuple[DbRow, DbRow]:
    """Insert the next draft version while the policy row is locked."""
    org_id = uuid.UUID(str(policy["org_id"]))
    policy_id = str(policy["id"])
    next_version = int(policy["current_version"]) + 1
    cel = CelEngine()
    if copy_from_version is not None:
        source = await fetchone(
            conn,
            """
            SELECT * FROM policy_versions
            WHERE org_id = %s AND policy_id = %s AND version = %s
            """,
            (org_id, policy_id, copy_from_version),
        )
        if source is None:
            raise NotFound("Policy version not found")
        spec_data = dict(source["spec"])
        yaml_text = None
    spec, spec_json, compiled_ast = _parse_spec(
        yaml_text=yaml_text,
        spec_data=spec_data,
        version=next_version,
        cel=cel,
        expected_id=policy_id,
    )
    author = created_by_override if use_override else _user_id(principal)
    version_row = await fetchone(
        conn,
        """
        INSERT INTO policy_versions (
            org_id, policy_id, version, spec, compiled_ast, status, created_by
        ) VALUES (%s, %s, %s, %s, %s, 'draft', %s)
        RETURNING *
        """,
        (org_id, policy_id, next_version, Jsonb(spec_json), Jsonb(compiled_ast), author),
    )
    assert version_row is not None
    updated = await fetchone(
        conn,
        """
        UPDATE policies SET current_version = %s, name = %s
        WHERE org_id = %s AND id = %s
        RETURNING *
        """,
        (next_version, spec.name, org_id, policy_id),
    )
    assert updated is not None
    return version_row, updated


async def create_policy_version(
    conn: DbConnection, principal: Principal, policy_id: str, payload: PolicyVersionRequest
) -> dict[str, Any]:
    """Add the next draft version (new spec, or a copy of an earlier version)."""
    policy = await _lock_policy(conn, principal.org_id, policy_id)
    _assert_visible(policy, principal.project_id)
    version_row, updated = await _create_version_locked(
        conn,
        policy,
        principal,
        yaml_text=payload.yaml,
        spec_data=payload.spec,
        copy_from_version=payload.copy_from_version,
    )
    await append_access_event(
        conn,
        org_id=principal.org_id,
        project_id=await _event_project(conn, principal.org_id, updated),
        actor=_actor(principal),
        action="policy.version_created",
        resource=f"policy:{policy_id}@v{version_row['version']}",
        request_id=current_request_id(),
    )
    return _detail(updated, await _versions(conn, principal.org_id, policy_id))


async def update_policy(
    conn: DbConnection, principal: Principal, policy_id: str, payload: PolicyUpdateRequest
) -> dict[str, Any]:
    """Update metadata, and/or create a new draft version when a spec is supplied."""
    policy = await _lock_policy(conn, principal.org_id, policy_id)
    _assert_visible(policy, principal.project_id)
    fields_set = payload.model_fields_set
    changed_metadata = False

    name = policy["name"]
    project_id = policy["project_id"]
    if "project_id" in fields_set:
        requested = scoped_project_id(principal, payload.project_id)
        if requested is not None:
            await _ensure_project(conn, principal.org_id, requested)
        if requested != project_id:
            project_id = requested
            changed_metadata = True
    if "name" in fields_set and payload.name is not None and payload.name != name:
        name = payload.name
        changed_metadata = True
    if changed_metadata:
        updated = await fetchone(
            conn,
            """
            UPDATE policies SET name = %s, project_id = %s
            WHERE org_id = %s AND id = %s
            RETURNING *
            """,
            (name, project_id, principal.org_id, policy_id),
        )
        assert updated is not None
        policy = updated

    if payload.yaml is not None or payload.spec is not None:
        version_row, policy = await _create_version_locked(
            conn, policy, principal, yaml_text=payload.yaml, spec_data=payload.spec
        )
        await append_access_event(
            conn,
            org_id=principal.org_id,
            project_id=await _event_project(conn, principal.org_id, policy),
            actor=_actor(principal),
            action="policy.version_created",
            resource=f"policy:{policy_id}@v{version_row['version']}",
            request_id=current_request_id(),
        )
    elif changed_metadata:
        await append_access_event(
            conn,
            org_id=principal.org_id,
            project_id=await _event_project(conn, principal.org_id, policy),
            actor=_actor(principal),
            action="policy.updated",
            resource=f"policy:{policy_id}",
            request_id=current_request_id(),
        )
    return _detail(policy, await _versions(conn, principal.org_id, policy_id))


async def _activate_locked(
    conn: DbConnection,
    settings: Settings,
    policy: DbRow,
    target: DbRow,
    principal: Principal,
    *,
    rollback_of: int | None = None,
) -> dict[str, Any]:
    org_id = uuid.UUID(str(policy["org_id"]))
    actor_id = _user_id(principal)
    if settings.require_two_person_policy:
        author = target["created_by"]
        if actor_id is None:
            raise Forbidden("two-person rule: caller identity is unknown")
        if author is None:
            raise Forbidden("two-person rule: policy author identity is unknown")
        if actor_id == author:
            raise Forbidden("two-person rule: the policy author cannot activate this version")

    previous = await fetchone(
        conn,
        """
        SELECT * FROM policy_versions
        WHERE org_id = %s AND policy_id = %s AND status = 'active'
        FOR UPDATE
        """,
        (org_id, policy["id"]),
    )
    if previous is not None:
        await execute(
            conn,
            """
            UPDATE policy_versions SET status = 'retired'
            WHERE org_id = %s AND policy_id = %s AND status = 'active'
            """,
            (org_id, policy["id"]),
        )
    activated = await fetchone(
        conn,
        """
        UPDATE policy_versions
        SET status = 'active', activated_by = %s, activated_at = now()
        WHERE org_id = %s AND id = %s
        RETURNING *
        """,
        (actor_id, org_id, target["id"]),
    )
    assert activated is not None
    payload: dict[str, Any] = {
        "policy_id": policy["id"],
        "version": activated["version"],
        "version_id": str(activated["id"]),
        "previous_version": previous["version"] if previous is not None else None,
    }
    if rollback_of is not None:
        payload["rollback_of"] = rollback_of
    await append_inline_event(
        conn,
        org_id=org_id,
        project_id=await _event_project(conn, org_id, policy),
        stream_id="governance",
        event_type="policy.activated",
        actor=_actor(principal),
        payload_inline=payload,
    )
    await notify_policy_changed(conn, org_id)
    return _detail(policy, await _versions(conn, org_id, str(policy["id"])))


async def activate_policy_version(
    conn: DbConnection,
    settings: Settings,
    principal: Principal,
    policy_id: str,
    version: int | None,
) -> dict[str, Any]:
    """Activate a draft version, superseding the current active version."""
    policy = await _lock_policy(conn, principal.org_id, policy_id)
    _assert_visible(policy, principal.project_id)
    if version is None:
        target = await fetchone(
            conn,
            """
            SELECT * FROM policy_versions
            WHERE org_id = %s AND policy_id = %s AND status = 'draft'
            ORDER BY version DESC LIMIT 1
            FOR UPDATE
            """,
            (principal.org_id, policy_id),
        )
        if target is None:
            raise Conflict("policy has no draft version to activate")
    else:
        target = await fetchone(
            conn,
            """
            SELECT * FROM policy_versions
            WHERE org_id = %s AND policy_id = %s AND version = %s
            FOR UPDATE
            """,
            (principal.org_id, policy_id, version),
        )
        if target is None:
            raise NotFound("Policy version not found")
    if target["status"] == "active":
        raise Conflict("policy version is already active")
    if target["status"] == "retired":
        raise Conflict("retired policy versions cannot be activated; use rollback")
    return await _activate_locked(conn, settings, policy, target, principal)


async def retire_policy_version(
    conn: DbConnection,
    principal: Principal,
    policy_id: str,
    version: int | None,
) -> dict[str, Any]:
    """Retire the active (or named active) policy version."""
    policy = await _lock_policy(conn, principal.org_id, policy_id)
    _assert_visible(policy, principal.project_id)
    if version is None:
        target = await fetchone(
            conn,
            """
            SELECT * FROM policy_versions
            WHERE org_id = %s AND policy_id = %s AND status = 'active'
            FOR UPDATE
            """,
            (principal.org_id, policy_id),
        )
        if target is None:
            raise Conflict("policy has no active version")
    else:
        target = await fetchone(
            conn,
            """
            SELECT * FROM policy_versions
            WHERE org_id = %s AND policy_id = %s AND version = %s
            FOR UPDATE
            """,
            (principal.org_id, policy_id, version),
        )
        if target is None:
            raise NotFound("Policy version not found")
        if target["status"] != "active":
            raise Conflict(f"policy version is {target['status']}, not active")
    await execute(
        conn,
        """
        UPDATE policy_versions SET status = 'retired'
        WHERE org_id = %s AND id = %s
        """,
        (principal.org_id, target["id"]),
    )
    await append_inline_event(
        conn,
        org_id=principal.org_id,
        project_id=await _event_project(conn, principal.org_id, policy),
        stream_id="governance",
        event_type="policy.retired",
        actor=_actor(principal),
        payload_inline={
            "policy_id": policy_id,
            "version": target["version"],
            "version_id": str(target["id"]),
        },
    )
    await notify_policy_changed(conn, principal.org_id)
    return _detail(policy, await _versions(conn, principal.org_id, policy_id))


async def rollback_policy(
    conn: DbConnection,
    settings: Settings,
    principal: Principal,
    policy_id: str,
    source_version: int,
) -> dict[str, Any]:
    """Activate a new version copied from an earlier retired version."""
    policy = await _lock_policy(conn, principal.org_id, policy_id)
    _assert_visible(policy, principal.project_id)
    source = await fetchone(
        conn,
        """
        SELECT * FROM policy_versions
        WHERE org_id = %s AND policy_id = %s AND version = %s
        """,
        (principal.org_id, policy_id, source_version),
    )
    if source is None:
        raise NotFound("Policy version not found")
    if source["status"] == "draft":
        raise Conflict("cannot roll back to a draft version")
    if source["status"] == "active":
        raise Conflict("policy version is already active")
    new_version, updated = await _create_version_locked(
        conn,
        policy,
        principal,
        copy_from_version=source_version,
        created_by_override=source["created_by"],
        use_override=True,
    )
    return await _activate_locked(
        conn,
        settings,
        updated,
        new_version,
        principal,
        rollback_of=source_version,
    )
