"""Policy governance API, lifecycle, cache invalidation and hot-path tests."""

from __future__ import annotations

import asyncio
import contextlib
import math
import os
import time
import uuid
from collections.abc import Callable
from typing import Any

import httpx
import psycopg
import pytest

from veritas_api.db import execute, fetchall, fetchone, tenant_connection
from veritas_api.main import create_app
from veritas_api.metrics import REGISTRY
from veritas_api.policy.cache import (
    PolicyCache,
    apply_policy_notification,
    run_policy_listener,
)
from veritas_verify.events import verify_event_chain

from .helpers import (
    PASSWORD,
    create_api_key,
    csrf_headers,
    make_client,
    register_user,
)

ClientFactory = Callable[[], httpx.AsyncClient]


def _policy_spec(
    policy_id: str,
    *,
    when: str = 'decision.type == "refund" && decision.amount_usd > 500',
    action: str = "deny",
    fail_mode: str = "closed",
    priority: int = 100,
    reason: str = "policy_matched",
) -> dict[str, Any]:
    if action == "deny":
        then: dict[str, Any] = {"action": "deny", "reason": reason}
    elif action == "allow":
        then = {"action": "allow", "reason": reason}
    elif action == "require_approval":
        then = {
            "action": "require_approval",
            "approvers": {"role": "finance_approver", "min": 1, "not_same_as": "requester"},
            "sla_minutes": 60,
            "on_timeout": "deny",
            "reason": reason,
        }
    elif action == "redact":
        then = {
            "action": "redact",
            "fields": ["request.email"],
            "mode": "mask",
            "reason": reason,
        }
    else:  # pragma: no cover - test helper misuse
        raise ValueError(action)
    return {
        "id": policy_id,
        "name": f"Policy {policy_id}",
        "version": 9,
        "priority": priority,
        "when": when,
        "then": then,
        "fail_mode": fail_mode,
    }


def _context(**overrides: Any) -> dict[str, Any]:
    data: dict[str, Any] = {
        "agent": {
            "name": "refund-agent",
            "version": "1.2.0",
            "risk_class": "high",
            "metadata": {"team": "support"},
        },
        "decision": {
            "type": "refund",
            "outcome": "refund",
            "amount_usd": 900.0,
            "attributes": {"channel": "web"},
        },
        "actor": {"id": "user-1", "role": "support"},
        "environment": "production",
        "request": {"ticket": "T-1"},
    }
    data.update(overrides)
    return data


async def _create_policy(
    client: httpx.AsyncClient, spec: dict[str, Any], *, project_id: str | None = None
) -> httpx.Response:
    body: dict[str, Any] = {"spec": spec}
    if project_id is not None:
        body["project_id"] = project_id
    return await client.post("/v1/policies", json=body, headers=csrf_headers(client))


async def _activate(
    client: httpx.AsyncClient,
    policy_id: str,
    version: int | None = None,
    *,
    headers: dict[str, str] | None = None,
) -> httpx.Response:
    payload = {"version": version} if version is not None else None
    return await client.post(
        f"/v1/policies/{policy_id}/activate",
        json=payload,
        headers=headers if headers is not None else csrf_headers(client),
    )


async def _second_member(
    other_client: httpx.AsyncClient,
    db_conn: Any,
    org_id: str,
    *,
    role: str = "admin",
) -> dict[str, Any]:
    """Register another user, grant them ``role`` in ``org_id`` and login there."""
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


async def _active_policy(
    author_client: httpx.AsyncClient,
    approver_client: httpx.AsyncClient,
    db_conn: Any,
    spec: dict[str, Any],
    *,
    project_id: str | None = None,
) -> None:
    created = await _create_policy(author_client, spec, project_id=project_id)
    assert created.status_code == 201, created.text
    activated = await _activate(approver_client, spec["id"])
    assert activated.status_code == 200, activated.text


def _governance_envelopes(db_conn: Any, org_id: str) -> list[dict[str, Any]]:
    with db_conn.cursor() as cur:
        cur.execute(
            """
            SELECT envelope FROM ledger_events
            WHERE org_id = %s AND stream_id = 'governance' ORDER BY seq
            """,
            (org_id,),
        )
        return [row[0] for row in cur.fetchall()]


def _access_actions(db_conn: Any, org_id: str) -> list[str]:
    with db_conn.cursor() as cur:
        cur.execute(
            """
            SELECT envelope FROM ledger_events
            WHERE org_id = %s AND stream_id = 'access' ORDER BY seq
            """,
            (org_id,),
        )
        return [row[0]["payload_inline"]["action"] for row in cur.fetchall()]


async def test_policy_lifecycle_yaml_versions_and_metadata(
    api_client: httpx.AsyncClient, db_conn: Any
) -> None:
    user = await register_user(api_client)
    org_id = user["org"]["id"]

    yaml_text = """\
id: high_value_refund_requires_approval
name: High-value refunds need approval
version: 3
stage: pre_execution
when: 'decision.type == "refund" && decision.amount_usd > 500'
then:
  action: require_approval
  approvers: {role: "finance_approver", min: 1, not_same_as: "requester"}
  sla_minutes: 60
  on_timeout: deny
fail_mode: closed
control: {framework: "eu_ai_act", ref: "Art.14"}
"""
    created = await api_client.post(
        "/v1/policies", json={"yaml": yaml_text}, headers=csrf_headers(api_client)
    )
    assert created.status_code == 201, created.text
    body = created.json()
    assert body["id"] == "high_value_refund_requires_approval"
    assert body["current_version"] == 1
    assert body["active_version"] is None
    assert body["created_by"] == user["user"]["id"]
    assert len(body["versions"]) == 1
    first = body["versions"][0]
    assert first["version"] == 1
    assert first["status"] == "draft"
    assert first["spec"]["version"] == 1
    assert first["spec"]["then"]["action"] == "require_approval"
    assert first["compiled_ast"]["source"] == first["spec"]["when"]
    assert first["compiled_ast"]["ast_nodes"] >= 1
    assert first["compiled_ast"]["ast_depth"] >= 1
    assert first["compiled_ast"]["macros"] == 0

    listed = await api_client.get("/v1/policies")
    assert listed.status_code == 200
    items = listed.json()["items"]
    assert [item["id"] for item in items] == ["high_value_refund_requires_approval"]
    assert items[0]["active_version"] is None

    detail = await api_client.get("/v1/policies/high_value_refund_requires_approval")
    assert detail.status_code == 200
    assert detail.json()["versions"][0]["spec"]["control"]["ref"] == "Art.14"

    second = await api_client.post(
        "/v1/policies/high_value_refund_requires_approval/versions",
        json={"spec": _policy_spec("high_value_refund_requires_approval", action="deny")},
        headers=csrf_headers(api_client),
    )
    assert second.status_code == 201, second.text
    second_body = second.json()
    assert second_body["current_version"] == 2
    assert [v["status"] for v in second_body["versions"]] == ["draft", "draft"]
    assert second_body["versions"][1]["spec"]["then"]["action"] == "deny"

    copied = await api_client.post(
        "/v1/policies/high_value_refund_requires_approval/versions",
        json={"copy_from_version": 1},
        headers=csrf_headers(api_client),
    )
    assert copied.status_code == 201, copied.text
    copied_body = copied.json()
    assert copied_body["current_version"] == 3
    assert copied_body["versions"][2]["spec"]["when"] == (
        'decision.type == "refund" && decision.amount_usd > 500'
    )
    assert copied_body["versions"][2]["spec"]["version"] == 3

    renamed = await api_client.patch(
        "/v1/policies/high_value_refund_requires_approval",
        json={"name": "Refund approval gate"},
        headers=csrf_headers(api_client),
    )
    assert renamed.status_code == 200, renamed.text
    assert renamed.json()["name"] == "Refund approval gate"
    assert renamed.json()["current_version"] == 3

    patched = await api_client.patch(
        "/v1/policies/high_value_refund_requires_approval",
        json={"spec": _policy_spec("high_value_refund_requires_approval", when="true")},
        headers=csrf_headers(api_client),
    )
    assert patched.status_code == 200, patched.text
    assert patched.json()["current_version"] == 4
    assert patched.json()["versions"][3]["spec"]["when"] == "true"

    duplicate = await _create_policy(
        api_client, _policy_spec("high_value_refund_requires_approval")
    )
    assert duplicate.status_code == 409
    assert duplicate.json()["code"] == "conflict"

    actions = _access_actions(db_conn, org_id)
    assert "policy.created" in actions
    assert "policy.version_created" in actions
    assert "policy.updated" in actions


async def test_policy_validation_errors_have_paths(api_client: httpx.AsyncClient) -> None:
    await register_user(api_client)
    bad_role = _policy_spec("bad_approver")
    bad_role["then"] = {
        "action": "require_approval",
        "approvers": {"role": "X", "min": 1},
    }
    response = await _create_policy(api_client, bad_role)
    assert response.status_code == 422, response.text
    body = response.json()
    assert body["code"] == "validation_failed"
    assert any(error["path"] == "then.approvers.role" for error in body["errors"])

    bad_cel = _policy_spec("bad_cel", when="decision.type ==")
    cel_response = await _create_policy(api_client, bad_cel)
    assert cel_response.status_code == 422
    assert any(error["path"] == "when" for error in cel_response.json()["errors"])

    both = await api_client.post(
        "/v1/policies",
        json={"spec": _policy_spec("both"), "yaml": "id: both"},
        headers=csrf_headers(api_client),
    )
    assert both.status_code == 422
    assert both.json()["code"] == "validation_failed"

    neither = await api_client.post("/v1/policies", json={}, headers=csrf_headers(api_client))
    assert neither.status_code == 422

    bad_yaml = await api_client.post(
        "/v1/policies", json={"yaml": "id: [unterminated"}, headers=csrf_headers(api_client)
    )
    assert bad_yaml.status_code == 422

    await _create_policy(api_client, _policy_spec("listed_policy"))
    bad_cursor = await api_client.get("/v1/policies?cursor=not-a-cursor")
    assert bad_cursor.status_code == 422
    bad_cursor_ts = await api_client.get("/v1/policies?cursor=WyJub3QtYS10aW1lIiwieCJd")
    assert bad_cursor_ts.status_code == 422

    missing_version = await api_client.patch(
        "/v1/policies/listed_policy",
        json={"spec": {}},
        headers=csrf_headers(api_client),
    )
    assert missing_version.status_code == 422
    assert missing_version.json()["code"] == "validation_failed"

    update_unknown_id = await api_client.patch(
        "/v1/policies/does_not_exist",
        json={"name": "x"},
        headers=csrf_headers(api_client),
    )
    assert update_unknown_id.status_code == 404
    version_unknown = await api_client.post(
        "/v1/policies/does_not_exist/versions",
        json={"copy_from_version": 1},
        headers=csrf_headers(api_client),
    )
    assert version_unknown.status_code == 404
    copy_unknown = await api_client.post(
        "/v1/policies/listed_policy/versions",
        json={"copy_from_version": 99},
        headers=csrf_headers(api_client),
    )
    assert copy_unknown.status_code == 404


async def test_policy_roles_scopes_and_two_person_activation(
    api_client: httpx.AsyncClient, client_factory: ClientFactory, db_conn: Any
) -> None:
    author = await register_user(api_client)
    org_id = author["org"]["id"]
    created = await _create_policy(api_client, _policy_spec("two_person_policy"))
    assert created.status_code == 201

    # Two-person rule: the Owner who authored version 1 cannot activate it.
    self_activate = await _activate(api_client, "two_person_policy")
    assert self_activate.status_code == 403
    assert "two-person" in self_activate.json()["detail"]

    # A key created by the same user also cannot self-activate (creator identity).
    own_key = await create_api_key(api_client, ["policy:activate"], name="own activate key")
    key_client = client_factory()
    key_client.headers["Authorization"] = f"Bearer {own_key['key']}"
    self_via_key = await _activate(
        key_client,
        "two_person_policy",
        headers={"Authorization": key_client.headers["Authorization"]},
    )
    assert self_via_key.status_code == 403

    # A write key may author drafts but lacks the activation scope.
    write_key = await create_api_key(api_client, ["write"], name="author key")
    writer = client_factory()
    writer.headers["Authorization"] = f"Bearer {write_key['key']}"
    key_created = await writer.post("/v1/policies", json={"spec": _policy_spec("key_authored")})
    assert key_created.status_code == 201, key_created.text
    unprivileged_activate = await writer.post(
        "/v1/policies/key_authored/activate",
        headers={"Authorization": writer.headers["Authorization"]},
    )
    assert unprivileged_activate.status_code == 403
    assert "policy:activate" in unprivileged_activate.json()["detail"]

    # An admin-scoped key created by a different admin can activate.
    approver_client = client_factory()
    approver = await _second_member(approver_client, db_conn, org_id, role="admin")
    approver_key = await create_api_key(approver_client, ["policy:activate"], name="approver key")
    activate_key_client = client_factory()
    activate_key_client.headers["Authorization"] = f"Bearer {approver_key['key']}"
    activated_by_key = await activate_key_client.post("/v1/policies/two_person_policy/activate")
    assert activated_by_key.status_code == 200, activated_by_key.text
    detail = activated_by_key.json()
    assert detail["active_version"] == 1
    assert detail["versions"][0]["status"] == "active"
    assert detail["versions"][0]["activated_by"] == approver["user"]["id"]

    # A Developer can author drafts but cannot activate or retire.
    developer_client = client_factory()
    await _second_member(developer_client, db_conn, org_id, role="developer")
    dev_created = await _create_policy(developer_client, _policy_spec("developer_draft"))
    assert dev_created.status_code == 201, dev_created.text
    dev_activate = await _activate(developer_client, "developer_draft")
    assert dev_activate.status_code == 403
    dev_retire = await developer_client.post(
        "/v1/policies/two_person_policy/retire", headers=csrf_headers(developer_client)
    )
    assert dev_retire.status_code == 403

    # A Viewer cannot author and an Approver cannot author.
    viewer_client = client_factory()
    await _second_member(viewer_client, db_conn, org_id, role="viewer")
    viewer_create = await _create_policy(viewer_client, _policy_spec("viewer_denied"))
    assert viewer_create.status_code == 403

    # A read-only API key cannot author.
    read_key = await create_api_key(api_client, ["read"], name="read only")
    read_client = client_factory()
    read_client.headers["Authorization"] = f"Bearer {read_key['key']}"
    read_created = await read_client.post(
        "/v1/policies", json={"spec": _policy_spec("read_denied")}
    )
    assert read_created.status_code == 403

    # The approver session itself can activate the developer's draft.
    activated = await _activate(approver_client, "developer_draft")
    assert activated.status_code == 200, activated.text
    assert activated.json()["active_version"] == 1

    # API-key-created keys inherit the accountable creator: a write key minted
    # by the owner's admin key still cannot have its policy activated by the owner.
    owner_admin_key = await create_api_key(api_client, ["admin"], name="owner admin key")
    owner_admin = client_factory()
    owner_admin.headers["Authorization"] = f"Bearer {owner_admin_key['key']}"
    minted = await owner_admin.post(
        "/v1/api-keys", json={"name": "chained write key", "scopes": ["write"]}
    )
    assert minted.status_code == 201, minted.text
    chained_writer = client_factory()
    chained_writer.headers["Authorization"] = f"Bearer {minted.json()['key']}"
    chained_created = await chained_writer.post(
        "/v1/policies", json={"spec": _policy_spec("chained_author_policy")}
    )
    assert chained_created.status_code == 201, chained_created.text
    chained_self = await _activate(api_client, "chained_author_policy")
    assert chained_self.status_code == 403
    assert "two-person" in chained_self.json()["detail"]
    chained_approved = await _activate(approver_client, "chained_author_policy")
    assert chained_approved.status_code == 200, chained_approved.text

    # A legacy key with no recorded creator cannot author a version that is
    # activated under the two-person rule (fail closed on unknown identity).
    orphan_key = await create_api_key(api_client, ["write"], name="orphan author key")
    with db_conn.cursor() as cur:
        cur.execute("UPDATE api_keys SET created_by = NULL WHERE id = %s", (orphan_key["id"],))
    db_conn.commit()
    orphan_writer = client_factory()
    orphan_writer.headers["Authorization"] = f"Bearer {orphan_key['key']}"
    orphan_created = await orphan_writer.post(
        "/v1/policies", json={"spec": _policy_spec("orphan_author_policy")}
    )
    assert orphan_created.status_code == 201, orphan_created.text
    assert orphan_created.json()["created_by"] is None
    orphan_activate = await _activate(approver_client, "orphan_author_policy")
    assert orphan_activate.status_code == 403
    assert "two-person" in orphan_activate.json()["detail"]


async def test_policy_activation_retire_rollback_and_immutability(
    api_client: httpx.AsyncClient, client_factory: ClientFactory, db_conn: Any
) -> None:
    author = await register_user(api_client)
    org_id = author["org"]["id"]
    approver = client_factory()
    second = await _second_member(approver, db_conn, org_id, role="admin")
    approver_id = second["user"]["id"]

    assert (await _create_policy(api_client, _policy_spec("lifecycle_policy"))).status_code == 201
    first_activation = await _activate(approver, "lifecycle_policy", 1)
    assert first_activation.status_code == 200, first_activation.text
    assert first_activation.json()["active_version"] == 1

    already_active = await _activate(approver, "lifecycle_policy", 1)
    assert already_active.status_code == 409
    missing_version = await _activate(approver, "lifecycle_policy", 99)
    assert missing_version.status_code == 404

    retire = await approver.post(
        "/v1/policies/lifecycle_policy/retire", headers=csrf_headers(approver)
    )
    assert retire.status_code == 200, retire.text
    assert retire.json()["active_version"] is None
    assert retire.json()["versions"][0]["status"] == "retired"
    retire_again = await approver.post(
        "/v1/policies/lifecycle_policy/retire", headers=csrf_headers(approver)
    )
    assert retire_again.status_code == 409
    activate_retired = await _activate(approver, "lifecycle_policy", 1)
    assert activate_retired.status_code == 409

    # New version 2, active, then rollback to 1 creates version 3.
    version_two = await api_client.post(
        "/v1/policies/lifecycle_policy/versions",
        json={"spec": _policy_spec("lifecycle_policy", when="false", action="allow")},
        headers=csrf_headers(api_client),
    )
    assert version_two.status_code == 201, version_two.text
    assert version_two.json()["current_version"] == 2
    activate_two = await _activate(approver, "lifecycle_policy", 2)
    assert activate_two.status_code == 200

    rollback_source_active = await approver.post(
        "/v1/policies/lifecycle_policy/rollback",
        json={"version": 2},
        headers=csrf_headers(approver),
    )
    assert rollback_source_active.status_code == 409

    rollback = await approver.post(
        "/v1/policies/lifecycle_policy/rollback",
        json={"version": 1},
        headers=csrf_headers(approver),
    )
    assert rollback.status_code == 200, rollback.text
    rollback_body = rollback.json()
    assert rollback_body["current_version"] == 3
    assert rollback_body["active_version"] == 3
    statuses = {v["version"]: v["status"] for v in rollback_body["versions"]}
    assert statuses == {1: "retired", 2: "retired", 3: "active"}
    version_three = rollback_body["versions"][2]
    assert version_three["spec"]["when"] == 'decision.type == "refund" && decision.amount_usd > 500'
    assert version_three["created_by"] == author["user"]["id"]
    assert version_three["activated_by"] == approver_id

    # Rollback authored from A's version still cannot be activated by A.
    draft_rollback_blocked = await api_client.post(
        "/v1/policies/lifecycle_policy/rollback",
        json={"version": 2},
        headers=csrf_headers(api_client),
    )
    assert draft_rollback_blocked.status_code == 403

    # Governance ledger records activation, retirement and rollback transitions.
    envelopes = _governance_envelopes(db_conn, org_id)
    assert verify_event_chain(envelopes) == []
    gov_events = [(envelope["event_type"], envelope["payload_inline"]) for envelope in envelopes]
    activated = [payload for kind, payload in gov_events if kind == "policy.activated"]
    assert len(activated) == 3
    assert activated[0]["version"] == 1 and activated[0]["previous_version"] is None
    assert activated[1]["version"] == 2 and activated[1]["previous_version"] is None
    assert activated[2]["version"] == 3
    assert activated[2]["rollback_of"] == 1
    assert activated[2]["previous_version"] == 2
    retired = [payload for kind, payload in gov_events if kind == "policy.retired"]
    assert len(retired) == 1 and retired[0]["version"] == 1

    # Activated versions are immutable at the database layer.
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        db_conn.execute(
            "UPDATE policy_versions SET spec = '{}'::jsonb WHERE org_id = %s AND policy_id = %s",
            (org_id, "lifecycle_policy"),
        )
    db_conn.rollback()
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        db_conn.execute(
            "DELETE FROM policy_versions WHERE org_id = %s AND policy_id = %s",
            (org_id, "lifecycle_policy"),
        )
    db_conn.rollback()
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        db_conn.execute(
            "UPDATE policies SET id = 'renamed_policy' WHERE org_id = %s AND id = %s",
            (org_id, "lifecycle_policy"),
        )
    db_conn.rollback()


async def test_policy_evaluate_records_ledger_and_projection(
    api_client: httpx.AsyncClient, client_factory: ClientFactory, db_conn: Any
) -> None:
    author = await register_user(api_client)
    org_id = author["org"]["id"]
    approver = client_factory()
    await _second_member(approver, db_conn, org_id, role="admin")
    project_id = str(
        db_conn.execute(
            "SELECT id FROM projects WHERE org_id = %s ORDER BY created_at LIMIT 1", (org_id,)
        ).fetchone()[0]
    )
    db_conn.commit()
    await _active_policy(
        api_client,
        approver,
        db_conn,
        _policy_spec("refund_deny"),
    )

    eval_key = await create_api_key(api_client, ["policy:evaluate"], name="evaluate key")
    eval_client = client_factory()
    eval_client.headers["Authorization"] = f"Bearer {eval_key['key']}"

    response = await eval_client.post(
        "/v1/policies/evaluate",
        json={
            "context": _context(),
            "project_id": project_id,
            "decision_id": "dec_test_123",
        },
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["evaluation_id"].startswith("pev_")
    assert body["action"] == "deny"
    assert body["audit_recorded"] is True
    assert body["elapsed_ms"] >= 0
    assert len(body["results"]) == 1
    result = body["results"][0]
    assert result["policy_id"] == "refund_deny"
    assert result["version"] == 1
    assert result["action"] == "deny"
    assert result["matched"] is True
    assert result["reasons"] == ["policy_matched"]

    low_value = await eval_client.post(
        "/v1/policies/evaluate",
        json={"context": _context(decision={"type": "refund", "amount_usd": 50.0})},
    )
    assert low_value.status_code == 200, low_value.text
    assert low_value.json()["action"] == "allow"
    assert low_value.json()["audit_recorded"] is True
    assert low_value.json()["results"][0]["matched"] is False

    with db_conn.cursor() as cur:
        cur.execute(
            """
            SELECT id, org_id, project_id, decision_id, policy_version_id, action,
                   result, latency_ms, ledger_event_id
            FROM policy_evaluations WHERE id = %s AND org_id = %s
            """,
            (body["evaluation_id"], org_id),
        )
        row = cur.fetchone()
        assert row is not None
    stored = {
        "id": row[0],
        "org_id": row[1],
        "project_id": row[2],
        "decision_id": row[3],
        "policy_version_id": row[4],
        "action": row[5],
        "result": row[6],
        "latency_ms": row[7],
        "ledger_event_id": row[8],
    }
    assert stored["action"] == "deny"
    assert stored["decision_id"] == "dec_test_123"
    assert stored["project_id"] == uuid.UUID(project_id)
    assert stored["policy_version_id"] is not None
    assert stored["result"]["matched_policy_ids"] == ["refund_deny"]
    assert stored["ledger_event_id"].startswith("evt_")

    envelopes = _governance_envelopes(db_conn, org_id)
    assert verify_event_chain(envelopes) == []
    evaluated = [envelope for envelope in envelopes if envelope["event_type"] == "policy.evaluated"]
    assert len(evaluated) == 2
    first_eval = evaluated[0]
    assert first_eval["event_id"] == stored["ledger_event_id"]
    assert first_eval["payload_inline"]["evaluation_id"] == body["evaluation_id"]
    assert first_eval["payload_inline"]["action"] == "deny"
    assert first_eval["payload_inline"]["decision_id"] == "dec_test_123"
    assert first_eval["payload_inline"]["context_hash"].startswith("sha256:")
    assert first_eval["actor"]["type"] == "api_key"
    assert first_eval["actor"]["id"] == eval_key["id"]

    # Policy evaluations are append-only projections.
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        db_conn.execute(
            "UPDATE policy_evaluations SET action = 'allow' WHERE id = %s",
            (body["evaluation_id"],),
        )
    db_conn.rollback()

    # Prometheus histogram records observations.
    assert REGISTRY.get_sample_value("vl_policy_evaluation_duration_seconds_count") >= 2


async def test_policy_evaluate_auth_scopes_validation_and_project_scope(
    api_client: httpx.AsyncClient, client_factory: ClientFactory, db_conn: Any
) -> None:
    author = await register_user(api_client)
    org_id = author["org"]["id"]
    approver = client_factory()
    await _second_member(approver, db_conn, org_id, role="admin")
    project_id = str(
        db_conn.execute(
            "SELECT id FROM projects WHERE org_id = %s ORDER BY created_at LIMIT 1", (org_id,)
        ).fetchone()[0]
    )
    db_conn.commit()

    # Project-scoped policy applies only when the effective project matches.
    await _active_policy(
        api_client,
        approver,
        db_conn,
        _policy_spec("project_scoped_deny"),
        project_id=project_id,
    )

    # Sessions cannot call the hot path even with owner role.
    session_eval = await api_client.post(
        "/v1/policies/evaluate",
        json={"context": _context()},
        headers=csrf_headers(api_client),
    )
    assert session_eval.status_code == 403
    assert "API key" in session_eval.json()["detail"]

    # Read-scoped API key cannot evaluate.
    read_key = await create_api_key(api_client, ["read"], name="read key")
    read_client = client_factory()
    read_client.headers["Authorization"] = f"Bearer {read_key['key']}"
    denied = await read_client.post("/v1/policies/evaluate", json={"context": _context()})
    assert denied.status_code == 403
    assert "policy:evaluate" in denied.json()["detail"]

    # Admin scope implies policy:evaluate.
    admin_key = await create_api_key(api_client, ["admin"], name="admin key")
    admin_client = client_factory()
    admin_client.headers["Authorization"] = f"Bearer {admin_key['key']}"
    admin_eval = await admin_client.post(
        "/v1/policies/evaluate",
        json={"context": _context(), "project_id": project_id},
    )
    assert admin_eval.status_code == 200, admin_eval.text
    assert admin_eval.json()["action"] == "deny"

    eval_key = await create_api_key(api_client, ["policy:evaluate"], name="unbound eval key")
    eval_client = client_factory()
    eval_client.headers["Authorization"] = f"Bearer {eval_key['key']}"
    without_project = await eval_client.post("/v1/policies/evaluate", json={"context": _context()})
    assert without_project.status_code == 200
    assert without_project.json()["action"] == "allow"

    # A project-bound key forces its project and rejects a conflicting request.
    bound = await api_client.post(
        "/v1/api-keys",
        json={
            "name": "bound eval key",
            "scopes": ["policy:evaluate"],
            "project_id": project_id,
        },
        headers=csrf_headers(api_client),
    )
    assert bound.status_code == 201, bound.text
    bound_client = client_factory()
    bound_client.headers["Authorization"] = f"Bearer {bound.json()['key']}"
    bound_eval = await bound_client.post("/v1/policies/evaluate", json={"context": _context()})
    assert bound_eval.status_code == 200
    assert bound_eval.json()["action"] == "deny"
    conflict = await bound_client.post(
        "/v1/policies/evaluate",
        json={"context": _context(), "project_id": str(uuid.uuid4())},
    )
    assert conflict.status_code == 422
    assert conflict.json()["code"] == "validation_failed"

    unknown_project = await eval_client.post(
        "/v1/policies/evaluate",
        json={"context": _context(), "project_id": str(uuid.uuid4())},
    )
    assert unknown_project.status_code == 404

    bad_context = await eval_client.post(
        "/v1/policies/evaluate",
        json={"context": {**_context(), "extra": True}},
    )
    assert bad_context.status_code == 422
    assert bad_context.json()["code"] == "validation_failed"

    bad_decision = await eval_client.post(
        "/v1/policies/evaluate",
        json={"context": _context(), "decision_id": ""},
    )
    assert bad_decision.status_code == 422


async def test_policy_evaluation_is_tenant_isolated(
    api_client: httpx.AsyncClient,
    client_factory: ClientFactory,
    db_conn: Any,
    api_settings: Any,
) -> None:
    first = await register_user(api_client)
    first_org = first["org"]["id"]
    approver = client_factory()
    await _second_member(approver, db_conn, first_org, role="admin")
    await _active_policy(
        api_client,
        approver,
        db_conn,
        _policy_spec("tenant_one_policy"),
    )

    other = client_factory()
    second = await register_user(other)
    second_org = second["org"]["id"]
    not_found = await other.get("/v1/policies/tenant_one_policy")
    assert not_found.status_code == 404
    other_list = await other.get("/v1/policies")
    assert other_list.status_code == 200
    assert other_list.json()["items"] == []

    key = await create_api_key(other, ["policy:evaluate"], name="other eval key")
    other_key = client_factory()
    other_key.headers["Authorization"] = f"Bearer {key['key']}"
    evaluated = await other_key.post("/v1/policies/evaluate", json={"context": _context()})
    assert evaluated.status_code == 200
    assert evaluated.json()["action"] == "allow"
    assert evaluated.json()["results"] == []

    # Forced RLS: a tenant connection cannot see or write another org's policies.
    async with tenant_connection(api_settings, org_id=uuid.UUID(second_org)) as conn:
        visible = await fetchall(conn, "SELECT id FROM policies WHERE org_id = %s", (first_org,))
        assert visible == []
        filtered = await fetchone(
            conn, "SELECT count(*) AS n FROM policies WHERE org_id = %s", (first_org,)
        )
        assert filtered is not None and filtered["n"] == 0
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        async with tenant_connection(api_settings, org_id=uuid.UUID(second_org)) as conn:
            await execute(
                conn,
                "INSERT INTO policies (org_id, id, name) VALUES (%s, %s, %s)",
                (first_org, "cross_tenant_write", "bad"),
            )


async def test_policy_cache_invalidation_via_notify_and_local_route(
    api_settings: Any, db_conn: Any
) -> None:
    # One app and two cookie jars so activation runs in the same process/cache.
    app = create_app(api_settings)
    cache: PolicyCache = app.state.policy_cache
    async with make_client(app) as author_client, make_client(app) as approver_client:
        author = await register_user(author_client)
        org_id = uuid.UUID(author["org"]["id"])
        await _second_member(approver_client, db_conn, author["org"]["id"], role="admin")
        await _active_policy(
            author_client,
            approver_client,
            db_conn,
            _policy_spec("cache_policy", when="true", action="deny"),
        )
        # Activation routes invalidate this process's cache; warm it again.
        warmed = await cache.get_or_load(api_settings, org_id, None)
        assert warmed.engine.evaluate(_context()).action == "deny"
        assert cache.peek(org_id, None) is not None

        # A second process-like cache listens for NOTIFY and warms its own entry.
        observer = PolicyCache()
        observer_warm = await observer.get_or_load(api_settings, org_id, None)
        assert observer_warm.engine.evaluate(_context()).action == "deny"
        listener = asyncio.create_task(
            run_policy_listener(api_settings, observer, reconnect_delay=0.05)
        )
        try:
            # Allow LISTEN registration before emitting the change.
            await asyncio.sleep(0.15)
            version_two = await author_client.post(
                "/v1/policies/cache_policy/versions",
                json={"spec": _policy_spec("cache_policy", when="false", action="allow")},
                headers=csrf_headers(author_client),
            )
            assert version_two.status_code == 201, version_two.text
            activated = await _activate(approver_client, "cache_policy", 2)
            assert activated.status_code == 200, activated.text

            # Same-process route invalidation happened immediately.
            assert cache.peek(org_id, None) is None
            local_reloaded = await cache.get_or_load(api_settings, org_id, None)
            assert local_reloaded.engine.evaluate(_context()).action == "allow"

            # The NOTIFY listener invalidated the observer cache.
            for _ in range(100):
                if observer.peek(org_id, None) is None:
                    break
                await asyncio.sleep(0.02)
            assert observer.peek(org_id, None) is None
            reloaded = await observer.get_or_load(api_settings, org_id, None)
            assert reloaded.engine.evaluate(_context()).action == "allow"
        finally:
            listener.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await listener

    # Notification helper edge cases: valid org id clears only that org; garbage clears all.
    local = PolicyCache()
    local.set(org_id, None, reloaded)
    local.set(uuid.uuid4(), None, reloaded)
    apply_policy_notification(local, str(org_id))
    assert local.peek(org_id, None) is None
    assert len(local) == 1
    apply_policy_notification(local, "not-a-uuid")
    assert len(local) == 0
    local.set(org_id, None, reloaded)
    apply_policy_notification(local, None)
    assert len(local) == 0


@pytest.mark.parametrize(("fail_mode", "expected_action"), [("closed", "deny"), ("open", "allow")])
async def test_policy_evaluate_ledger_unavailable_respects_fail_mode(
    api_client: httpx.AsyncClient,
    client_factory: ClientFactory,
    db_conn: Any,
    monkeypatch: pytest.MonkeyPatch,
    fail_mode: str,
    expected_action: str,
) -> None:
    author = await register_user(api_client)
    org_id = author["org"]["id"]
    approver = client_factory()
    await _second_member(approver, db_conn, org_id, role="admin")
    policy_id = f"runtime_error_{fail_mode}"
    await _active_policy(
        api_client,
        approver,
        db_conn,
        _policy_spec(policy_id, when="1 / 0 == 1", fail_mode=fail_mode),
    )
    key = await create_api_key(api_client, ["policy:evaluate"], name="fail key")
    eval_client = client_factory()
    eval_client.headers["Authorization"] = f"Bearer {key['key']}"

    # Warm the in-process cache while the DB is healthy.
    warm = await eval_client.post("/v1/policies/evaluate", json={"context": _context()})
    assert warm.status_code == 200, warm.text
    assert warm.json()["action"] == expected_action
    assert warm.json()["audit_recorded"] is True
    warm_result = warm.json()["results"][0]
    assert warm_result["matched"] is False
    assert warm_result["reasons"] == [f"fail_{fail_mode}: cel_evaluation_error"]
    assert warm_result["error"]

    before_failures = REGISTRY.get_sample_value("vl_policy_evaluation_audit_failures_total") or 0.0
    events_before = len(_governance_envelopes(db_conn, org_id))

    async def broken_ledger(*args: Any, **kwargs: Any) -> Any:
        raise psycopg.OperationalError("ledger unavailable")

    monkeypatch.setattr("veritas_api.policy.evaluate.advisory_lock", broken_ledger)
    failed_audit = await eval_client.post("/v1/policies/evaluate", json={"context": _context()})
    assert failed_audit.status_code == 200, failed_audit.text
    body = failed_audit.json()
    assert body["action"] == expected_action
    assert body["audit_recorded"] is False
    assert body["results"][0]["reasons"] == [f"fail_{fail_mode}: cel_evaluation_error"]
    after_failures = REGISTRY.get_sample_value("vl_policy_evaluation_audit_failures_total") or 0.0
    assert after_failures == before_failures + 1
    assert len(_governance_envelopes(db_conn, org_id)) == events_before


async def test_policy_evaluate_cold_cache_store_failure_returns_503(
    api_client: httpx.AsyncClient,
    client_factory: ClientFactory,
    db_conn: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    author = await register_user(api_client)
    org_id = author["org"]["id"]
    approver = client_factory()
    await _second_member(approver, db_conn, org_id, role="admin")
    await _active_policy(api_client, approver, db_conn, _policy_spec("cold_cache_policy"))
    key = await create_api_key(api_client, ["policy:evaluate"], name="cold cache key")
    eval_client = client_factory()
    eval_client.headers["Authorization"] = f"Bearer {key['key']}"

    events_before = len(_governance_envelopes(db_conn, org_id))

    async def broken_store(*args: Any, **kwargs: Any) -> Any:
        raise psycopg.OperationalError("policy store unavailable")

    monkeypatch.setattr("veritas_api.policy.cache.load_active_policies", broken_store)
    unavailable = await eval_client.post("/v1/policies/evaluate", json={"context": _context()})
    assert unavailable.status_code == 503, unavailable.text
    assert unavailable.json()["code"] == "provider_unavailable"
    assert len(_governance_envelopes(db_conn, org_id)) == events_before
    with db_conn.cursor() as cur:
        cur.execute("SELECT count(*) FROM policy_evaluations WHERE org_id = %s", (org_id,))
        row = cur.fetchone()
        assert row is not None and row[0] == 0
    db_conn.commit()

    monkeypatch.undo()
    recovered = await eval_client.post("/v1/policies/evaluate", json={"context": _context()})
    assert recovered.status_code == 200, recovered.text
    assert recovered.json()["action"] == "deny"
    assert recovered.json()["audit_recorded"] is True
    assert len(_governance_envelopes(db_conn, org_id)) == events_before + 1


async def test_policy_evaluate_p99_latency_microbenchmark(
    api_client: httpx.AsyncClient, client_factory: ClientFactory, db_conn: Any
) -> None:
    author = await register_user(api_client)
    org_id = author["org"]["id"]
    approver = client_factory()
    await _second_member(approver, db_conn, org_id, role="admin")
    await _active_policy(
        api_client,
        approver,
        db_conn,
        _policy_spec("latency_policy", when='decision.type == "refund"'),
    )
    key = await create_api_key(api_client, ["policy:evaluate"], name="bench key")
    eval_client = client_factory()
    eval_client.headers["Authorization"] = f"Bearer {key['key']}"
    payload = {"context": _context()}
    # Warm the cache and auth/key path.
    warm = await eval_client.post("/v1/policies/evaluate", json=payload)
    assert warm.status_code == 200, warm.text

    samples: list[float] = []
    for _ in range(200):
        started = time.perf_counter()
        response = await eval_client.post("/v1/policies/evaluate", json=payload)
        elapsed = time.perf_counter() - started
        assert response.status_code == 200, response.text
        assert response.json()["action"] == "deny"
        samples.append(elapsed)
    samples.sort()
    # Nearest-rank p99: for 200 samples this tolerates at most two outliers.
    rank = math.ceil(0.99 * len(samples))
    p99 = samples[max(rank - 1, 0)]
    # The product target is 50 ms. Shared CI runners are noisy and run under
    # coverage instrumentation, so CI guards against gross regressions only.
    budget_ms = 200.0 if os.environ.get("CI") else 50.0
    assert p99 < budget_ms / 1000, f"evaluate p99 {p99 * 1000:.1f}ms exceeds {budget_ms}ms"
