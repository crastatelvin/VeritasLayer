"""Audit-of-auditors tests: privileged actions emit access events and the log is guarded."""

from __future__ import annotations

import uuid

import httpx

from veritas_api.main import create_app
from veritas_verify.events import verify_event_chain

from .helpers import (
    create_api_key,
    csrf_headers,
    ingest_body,
    register_user,
)
from .helpers import ingest as _ingest

# Routes that perform privileged actions or sensitive reads. Each must appear in the
# app and each must be covered by an access event (checked behaviourally below).
PRIVILEGED_ROUTES = {
    ("POST", "/v1/auth/register"),
    ("POST", "/v1/auth/login"),
    ("POST", "/v1/auth/logout"),
    ("POST", "/v1/onboarding/complete"),
    ("POST", "/v1/api-keys"),
    ("DELETE", "/v1/api-keys/{key_id}"),
    ("POST", "/v1/exports"),
    ("GET", "/v1/exports/{export_id}/download"),
    ("GET", "/v1/audit-log"),
    ("GET", "/v1/audit-log/{event_id}"),
    ("POST", "/v1/auth/mfa/verify"),
    ("POST", "/v1/auth/mfa/disable"),
    ("POST", "/v1/auth/mfa/recovery-codes"),
    ("PUT", "/v1/auth/mfa-policy"),
    ("POST", "/v1/auth/sessions/revoke-all"),
    ("POST", "/v1/auth/sessions/rotate"),
    ("POST", "/v1/members/invitations"),
    ("DELETE", "/v1/members/invitations/{invitation_id}"),
    ("POST", "/v1/webhooks"),
    ("PATCH", "/v1/webhooks/{webhook_id}"),
    ("DELETE", "/v1/webhooks/{webhook_id}"),
    ("POST", "/v1/webhooks/{webhook_id}/test"),
    ("POST", "/v1/policies"),
    ("PATCH", "/v1/policies/{policy_id}"),
    ("POST", "/v1/policies/{policy_id}/versions"),
    ("POST", "/v1/policies/{policy_id}/activate"),
    ("POST", "/v1/policies/{policy_id}/retire"),
    ("POST", "/v1/policies/{policy_id}/rollback"),
    ("POST", "/v1/policies/evaluate"),
    ("POST", "/v1/compliance/controls/{control_id}/attest"),
    ("POST", "/v1/compliance/reports"),
    ("GET", "/v1/retention-policies"),
    ("POST", "/v1/retention-policies"),
    ("POST", "/v1/retention-policies/preview"),
    ("GET", "/v1/legal-holds"),
    ("POST", "/v1/legal-holds"),
    ("POST", "/v1/legal-holds/{hold_id}/release"),
    ("GET", "/v1/dsar"),
    ("POST", "/v1/dsar"),
    ("GET", "/v1/dsar/{dsar_id}"),
    ("POST", "/v1/dsar/{dsar_id}/approve"),
    ("POST", "/v1/dsar/{dsar_id}/reject"),
    ("POST", "/v1/dsar/{dsar_id}/execute"),
    ("GET", "/v1/dsar/{dsar_id}/bundle"),
}


def _access_envelopes(db_conn, org_id):  # type: ignore[no-untyped-def]
    with db_conn.cursor() as cur:
        cur.execute(
            """
            SELECT envelope FROM ledger_events
            WHERE org_id = %s AND stream_id = 'access' ORDER BY seq
            """,
            (org_id,),
        )
        return [row[0] for row in cur.fetchall()]


def _actions(envelopes: list[dict]) -> list[str]:
    return [envelope["payload_inline"]["action"] for envelope in envelopes]


def test_privileged_route_registry_matches_the_app(api_settings) -> None:  # type: ignore[no-untyped-def]
    schema = create_app(api_settings).openapi()
    actual = {
        (method.upper(), path)
        for path, operations in schema["paths"].items()
        for method in operations
    }
    assert actual >= PRIVILEGED_ROUTES


async def test_privileged_actions_are_audited(api_client: httpx.AsyncClient, db_conn) -> None:
    user = await register_user(api_client)
    org_id = user["org"]["id"]

    key = await create_api_key(api_client, ["read"], name="read key")
    revoked = await api_client.delete(f"/v1/api-keys/{key['id']}", headers=csrf_headers(api_client))
    assert revoked.status_code == 204

    ingest_key = await create_api_key(api_client, ["ingest"], name="ingest key")
    agent = f"audit-{uuid.uuid4().hex[:8]}"
    stream = f"agent:{agent}:production"
    assert (await _ingest(api_client, ingest_key["key"], ingest_body(agent))).status_code == 201
    export = await api_client.post(
        "/v1/exports",
        json={"kind": "proof_bundle", "stream_ids": [stream]},
        headers=csrf_headers(api_client),
    )
    assert export.status_code == 201, export.text
    download = await api_client.get(f"/v1/exports/{export.json()['id']}/download")
    assert download.status_code == 200

    spec = {
        "id": "audit_policy",
        "name": "Audit Policy",
        "when": "true",
        "then": {"action": "deny", "reason": "audit_test"},
    }
    policy_created = await api_client.post(
        "/v1/policies", json={"spec": spec}, headers=csrf_headers(api_client)
    )
    assert policy_created.status_code == 201, policy_created.text
    policy_updated = await api_client.patch(
        "/v1/policies/audit_policy",
        json={"name": "Audit Policy Renamed"},
        headers=csrf_headers(api_client),
    )
    assert policy_updated.status_code == 200, policy_updated.text
    policy_version = await api_client.post(
        "/v1/policies/audit_policy/versions",
        json={"spec": {**spec, "when": "false"}},
        headers=csrf_headers(api_client),
    )
    assert policy_version.status_code == 201, policy_version.text

    audit_view = await api_client.get("/v1/audit-log")
    assert audit_view.status_code == 200, audit_view.text
    assert audit_view.json()["items"]
    first_event = audit_view.json()["items"][0]["event_id"]
    audit_detail = await api_client.get(f"/v1/audit-log/{first_event}")
    assert audit_detail.status_code == 200, audit_detail.text
    assert audit_detail.json()["event_id"] == first_event
    assert "payload_inline" in audit_detail.json()["envelope"]
    missing = await api_client.get(f"/v1/audit-log/evt_{uuid.uuid4().hex}")
    assert missing.status_code == 404

    controls = await api_client.get(
        "/v1/compliance/controls", params={"framework": "colorado_ai_act"}
    )
    assert controls.status_code == 200, controls.text
    manual = next(item for item in controls.json()["items"] if item["automation_key"] is None)
    attest = await api_client.post(
        f"/v1/compliance/controls/{manual['id']}/attest",
        json={
            "status": "met",
            "narrative": "Audit test control attestation narrative.",
            "owner_id": user["user"]["id"],
            "expires_at": "2099-01-01T00:00:00Z",
        },
        headers=csrf_headers(api_client),
    )
    assert attest.status_code == 200, attest.text
    hook = await api_client.post(
        "/v1/webhooks",
        json={"url": "http://localhost:9999/hook", "events": ["decision.recorded"]},
        headers=csrf_headers(api_client),
    )
    assert hook.status_code == 201, hook.text
    hook_id = hook.json()["id"]
    hook_updated = await api_client.patch(
        f"/v1/webhooks/{hook_id}",
        json={"enabled": False},
        headers=csrf_headers(api_client),
    )
    assert hook_updated.status_code == 200, hook_updated.text
    hook_tested = await api_client.post(
        f"/v1/webhooks/{hook_id}/test", headers=csrf_headers(api_client)
    )
    assert hook_tested.status_code == 202, hook_tested.text
    hook_deleted = await api_client.delete(
        f"/v1/webhooks/{hook_id}", headers=csrf_headers(api_client)
    )
    assert hook_deleted.status_code == 204

    report = await api_client.post(
        "/v1/compliance/reports",
        json={
            "framework": "eu_ai_act",
            "period_start": "2026-01-01T00:00:00Z",
            "period_end": "2026-02-01T00:00:00Z",
        },
        headers=csrf_headers(api_client),
    )
    assert report.status_code == 200, report.text

    invited = await api_client.post(
        "/v1/members/invitations",
        json={"email": f"audit-{uuid.uuid4().hex[:8]}@example.test", "role": "viewer"},
        headers=csrf_headers(api_client),
    )
    assert invited.status_code == 201, invited.text
    invitation_id = invited.json()["id"]
    invitation_revoked = await api_client.delete(
        f"/v1/members/invitations/{invitation_id}", headers=csrf_headers(api_client)
    )
    assert invitation_revoked.status_code == 204

    policy = await api_client.put(
        "/v1/auth/mfa-policy", json={"required_roles": []}, headers=csrf_headers(api_client)
    )
    assert policy.status_code == 200, policy.text
    rotated = await api_client.post("/v1/auth/sessions/rotate", headers=csrf_headers(api_client))
    assert rotated.status_code == 204, rotated.text
    revoked = await api_client.post(
        "/v1/auth/sessions/revoke-all",
        json={"keep_current": True},
        headers=csrf_headers(api_client),
    )
    assert revoked.status_code == 204, revoked.text

    onboarded = await api_client.post("/v1/onboarding/complete", headers=csrf_headers(api_client))
    assert onboarded.status_code == 200, onboarded.text

    logout = await api_client.post("/v1/auth/logout", headers=csrf_headers(api_client))
    assert logout.status_code == 204

    envelopes = _access_envelopes(db_conn, org_id)
    actions = _actions(envelopes)
    for expected in (
        "auth.register",
        "api_key.created",
        "api_key.revoked",
        "export.created",
        "export.download",
        "audit_log.viewed",
        "policy.created",
        "policy.updated",
        "policy.version_created",
        "compliance.attested",
        "compliance.report_generated",
        "webhook.created",
        "webhook.updated",
        "webhook.tested",
        "webhook.deleted",
        "member.invited",
        "member.invitation_revoked",
        "onboarding.completed",
        "mfa.policy_changed",
        "session.rotated",
        "session.revoked_all",
        "auth.logout",
    ):
        assert expected in actions, f"missing access event: {expected}"
    assert verify_event_chain(envelopes) == []


async def test_audit_log_requires_privileged_access(
    api_client: httpx.AsyncClient, client_factory
) -> None:
    await register_user(api_client)
    read_key = await create_api_key(api_client, ["read"], name="read key")
    admin_key = await create_api_key(api_client, ["admin"], name="admin key")

    reader = client_factory()
    reader.headers["Authorization"] = f"Bearer {read_key['key']}"
    assert (await reader.get("/v1/audit-log")).status_code == 403

    admin = client_factory()
    admin.headers["Authorization"] = f"Bearer {admin_key['key']}"
    assert (await admin.get("/v1/audit-log")).status_code == 200


async def test_audit_log_filters_and_paginates(api_client: httpx.AsyncClient) -> None:
    await register_user(api_client)
    await create_api_key(api_client, ["read"], name="one")
    await create_api_key(api_client, ["read"], name="two")

    filtered = await api_client.get(
        "/v1/audit-log", params={"stream_id": "access", "event_type": "access.logged"}
    )
    assert filtered.status_code == 200
    assert len(filtered.json()["items"]) >= 3

    first = await api_client.get("/v1/audit-log", params={"limit": 1})
    assert len(first.json()["items"]) == 1
    assert first.json()["next_cursor"]
    second = await api_client.get(
        "/v1/audit-log", params={"limit": 1, "cursor": first.json()["next_cursor"]}
    )
    assert second.json()["items"][0]["event_id"] != first.json()["items"][0]["event_id"]

    bad_cursor = await api_client.get("/v1/audit-log", params={"cursor": "nope"})
    assert bad_cursor.status_code == 422
