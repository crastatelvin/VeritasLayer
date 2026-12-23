"""Approvals: request/decide, separation of duties, SLA timers, attestations, policy link."""

from __future__ import annotations

import uuid
from functools import partial
from typing import Any

import httpx
import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

from veritas_api.approvals.service import (
    approval_request_handler,
    approval_sla_handler,
    attestation_message,
)
from veritas_api.jobs.worker import Worker
from veritas_verify.events import verify_event_chain

from .helpers import (
    PASSWORD,
    create_api_key,
    csrf_headers,
    ingest,
    ingest_body,
    register_user,
)

ClientFactory = Any

REASON = "Reviewed against policy and approved for release."


async def _second_member(
    other_client: httpx.AsyncClient,
    db_conn: Any,
    org_id: str,
    *,
    role: str = "approver",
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


async def _seed_decision(api_client: httpx.AsyncClient, db_conn: Any, org_id: str) -> str:
    key = await create_api_key(api_client, ["ingest"], name="approval ingest")
    response = await ingest(
        api_client, key["key"], ingest_body(f"approval-agent-{uuid.uuid4().hex[:8]}")
    )
    assert response.status_code == 201, response.text
    with db_conn.cursor() as cur:
        cur.execute("SELECT decision_id FROM decisions WHERE org_id = %s", (org_id,))
        row = cur.fetchone()
    db_conn.commit()
    assert row is not None
    return str(row[0])


async def _create(
    client: httpx.AsyncClient,
    *,
    title: str = "Refund release",
    required_role: str = "approver",
    decision_id: str | None = None,
    required_approvals: int = 1,
    require_separate_requester: bool = True,
    sla_minutes: int = 30,
    escalation_role: str | None = None,
) -> dict[str, Any]:
    body: dict[str, Any] = {
        "title": title,
        "required_role": required_role,
        "required_approvals": required_approvals,
        "require_separate_requester": require_separate_requester,
        "sla_minutes": sla_minutes,
    }
    if decision_id is not None:
        body["decision_id"] = decision_id
    if escalation_role is not None:
        body["escalation_role"] = escalation_role
    response = await client.post("/v1/approvals", json=body, headers=csrf_headers(client))
    assert response.status_code == 201, response.text
    return response.json()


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


def _action_rows(db_conn: Any, approval_id: str) -> list[tuple[Any, ...]]:
    with db_conn.cursor() as cur:
        cur.execute(
            """
            SELECT action, actor_type, actor_id, attestation, attestation_payload,
                   attestation_key_id
            FROM approval_actions WHERE approval_id = %s ORDER BY created_at, id
            """,
            (approval_id,),
        )
        rows = cur.fetchall()
    db_conn.commit()
    return rows


def _verify_attestation(
    db_conn: Any, signature_hex: str, payload: dict[str, Any], key_id: str
) -> None:
    with db_conn.cursor() as cur:
        cur.execute("SELECT public_key FROM signing_keys WHERE id = %s", (key_id,))
        row = cur.fetchone()
    db_conn.commit()
    assert row is not None
    Ed25519PublicKey.from_public_bytes(bytes(row[0])).verify(
        bytes.fromhex(signature_hex), attestation_message(payload)
    )


async def test_approval_request_decide_attestation_and_decision_status(
    api_client: httpx.AsyncClient, client_factory: ClientFactory, db_conn: Any
) -> None:
    owner = await register_user(api_client)
    org_id = owner["org"]["id"]
    approver_client = client_factory()
    approver = await _second_member(approver_client, db_conn, org_id)
    decision_id = await _seed_decision(api_client, db_conn, org_id)

    created = await _create(api_client, decision_id=decision_id)
    approval_id = created["id"]
    assert created["status"] == "pending"
    assert created["requester_id"] == owner["user"]["id"]
    assert [action["action"] for action in created["actions"]] == ["requested"]

    with db_conn.cursor() as cur:
        cur.execute("SELECT status FROM decisions WHERE decision_id = %s", (decision_id,))
        assert cur.fetchone()[0] == "pending_review"
    db_conn.commit()

    decided = await approver_client.post(
        f"/v1/approvals/{approval_id}/decide",
        json={"decision": "approve", "reason": REASON},
        headers=csrf_headers(approver_client),
    )
    assert decided.status_code == 200, decided.text
    body = decided.json()
    assert body["status"] == "approved"
    assert body["approval_count"] == 1
    assert body["decided_by"] == approver["user"]["id"]
    assert [action["action"] for action in body["actions"]] == ["requested", "approved"]

    with db_conn.cursor() as cur:
        cur.execute("SELECT status FROM decisions WHERE decision_id = %s", (decision_id,))
        assert cur.fetchone()[0] == "approved"
    db_conn.commit()

    by_decision = await api_client.get("/v1/approvals", params={"decision_id": decision_id})
    assert [item["id"] for item in by_decision.json()["items"]] == [approval_id]

    approved_row = _action_rows(db_conn, approval_id)[1]
    assert approved_row[0] == "approved"
    assert approved_row[1] == "user"
    _verify_attestation(db_conn, approved_row[3], approved_row[4], str(approved_row[5]))

    envelopes = _governance_envelopes(db_conn, org_id)
    assert verify_event_chain(envelopes) == []
    event_types = [envelope["event_type"] for envelope in envelopes]
    assert event_types.count("approval.requested") == 1
    assert event_types.count("approval.decided") == 1


async def test_approval_separation_of_duties_roles_and_double_decide(
    api_client: httpx.AsyncClient, client_factory: ClientFactory, db_conn: Any
) -> None:
    owner = await register_user(api_client)
    org_id = owner["org"]["id"]
    created = await _create(api_client, required_approvals=2)
    approval_id = created["id"]

    # The requester cannot decide even as Owner, and a viewer lacks the role.
    self_decide = await api_client.post(
        f"/v1/approvals/{approval_id}/decide",
        json={"decision": "approve", "reason": REASON},
        headers=csrf_headers(api_client),
    )
    assert self_decide.status_code == 403
    assert "separation of duties" in self_decide.json()["detail"]

    viewer_client = client_factory()
    await _second_member(viewer_client, db_conn, org_id, role="viewer")
    wrong_role = await viewer_client.post(
        f"/v1/approvals/{approval_id}/decide",
        json={"decision": "approve", "reason": REASON},
        headers=csrf_headers(viewer_client),
    )
    assert wrong_role.status_code == 403
    assert "approval:decide" in wrong_role.json()["detail"]

    # An API key is never a human approver.
    write_key = await create_api_key(api_client, ["write"], name="approval key")
    key_client = client_factory()
    key_client.headers["Authorization"] = f"Bearer {write_key['key']}"
    key_decide = await key_client.post(
        f"/v1/approvals/{approval_id}/decide",
        json={"decision": "approve", "reason": REASON},
    )
    assert key_decide.status_code == 403
    assert "approval:decide" in key_decide.json()["detail"]

    first_client = client_factory()
    await _second_member(first_client, db_conn, org_id)
    first = await first_client.post(
        f"/v1/approvals/{approval_id}/decide",
        json={"decision": "approve", "reason": REASON},
        headers=csrf_headers(first_client),
    )
    assert first.status_code == 200, first.text
    assert first.json()["status"] == "pending"
    assert first.json()["approval_count"] == 1
    repeat = await first_client.post(
        f"/v1/approvals/{approval_id}/decide",
        json={"decision": "approve", "reason": REASON},
        headers=csrf_headers(first_client),
    )
    assert repeat.status_code == 409

    second_client = client_factory()
    await _second_member(second_client, db_conn, org_id)
    second = await second_client.post(
        f"/v1/approvals/{approval_id}/decide",
        json={"decision": "approve", "reason": REASON},
        headers=csrf_headers(second_client),
    )
    assert second.status_code == 200, second.text
    assert second.json()["status"] == "approved"
    assert second.json()["approval_count"] == 2

    after_final = await second_client.post(
        f"/v1/approvals/{approval_id}/decide",
        json={"decision": "deny", "reason": REASON},
        headers=csrf_headers(second_client),
    )
    assert after_final.status_code == 409
    assert "already approved" in after_final.json()["detail"]

    # Separation can be opted out explicitly (mirrors not_same_as: null in a policy).
    self_review = await _create(api_client, title="Self review", require_separate_requester=False)
    self_reviewed = await api_client.post(
        f"/v1/approvals/{self_review['id']}/decide",
        json={"decision": "approve", "reason": REASON},
        headers=csrf_headers(api_client),
    )
    assert self_reviewed.status_code == 200, self_reviewed.text
    assert self_reviewed.json()["status"] == "approved"

    # Cancelling is limited to the requester (or Owner/Admin) and pending requests.
    pending = await _create(api_client, title="Cancel me")
    cancelled = await api_client.post(
        f"/v1/approvals/{pending['id']}/cancel",
        json={"reason": "Duplicate request, withdrawing."},
        headers=csrf_headers(api_client),
    )
    assert cancelled.status_code == 200, cancelled.text
    assert cancelled.json()["status"] == "cancelled"
    cancel_again = await api_client.post(
        f"/v1/approvals/{pending['id']}/cancel",
        json={"reason": "Duplicate request, withdrawing."},
        headers=csrf_headers(api_client),
    )
    assert cancel_again.status_code == 409


async def test_approval_sla_escalation_and_timeout_denies(
    api_client: httpx.AsyncClient, db_conn: Any, api_settings: Any
) -> None:
    owner = await register_user(api_client)
    org_id = owner["org"]["id"]
    decision_id = await _seed_decision(api_client, db_conn, org_id)
    created = await _create(
        api_client,
        decision_id=decision_id,
        sla_minutes=1,
        escalation_role="senior_approver",
    )
    approval_id = created["id"]

    with db_conn.cursor() as cur:
        cur.execute(
            """
            SELECT payload, run_at FROM jobs
            WHERE kind = 'approval.sla' AND payload->>'approval_id' = %s
            ORDER BY run_at
            """,
            (approval_id,),
        )
        jobs = cur.fetchall()
    db_conn.commit()
    assert [job[0]["kind"] for job in jobs] == ["escalate", "expire"]
    assert jobs[0][1] < jobs[1][1]

    await approval_sla_handler(
        {"org_id": org_id, "approval_id": approval_id, "kind": "escalate"},
        settings=api_settings,
    )
    escalated = await api_client.get(f"/v1/approvals/{approval_id}")
    assert escalated.status_code == 200
    assert escalated.json()["required_role"] == "senior_approver"
    assert escalated.json()["escalated_at"] is not None
    assert [action["action"] for action in escalated.json()["actions"]] == [
        "requested",
        "escalated",
    ]
    # A duplicate escalation timer is a no-op.
    await approval_sla_handler(
        {"org_id": org_id, "approval_id": approval_id, "kind": "escalate"},
        settings=api_settings,
    )
    assert len((await api_client.get(f"/v1/approvals/{approval_id}")).json()["actions"]) == 2

    await approval_sla_handler(
        {"org_id": org_id, "approval_id": approval_id, "kind": "expire"},
        settings=api_settings,
    )
    expired = await api_client.get(f"/v1/approvals/{approval_id}")
    assert expired.status_code == 200
    body = expired.json()
    assert body["status"] == "expired"
    assert body["on_timeout"] == "deny"
    expired_row = _action_rows(db_conn, approval_id)[-1]
    assert expired_row[0] == "expired"
    assert expired_row[1] == "system"
    assert expired_row[2] == "vl-worker"
    _verify_attestation(db_conn, expired_row[3], expired_row[4], str(expired_row[5]))
    assert expired_row[4]["actor"] == "system:vl-worker"

    with db_conn.cursor() as cur:
        cur.execute("SELECT status FROM decisions WHERE decision_id = %s", (decision_id,))
        assert cur.fetchone()[0] == "denied"
    db_conn.commit()

    envelopes = _governance_envelopes(db_conn, org_id)
    assert verify_event_chain(envelopes) == []
    types = [envelope["event_type"] for envelope in envelopes]
    assert "approval.escalated" in types
    decided = [e for e in envelopes if e["event_type"] == "approval.decided"]
    assert len(decided) == 1
    assert decided[0]["actor"] == {"type": "system", "id": "vl-worker"}
    assert decided[0]["payload_inline"]["decision"] == "expired"

    late = await api_client.post(
        f"/v1/approvals/{approval_id}/decide",
        json={"decision": "approve", "reason": REASON},
        headers=csrf_headers(api_client),
    )
    assert late.status_code == 409


async def test_policy_evaluation_creates_approval_for_decision(
    api_client: httpx.AsyncClient,
    client_factory: ClientFactory,
    db_conn: Any,
    api_settings: Any,
) -> None:
    owner = await register_user(api_client)
    org_id = owner["org"]["id"]
    admin_client = client_factory()
    await _second_member(admin_client, db_conn, org_id, role="admin")
    approver_client = client_factory()
    await _second_member(approver_client, db_conn, org_id)
    decision_id = await _seed_decision(api_client, db_conn, org_id)

    spec = {
        "id": "refund_approval_gate",
        "name": "Refunds need approval",
        "when": 'decision.type == "claim_denial"',
        "then": {
            "action": "require_approval",
            "approvers": {"role": "approver", "min": 1, "not_same_as": "requester"},
            "sla_minutes": 30,
            "on_timeout": "deny",
            "reason": "refund_review",
        },
        "fail_mode": "closed",
    }
    created = await api_client.post(
        "/v1/policies", json={"spec": spec}, headers=csrf_headers(api_client)
    )
    assert created.status_code == 201, created.text
    activated = await admin_client.post(
        "/v1/policies/refund_approval_gate/activate", headers=csrf_headers(admin_client)
    )
    assert activated.status_code == 200, activated.text

    eval_key = await create_api_key(api_client, ["policy:evaluate"], name="approval eval")
    eval_client = client_factory()
    eval_client.headers["Authorization"] = f"Bearer {eval_key['key']}"
    evaluated = await eval_client.post(
        "/v1/policies/evaluate",
        json={
            "decision_id": decision_id,
            "context": {
                "agent": {"name": "refund-agent"},
                "decision": {"type": "claim_denial", "outcome": "deny", "amount_usd": 900},
                "environment": "production",
            },
        },
    )
    assert evaluated.status_code == 200, evaluated.text
    assert evaluated.json()["action"] == "require_approval"

    worker = Worker(
        api_settings,
        {"approval.request": partial(approval_request_handler, settings=api_settings)},
        worker_id="approval-test-worker",
        kinds=("approval.request",),
    )
    assert await worker.run_once() is True

    listed = await api_client.get("/v1/approvals")
    assert listed.status_code == 200, listed.text
    items = listed.json()["items"]
    assert len(items) == 1
    approval = items[0]
    assert approval["policy_id"] == "refund_approval_gate"
    assert approval["decision_id"] == decision_id
    assert approval["required_role"] == "approver"
    assert approval["requester_id"] == owner["user"]["id"]
    assert approval["status"] == "pending"

    with db_conn.cursor() as cur:
        cur.execute("SELECT status FROM decisions WHERE decision_id = %s", (decision_id,))
        assert cur.fetchone()[0] == "pending_review"
    db_conn.commit()

    decided = await approver_client.post(
        f"/v1/approvals/{approval['id']}/decide",
        json={"decision": "approve", "reason": REASON},
        headers=csrf_headers(approver_client),
    )
    assert decided.status_code == 200, decided.text
    assert decided.json()["status"] == "approved"
    with db_conn.cursor() as cur:
        cur.execute("SELECT status FROM decisions WHERE decision_id = %s", (decision_id,))
        assert cur.fetchone()[0] == "approved"
    db_conn.commit()

    envelopes = _governance_envelopes(db_conn, org_id)
    assert verify_event_chain(envelopes) == []
    types = [envelope["event_type"] for envelope in envelopes]
    assert "policy.evaluated" in types
    assert "approval.requested" in types
    assert "approval.decided" in types


async def test_approvals_are_tenant_isolated_and_paginate(
    api_client: httpx.AsyncClient, client_factory: ClientFactory
) -> None:
    await register_user(api_client)
    first = await _create(api_client, title="First approval")
    second = await _create(api_client, title="Second approval")

    page = await api_client.get("/v1/approvals", params={"limit": 1})
    assert page.status_code == 200
    assert len(page.json()["items"]) == 1
    assert page.json()["next_cursor"]
    next_page = await api_client.get(
        "/v1/approvals", params={"limit": 1, "cursor": page.json()["next_cursor"]}
    )
    assert next_page.json()["items"][0]["id"] != page.json()["items"][0]["id"]
    filtered = await api_client.get("/v1/approvals", params={"status": "pending"})
    assert {item["id"] for item in filtered.json()["items"]} >= {first["id"], second["id"]}

    other = client_factory()
    await register_user(other)
    cross = await other.get(f"/v1/approvals/{first['id']}")
    assert cross.status_code == 404
    other_list = await other.get("/v1/approvals")
    assert other_list.json()["items"] == []

    unknown_decision = await api_client.post(
        "/v1/approvals",
        json={"title": "Nope", "required_role": "approver", "decision_id": "dec_missing"},
        headers=csrf_headers(api_client),
    )
    assert unknown_decision.status_code == 404


@pytest.mark.parametrize("bad_reason", ["", "too short"])
async def test_approval_reason_is_required(api_client: httpx.AsyncClient, bad_reason: str) -> None:
    await register_user(api_client)
    created = await _create(api_client)
    response = await api_client.post(
        f"/v1/approvals/{created['id']}/decide",
        json={"decision": "approve", "reason": bad_reason},
        headers=csrf_headers(api_client),
    )
    assert response.status_code == 422
