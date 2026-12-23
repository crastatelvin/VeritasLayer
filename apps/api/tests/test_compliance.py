"""Compliance center API: seeded controls, recompute, attestations, reports and RBAC."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

import httpx
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

from veritas_api.compliance.service import ATTESTATION_DOMAIN
from veritas_verify.canonical import canonicalize, format_hash, sha256_bytes
from veritas_verify.events import verify_event_chain

from .helpers import (
    PASSWORD,
    create_api_key,
    csrf_headers,
    ingest,
    ingest_body,
    iso_z,
    register_user,
)

DISCLAIMER = "not a legal compliance determination"


def _envelopes(db_conn: Any, org_id: str, stream_id: str) -> list[dict[str, Any]]:
    with db_conn.cursor() as cur:
        cur.execute(
            """
            SELECT envelope FROM ledger_events
            WHERE org_id = %s AND stream_id = %s ORDER BY seq
            """,
            (org_id, stream_id),
        )
        return [row[0] for row in cur.fetchall()]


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


async def _controls(
    client: httpx.AsyncClient,
    *,
    framework: str | None = None,
    period_start: str | None = None,
    period_end: str | None = None,
) -> dict[str, Any]:
    params: dict[str, str] = {}
    if framework is not None:
        params["framework"] = framework
    if period_start is not None:
        params["period_start"] = period_start
    if period_end is not None:
        params["period_end"] = period_end
    response = await client.get("/v1/compliance/controls", params=params)
    assert response.status_code == 200, response.text
    return response.json()


async def test_seeded_frameworks_and_controls_render_with_status_and_evidence(
    api_client: httpx.AsyncClient, db_conn: Any
) -> None:
    user = await register_user(api_client)
    org_id = user["org"]["id"]
    key = await create_api_key(api_client, ["ingest"], name="compliance seed")
    ingested = await ingest(api_client, key["key"], ingest_body("compliance-render"))
    assert ingested.status_code == 201

    frameworks = await api_client.get("/v1/frameworks")
    assert frameworks.status_code == 200, frameworks.text
    items = frameworks.json()["items"]
    assert [item["key"] for item in items] == [
        "eu_ai_act",
        "nist_ai_rmf",
        "iso_iec_42001",
        "soc2_subset",
        "colorado_ai_act",
    ]
    assert all(item["control_count"] > 0 for item in items)
    assert all(item["version"] and item["authority"] for item in items)

    body = await _controls(api_client, framework="eu_ai_act")
    assert body["framework"]["key"] == "eu_ai_act"
    assert body["period_start"].endswith("Z")
    assert body["period_end"].endswith("Z")
    assert body["computed_at"].endswith("Z")
    controls = body["items"]
    assert len(controls) == 6
    assert body["summary"]["total"] == 6

    art12 = next(item for item in controls if item["ref"] == "Art. 12")
    assert art12["automation_key"] == "logging_chain"
    assert art12["status"] == "met"
    assert art12["status_source"] == "automation"
    assert art12["automation"]["status"] == "met"
    assert art12["automation"]["counts"]["high_risk_agents"] >= 1
    assert art12["automation"]["references"]
    assert art12["evidence_count"] >= 1
    assert art12["freshness"] is not None and art12["freshness"].endswith("Z")

    art19 = next(item for item in controls if item["ref"] == "Art. 19, 26(6)")
    assert art19["status"] == "gap"
    assert art19["automation"]["status"] == "gap"
    assert art19["attestation"] is None

    manual = await _controls(api_client, framework="colorado_ai_act")
    manual_control = next(item for item in manual["items"] if item["automation_key"] is None)
    assert manual_control["status"] == "gap"
    assert manual_control["status_source"] == "none"
    assert manual_control["automation"] is None
    assert manual_control["evidence_expectations"]

    all_controls = await _controls(api_client)
    assert all_controls["framework"] is None
    assert len(all_controls["items"]) == 25

    # Every assessment writes a control_evidence snapshot for the requested period.
    period_start = datetime.fromisoformat(body["period_start"].replace("Z", "+00:00"))
    period_end = datetime.fromisoformat(body["period_end"].replace("Z", "+00:00"))
    with db_conn.cursor() as cur:
        cur.execute(
            """
            SELECT count(*), array_agg(status)
            FROM control_evidence
            WHERE org_id = %s AND period_start = %s AND period_end = %s
            """,
            (org_id, period_start, period_end),
        )
        count, statuses = cur.fetchone()  # type: ignore[misc]
    assert count == 6 + 5 + 5 + 5 + 4
    assert "met" in statuses and "gap" in statuses

    assert (
        await api_client.get("/v1/compliance/controls", params={"framework": "nope"})
    ).status_code == 404
    bad_period = await api_client.get(
        "/v1/compliance/controls",
        params={"period_start": iso_z(10), "period_end": iso_z(-10)},
    )
    assert bad_period.status_code == 422


async def test_attestation_signs_ledger_and_stale_expiry_reverts(
    api_client: httpx.AsyncClient, db_conn: Any
) -> None:
    user = await register_user(api_client)
    org_id = user["org"]["id"]
    body = await _controls(api_client, framework="colorado_ai_act")
    control = next(item for item in body["items"] if item["automation_key"] is None)
    assert control["status"] == "gap"
    control_id = control["id"]

    owner_id = user["user"]["id"]
    narrative = "Impact assessment reviewed and approved by the compliance owner."
    expires_at = iso_z(3600)
    attested = await api_client.post(
        f"/v1/compliance/controls/{control_id}/attest",
        json={
            "status": "met",
            "narrative": narrative,
            "owner_id": owner_id,
            "expires_at": expires_at,
        },
        headers=csrf_headers(api_client),
    )
    assert attested.status_code == 200, attested.text
    result = attested.json()
    assert result["status"] == "met"
    assert result["status_source"] == "attestation"
    assert result["owner_id"] == owner_id
    assert result["attestation"]["expired"] is False
    assert result["attestation"]["narrative"] == narrative
    assert result["attestation"]["narrative_hash"].startswith("sha256:")
    assert result["attestation"]["ledger_event_id"]
    assert result["attestation"]["expires_at"].endswith("Z")

    signature = bytes.fromhex(result["attestation"]["signature"])
    signed_payload = result["attestation"]["signed_payload"]
    assert signed_payload["ref"] == control["ref"]
    assert signed_payload["narrative_hash"] == result["attestation"]["narrative_hash"]
    with db_conn.cursor() as cur:
        cur.execute(
            "SELECT public_key FROM signing_keys WHERE id = %s AND org_id = %s",
            (result["attestation"]["signing_key_id"], org_id),
        )
        key_row = cur.fetchone()
    assert key_row is not None
    Ed25519PublicKey.from_public_bytes(key_row[0]).verify(
        signature, ATTESTATION_DOMAIN + canonicalize(signed_payload)
    )

    governance = _envelopes(db_conn, org_id, "governance")
    assert verify_event_chain(governance) == []
    att_event = next(e for e in governance if e["event_type"] == "compliance.attested")
    assert att_event["payload_inline"]["control_id"] == control_id
    assert att_event["payload_inline"]["narrative_hash"] == result["attestation"]["narrative_hash"]
    assert "narrative" not in att_event["payload_inline"]
    access = _envelopes(db_conn, org_id, "access")
    assert verify_event_chain(access) == []
    assert "compliance.attested" in [
        e["payload_inline"]["action"] for e in access if e["event_type"] == "access.logged"
    ]

    refreshed = await _controls(api_client, framework="colorado_ai_act")
    refreshed_control = next(item for item in refreshed["items"] if item["id"] == control_id)
    assert refreshed_control["status"] == "met"
    assert refreshed["summary"]["attested"] == 1

    # Simulate expiry: the next read reverts the control to gap and reports it as stale.
    with db_conn.cursor() as cur:
        cur.execute(
            """
            UPDATE control_evidence
            SET expires_at = now() - interval '1 hour'
            WHERE org_id = %s AND control_id = %s AND attestation IS NOT NULL
            """,
            (org_id, control_id),
        )
    db_conn.commit()

    stale = await _controls(api_client, framework="colorado_ai_act")
    stale_control = next(item for item in stale["items"] if item["id"] == control_id)
    assert stale_control["status"] == "gap"
    assert stale_control["status_source"] == "none"
    assert stale_control["attestation"]["expired"] is True
    assert stale["summary"]["attested"] == 0
    assert stale["summary"]["stale_attestations"] == 1

    # Invalid attestations are rejected before any ledger write.
    short_narrative = await api_client.post(
        f"/v1/compliance/controls/{control_id}/attest",
        json={
            "narrative": "too short",
            "owner_id": owner_id,
            "expires_at": iso_z(3600),
        },
        headers=csrf_headers(api_client),
    )
    assert short_narrative.status_code == 422
    past_expiry = await api_client.post(
        f"/v1/compliance/controls/{control_id}/attest",
        json={
            "narrative": "Reviewed and approved but expiry is already in the past.",
            "owner_id": owner_id,
            "expires_at": iso_z(-3600),
        },
        headers=csrf_headers(api_client),
    )
    assert past_expiry.status_code == 422
    unknown_owner = await api_client.post(
        f"/v1/compliance/controls/{control_id}/attest",
        json={
            "narrative": "Reviewed and approved with a non-member owner reference.",
            "owner_id": str(uuid.uuid4()),
            "expires_at": iso_z(3600),
        },
        headers=csrf_headers(api_client),
    )
    assert unknown_owner.status_code == 422
    unknown_control = await api_client.post(
        f"/v1/compliance/controls/{uuid.uuid4()}/attest",
        json={
            "narrative": "Reviewed and approved for a control that does not exist.",
            "owner_id": owner_id,
            "expires_at": iso_z(3600),
        },
        headers=csrf_headers(api_client),
    )
    assert unknown_control.status_code == 404


async def test_period_recompute_report_and_ledger_events(
    api_client: httpx.AsyncClient, db_conn: Any
) -> None:
    user = await register_user(api_client)
    org_id = user["org"]["id"]
    key = await create_api_key(api_client, ["ingest"], name="period ingest")
    assert (
        await ingest(api_client, key["key"], ingest_body("period-recompute"))
    ).status_code == 201

    now_start = iso_z(-3600)
    now_end = iso_z(3600)
    recent = await _controls(
        api_client,
        framework="eu_ai_act",
        period_start=now_start,
        period_end=now_end,
    )
    art12_recent = next(item for item in recent["items"] if item["ref"] == "Art. 12")
    assert art12_recent["status"] == "met"

    old = await _controls(
        api_client,
        framework="eu_ai_act",
        period_start="2020-01-01T00:00:00Z",
        period_end="2020-02-01T00:00:00Z",
    )
    art12_old = next(item for item in old["items"] if item["ref"] == "Art. 12")
    assert art12_old["status"] == "gap"
    assert art12_old["automation"]["counts"]["decisions"] == 0
    assert old["summary"]["gap"] > recent["summary"]["gap"]

    # Both periods persisted independently for the same control.
    with db_conn.cursor() as cur:
        cur.execute(
            """
            SELECT status FROM control_evidence
            WHERE org_id = %s AND control_id = %s
            ORDER BY period_start
            """,
            (org_id, art12_recent["id"]),
        )
        assert [row[0] for row in cur.fetchall()] == ["gap", "met"]

    report_response = await api_client.post(
        "/v1/compliance/reports",
        json={
            "framework": "eu_ai_act",
            "period_start": now_start,
            "period_end": now_end,
        },
        headers=csrf_headers(api_client),
    )
    assert report_response.status_code == 200, report_response.text
    report = report_response.json()
    assert report["id"].startswith("rpt_")
    assert report["framework"]["key"] == "eu_ai_act"
    assert report["summary"]["total"] == len(report["controls"]) == 6
    assert len(report["gaps"]) == report["summary"]["gap"] + report["summary"]["partial"]
    assert all(gap["status"] != "met" for gap in report["gaps"])
    assert DISCLAIMER in report["disclaimer"]
    assert report["report_hash"].startswith("sha256:")
    assert report["generated_at"].endswith("Z")

    core = {
        key: value for key, value in report.items() if key not in ("report_hash", "ledger_event_id")
    }
    expected_hash = format_hash(sha256_bytes(canonicalize(core)))
    assert report["report_hash"] == expected_hash

    governance = _envelopes(db_conn, org_id, "governance")
    assert verify_event_chain(governance) == []
    report_event = next(e for e in governance if e["event_type"] == "compliance.report_generated")
    assert report_event["payload_inline"]["report_hash"] == report["report_hash"]
    assert report_event["event_id"] == report["ledger_event_id"]
    access = _envelopes(db_conn, org_id, "access")
    assert verify_event_chain(access) == []
    assert "compliance.report_generated" in [
        e["payload_inline"]["action"] for e in access if e["event_type"] == "access.logged"
    ]

    unknown = await api_client.post(
        "/v1/compliance/reports",
        json={
            "framework": "missing_framework",
            "period_start": now_start,
            "period_end": now_end,
        },
        headers=csrf_headers(api_client),
    )
    assert unknown.status_code == 404
    bad_period = await api_client.post(
        "/v1/compliance/reports",
        json={
            "framework": "eu_ai_act",
            "period_start": now_end,
            "period_end": now_start,
        },
        headers=csrf_headers(api_client),
    )
    assert bad_period.status_code == 422


async def test_attestation_permissions_roles_and_tenant_isolation(
    api_client: httpx.AsyncClient,
    client_factory: Any,
    api_settings: Any,
    db_conn: Any,
) -> None:
    owner = await register_user(api_client)
    org_id = owner["org"]["id"]
    body = await _controls(api_client, framework="colorado_ai_act")
    control = next(item for item in body["items"] if item["automation_key"] is None)
    control_id = control["id"]
    payload = {
        "status": "met",
        "narrative": "Reviewed and attested by an authorized human reviewer.",
        "owner_id": owner["user"]["id"],
        "expires_at": iso_z(3600),
    }
    report_payload = {
        "framework": "colorado_ai_act",
        "period_start": iso_z(-3600),
        "period_end": iso_z(3600),
    }

    viewer_client = client_factory()
    await _second_member(viewer_client, db_conn, org_id, role="viewer")
    assert (await viewer_client.get("/v1/compliance/controls")).status_code == 200
    assert (
        await viewer_client.post(
            f"/v1/compliance/controls/{control_id}/attest",
            json=payload,
            headers=csrf_headers(viewer_client),
        )
    ).status_code == 403
    assert (
        await viewer_client.post(
            "/v1/compliance/reports", json=report_payload, headers=csrf_headers(viewer_client)
        )
    ).status_code == 403

    officer_client = client_factory()
    await _second_member(officer_client, db_conn, org_id, role="compliance_officer")
    assert (
        await officer_client.post(
            f"/v1/compliance/controls/{control_id}/attest",
            json=payload,
            headers=csrf_headers(officer_client),
        )
    ).status_code == 403

    auditor_client = client_factory()
    auditor = await _second_member(auditor_client, db_conn, org_id, role="auditor")
    auditor_payload = {**payload, "owner_id": auditor["user"]["id"]}
    auditor_attest = await auditor_client.post(
        f"/v1/compliance/controls/{control_id}/attest",
        json=auditor_payload,
        headers=csrf_headers(auditor_client),
    )
    assert auditor_attest.status_code == 200, auditor_attest.text
    assert (
        await auditor_client.post(
            "/v1/compliance/reports", json=report_payload, headers=csrf_headers(auditor_client)
        )
    ).status_code == 200

    admin_key = await create_api_key(api_client, ["admin"], name="admin key")
    key_client = client_factory()
    key_client.headers["Authorization"] = f"Bearer {admin_key['key']}"
    assert (
        await key_client.post(
            f"/v1/compliance/controls/{control_id}/attest",
            json=payload,
            headers={"Origin": "http://127.0.0.1:5173"},
        )
    ).status_code == 403
    assert (await key_client.post("/v1/compliance/reports", json=report_payload)).status_code == 200

    # Another org sees the global catalog but never this org's attestation or evidence.
    other_client = client_factory()
    other = await register_user(other_client)
    other_org_id = other["org"]["id"]
    other_body = await _controls(other_client, framework="colorado_ai_act")
    other_control = next(item for item in other_body["items"] if item["id"] == control_id)
    assert other_control["status"] == "gap"
    assert other_control["attestation"] is None
    assert other_body["summary"]["attested"] == 0

    from veritas_api.db import fetchone, tenant_connection

    async with tenant_connection(api_settings, org_id=other_org_id) as conn:
        leaked = await fetchone(
            conn,
            "SELECT count(*) AS count FROM control_evidence WHERE org_id = %s",
            (org_id,),
        )
    assert leaked is not None and int(leaked["count"]) == 0
