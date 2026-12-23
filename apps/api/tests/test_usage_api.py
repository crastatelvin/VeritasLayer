"""Usage metering and plan limits: exact meters, idempotency and hard caps."""

from __future__ import annotations

import uuid
from typing import Any

import httpx
from psycopg.types.json import Jsonb

from .helpers import create_api_key, csrf_headers, ingest_body, register_user
from .helpers import ingest as _ingest

BATCH_EVENTS = 4  # one trace, two spans and one decision


async def _ingest_key(api_client: httpx.AsyncClient) -> tuple[dict[str, Any], dict[str, Any]]:
    user = await register_user(api_client)
    key = await create_api_key(api_client, ["ingest"], name="usage ingest")
    return user, key


def _override_limits(db_conn: Any, org_id: str, limits: dict[str, int | None]) -> None:
    with db_conn.cursor() as cur:
        cur.execute(
            "UPDATE orgs SET settings = settings || %s::jsonb WHERE id = %s",
            (Jsonb({"usage_overrides": limits}), org_id),
        )
    db_conn.commit()


def _metric(body: dict[str, Any], name: str) -> dict[str, Any]:
    return next(item for item in body["metrics"] if item["metric"] == name)


async def test_usage_matches_receipts_and_is_idempotent(api_client: httpx.AsyncClient) -> None:
    await _ingest_key(api_client)
    ingest_key = await create_api_key(api_client, ["ingest"], name="usage ingest 2")
    agent = f"usage-{uuid.uuid4().hex[:8]}"
    body = ingest_body(agent)
    headers = {"Idempotency-Key": f"usage-{uuid.uuid4().hex}"}
    first = await api_client.post(
        "/v1/ingest",
        json=body,
        headers={**headers, "Authorization": f"Bearer {ingest_key['key']}"},
    )
    assert first.status_code == 201, first.text
    assert len(first.json()["receipts"]) == BATCH_EVENTS

    replay = await api_client.post(
        "/v1/ingest",
        json=body,
        headers={**headers, "Authorization": f"Bearer {ingest_key['key']}"},
    )
    assert replay.status_code == 201, replay.text
    assert replay.headers.get("Idempotent-Replayed") == "true"

    usage = await api_client.get("/v1/usage")
    assert usage.status_code == 200, usage.text
    events = _metric(usage.json(), "events_ingested")
    assert events["quantity"] == BATCH_EVENTS
    assert events["limit"] == 10_000
    assert events["state"] == "ok"
    storage = _metric(usage.json(), "storage_bytes")
    assert storage["quantity"] > 0
    assert _metric(usage.json(), "seats")["quantity"] == 1


async def test_hard_cap_returns_402_and_keeps_acknowledged_data(
    api_client: httpx.AsyncClient, db_conn: Any
) -> None:
    user, key = await _ingest_key(api_client)
    org_id = user["org"]["id"]
    _override_limits(db_conn, org_id, {"events_per_month": BATCH_EVENTS})

    agent = f"cap-{uuid.uuid4().hex[:8]}"
    first = await _ingest(api_client, key["key"], ingest_body(agent))
    assert first.status_code == 201, first.text
    decisions_before = (await api_client.get("/v1/decisions")).json()["items"]
    assert decisions_before

    blocked = await _ingest(api_client, key["key"], ingest_body(agent))
    assert blocked.status_code == 402, blocked.text
    problem = blocked.json()
    assert problem["code"] == "plan_limit_exceeded"
    assert problem["status"] == 402

    # Nothing was dropped: the acknowledged batch is intact and the meter did not move.
    decisions_after = (await api_client.get("/v1/decisions")).json()["items"]
    assert [item["decision_id"] for item in decisions_after] == [
        item["decision_id"] for item in decisions_before
    ]
    usage = (await api_client.get("/v1/usage")).json()
    events = _metric(usage, "events_ingested")
    assert events["quantity"] == BATCH_EVENTS
    assert events["state"] == "exceeded"
    assert usage["warnings"]

    # Raising the limit unblocks ingest again.
    _override_limits(db_conn, org_id, {"events_per_month": BATCH_EVENTS * 2})
    allowed = await _ingest(api_client, key["key"], ingest_body(agent))
    assert allowed.status_code == 201, allowed.text


async def test_soft_cap_sets_warning_header(api_client: httpx.AsyncClient, db_conn: Any) -> None:
    user, key = await _ingest_key(api_client)
    _override_limits(db_conn, user["org"]["id"], {"events_per_month": BATCH_EVENTS + 1})
    response = await _ingest(api_client, key["key"], ingest_body(f"soft-{uuid.uuid4().hex[:8]}"))
    assert response.status_code == 201, response.text
    assert "events_ingested at" in response.headers.get("X-VL-Usage-Warning", "")
    usage = (await api_client.get("/v1/usage")).json()
    assert _metric(usage, "events_ingested")["state"] == "warning"


async def test_plan_endpoint_shows_catalog_and_current_plan(
    api_client: httpx.AsyncClient,
) -> None:
    await register_user(api_client)
    response = await api_client.get("/v1/plan")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["plan"] == "free"
    assert body["plan_name"] == "Free"
    assert body["soft_cap_ratio"] == 0.8
    keys = {plan["key"] for plan in body["plans"]}
    assert keys == {"free", "business", "enterprise"}
    current = next(plan for plan in body["plans"] if plan["current"])
    assert current["key"] == "free"
    assert current["limits"]["events_per_month"] == 10_000
    enterprise = next(plan for plan in body["plans"] if plan["key"] == "enterprise")
    assert enterprise["limits"]["events_per_month"] is None


async def test_usage_is_tenant_scoped(api_client: httpx.AsyncClient, client_factory) -> None:
    user, key = await _ingest_key(api_client)
    assert (await _ingest(api_client, key["key"], ingest_body("tenant-a"))).status_code == 201
    assert (
        _metric((await api_client.get("/v1/usage")).json(), "events_ingested")["quantity"]
        == BATCH_EVENTS
    )

    outsider = client_factory()
    await register_user(outsider)
    usage = (await outsider.get("/v1/usage")).json()
    assert usage["org_id"] != user["org"]["id"]
    assert _metric(usage, "events_ingested")["quantity"] == 0
    assert _metric(usage, "storage_bytes")["quantity"] == 0


async def test_explanations_are_metered(api_client: httpx.AsyncClient) -> None:
    await _ingest_key(api_client)
    key = await create_api_key(api_client, ["ingest"], name="explain meter ingest")
    assert (await _ingest(api_client, key["key"], ingest_body("explain-meter"))).status_code == 201
    decision_id = (await api_client.get("/v1/decisions")).json()["items"][0]["decision_id"]
    explained = await api_client.post(
        f"/v1/decisions/{decision_id}/explain", json={}, headers=csrf_headers(api_client)
    )
    assert explained.status_code == 201, explained.text
    usage = (await api_client.get("/v1/usage")).json()
    assert _metric(usage, "explanations_generated")["quantity"] == 1
