"""Onboarding state, first decision event, covering checkpoint and completion."""

from __future__ import annotations

import uuid

import httpx

from .helpers import (
    create_api_key,
    csrf_headers,
    ingest,
    ingest_body,
    register_user,
)


async def test_onboarding_tracks_first_decision_checkpoint_and_completion(
    api_client: httpx.AsyncClient, db_conn
) -> None:  # type: ignore[no-untyped-def]
    user = await register_user(api_client, org_name="Onboard Co")
    initial = await api_client.get("/v1/onboarding")
    assert initial.status_code == 200, initial.text
    state = initial.json()
    assert state["completed"] is False
    assert state["completed_at"] is None
    assert state["org_name"].startswith("Onboard Co")
    assert state["project_name"] == "Default"
    assert state["project_slug"] == "default"
    assert state["first_event"] is None
    assert state["checkpoint"] is None

    key = await create_api_key(api_client, ["ingest"], name="onboarding ingest")
    agent = f"onboard-{uuid.uuid4().hex[:8]}"
    summary = "Onboarding decision: claim denied by policy."
    ingested = await ingest(api_client, key["key"], ingest_body(agent, decision_summary=summary))
    assert ingested.status_code == 201, ingested.text

    after_ingest = (await api_client.get("/v1/onboarding")).json()
    first = after_ingest["first_event"]
    assert first is not None
    assert first["event_type"] == "decision.recorded"
    assert first["decision_type"] == "claim_denial"
    assert first["outcome"] == "deny"
    assert first["risk"] == "high"
    assert first["summary"] == summary
    assert first["agent_name"] == agent
    assert first["decision_id"].startswith("dec_")
    assert first["event_hash"].startswith("sha256:")
    assert first["prev_hash"].startswith("sha256:")
    assert first["seq"] >= 1
    assert after_ingest["checkpoint"] is None

    exported = await api_client.post(
        "/v1/exports",
        json={"kind": "proof_bundle", "stream_ids": [first["stream_id"]]},
        headers=csrf_headers(api_client),
    )
    assert exported.status_code == 201, exported.text
    assert exported.json()["status"] == "ready"

    after_checkpoint = (await api_client.get("/v1/onboarding")).json()
    checkpoint = after_checkpoint["checkpoint"]
    assert checkpoint is not None
    assert checkpoint["stream_id"] == first["stream_id"]
    assert checkpoint["to_seq"] >= first["seq"]
    assert checkpoint["merkle_root"].startswith("sha256:")
    assert checkpoint["checkpoint_hash"].startswith("sha256:")
    assert checkpoint["algorithm"] in ("ed25519", "ecdsa-p256-sha256")

    proof = await api_client.get("/v1/ledger/proof", params={"event_id": first["event_id"]})
    assert proof.status_code == 200, proof.text
    assert proof.json()["checkpoint"]["checkpoint_hash"] == checkpoint["checkpoint_hash"]

    completed = await api_client.post("/v1/onboarding/complete", headers=csrf_headers(api_client))
    assert completed.status_code == 200, completed.text
    done = completed.json()
    assert done["completed"] is True
    assert done["completed_at"] is not None
    assert done["first_event"]["event_id"] == first["event_id"]

    again = await api_client.post("/v1/onboarding/complete", headers=csrf_headers(api_client))
    assert again.status_code == 200, again.text
    assert again.json()["completed_at"] == done["completed_at"]

    with db_conn.cursor() as cur:
        cur.execute(
            """
            SELECT envelope -> 'payload_inline' ->> 'action'
            FROM ledger_events
            WHERE org_id = %s AND stream_id = 'access'
            ORDER BY seq
            """,
            (uuid.UUID(user["org"]["id"]),),
        )
        actions = [row[0] for row in cur.fetchall()]
    assert actions.count("onboarding.completed") == 1


async def test_onboarding_requires_org_manage_and_is_tenant_scoped(
    api_client: httpx.AsyncClient, client_factory
) -> None:  # type: ignore[no-untyped-def]
    anonymous = client_factory()
    assert (await anonymous.get("/v1/onboarding")).status_code == 401

    first = await register_user(api_client, org_name="First Org")
    read_key = await create_api_key(api_client, ["read"], name="read key")
    reader = client_factory()
    reader.headers["Authorization"] = f"Bearer {read_key['key']}"
    state = await reader.get("/v1/onboarding")
    assert state.status_code == 200, state.text
    assert state.json()["org_name"].startswith("First Org")
    denied = await reader.post(
        "/v1/onboarding/complete", headers={"Origin": "http://127.0.0.1:5173"}
    )
    assert denied.status_code == 403

    outsider = client_factory()
    other = await register_user(outsider, org_name="Second Org")
    assert other["org"]["id"] != first["org"]["id"]
    other_state = (await outsider.get("/v1/onboarding")).json()
    assert other_state["org_name"].startswith("Second Org")
    assert other_state["completed"] is False

    completed = await api_client.post("/v1/onboarding/complete", headers=csrf_headers(api_client))
    assert completed.status_code == 200
    assert (await outsider.get("/v1/onboarding")).json()["completed"] is False
