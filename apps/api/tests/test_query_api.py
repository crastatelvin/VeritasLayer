"""Integration tests for the ledger and decision read APIs."""

from __future__ import annotations

import json
import uuid
from pathlib import Path

import httpx

from veritas_api.ledger.checkpoints import checkpoint_stream
from veritas_api.storage import LocalFSStore
from veritas_verify.canonical import parse_hash
from veritas_verify.merkle import verify_consistency_proof, verify_inclusion_proof

from .helpers import (
    create_api_key,
    register_user,
)
from .helpers import ingest as _ingest
from .helpers import ingest_body as _ingest_body


def _store(api_settings):  # type: ignore[no-untyped-def]
    return LocalFSStore(Path(api_settings.data_dir) / "objects")


async def _setup(client: httpx.AsyncClient) -> tuple[dict, dict, str]:
    """Register a user, create an ingest key and ingest one batch. Returns (user, key, agent)."""
    user = await register_user(client)
    key = await create_api_key(client, ["ingest"], name="ingest key")
    agent = f"query-{uuid.uuid4().hex[:8]}"
    response = await _ingest(client, key["key"], _ingest_body(agent))
    assert response.status_code == 201, response.text
    return user, key, agent


async def _checkpoint(api_settings, org_id: str, agent: str):  # type: ignore[no-untyped-def]
    return await checkpoint_stream(
        api_settings,
        uuid.UUID(org_id),
        f"agent:{agent}:production",
        object_store=_store(api_settings),
    )


async def test_events_paginate_stably_under_inserts(
    api_client: httpx.AsyncClient, api_settings
) -> None:
    user, key, agent = await _setup(api_client)
    stream = f"agent:{agent}:production"
    first_page = await api_client.get("/v1/ledger/events", params={"limit": 2, "stream_id": stream})
    assert first_page.status_code == 200, first_page.text
    body = first_page.json()
    assert len(body["items"]) == 2
    assert body["next_cursor"]

    # Insert more events between pages.
    assert (await _ingest(api_client, key["key"], _ingest_body(agent))).status_code == 201

    seen: list[int] = [item["global_seq"] for item in body["items"]]
    cursor = body["next_cursor"]
    while cursor:
        page = await api_client.get(
            "/v1/ledger/events", params={"limit": 2, "cursor": cursor, "stream_id": stream}
        )
        assert page.status_code == 200, page.text
        data = page.json()
        seen.extend(item["global_seq"] for item in data["items"])
        cursor = data["next_cursor"]

    assert seen == sorted(set(seen)), "no duplicates and no gaps while inserting concurrently"
    assert len(seen) == 8
    assert {item["stream_id"] for item in body["items"]} == {f"agent:{agent}:production"}
    assert user["org"]["id"]


async def test_event_detail_and_cross_tenant_404(
    api_client: httpx.AsyncClient, client_factory
) -> None:
    _user, _key, agent = await _setup(api_client)
    events = (
        await api_client.get("/v1/ledger/events", params={"stream_id": f"agent:{agent}:production"})
    ).json()["items"]
    event_id = events[0]["event_id"]

    detail = await api_client.get(f"/v1/ledger/events/{event_id}")
    assert detail.status_code == 200, detail.text
    payload = detail.json()
    assert payload["event_id"] == event_id
    assert payload["event_hash"].startswith("sha256:")
    assert payload["envelope"]["stream_id"] == f"agent:{agent}:production"

    other = client_factory()
    await register_user(other)
    cross = await other.get(f"/v1/ledger/events/{event_id}")
    assert cross.status_code == 404
    missing = await api_client.get("/v1/ledger/events/evt_does-not-exist")
    assert missing.status_code == 404


async def test_streams_checkpoints_and_keys(api_client: httpx.AsyncClient, api_settings) -> None:
    user, _key, agent = await _setup(api_client)
    stream = f"agent:{agent}:production"

    streams_before = (await api_client.get("/v1/ledger/streams")).json()["items"]
    row = next(item for item in streams_before if item["stream_id"] == stream)
    assert (row["event_count"], row["head_seq"], row["checkpointed_seq"]) == (4, 4, 0)

    await _checkpoint(api_settings, user["org"]["id"], agent)

    streams_after = (await api_client.get("/v1/ledger/streams")).json()["items"]
    row = next(item for item in streams_after if item["stream_id"] == stream)
    assert row["checkpointed_seq"] == 4

    checkpoints = (await api_client.get("/v1/ledger/checkpoints")).json()["items"]
    checkpoint = next(item for item in checkpoints if item["stream_id"] == stream)
    assert (checkpoint["from_seq"], checkpoint["to_seq"], checkpoint["event_count"]) == (0, 4, 4)
    assert checkpoint["merkle_root"].startswith("sha256:")

    keys = (await api_client.get("/v1/ledger/keys")).json()["items"]
    assert len(keys) == 1
    assert keys[0]["fingerprint"].startswith("sha256:")
    assert keys[0]["status"] == "active"


async def test_inclusion_proof_verifies(api_client: httpx.AsyncClient, api_settings) -> None:
    user, _key, agent = await _setup(api_client)
    await _checkpoint(api_settings, user["org"]["id"], agent)

    events = (
        await api_client.get("/v1/ledger/events", params={"stream_id": f"agent:{agent}:production"})
    ).json()["items"]
    target = (await api_client.get(f"/v1/ledger/events/{events[2]['event_id']}")).json()
    proof = await api_client.get("/v1/ledger/proof", params={"event_id": target["event_id"]})
    assert proof.status_code == 200, proof.text
    body = proof.json()
    assert body["mode"] == "inclusion"
    assert body["event_hash"] == target["event_hash"]
    assert body["index"] == 2
    assert body["tree_size"] == 4
    assert (
        verify_inclusion_proof(
            parse_hash(body["event_hash"]),
            body["index"],
            body["tree_size"],
            [parse_hash(node) for node in body["audit_path"]],
            parse_hash(body["merkle_root"]),
        )
        is True
    )


async def test_inclusion_proof_requires_checkpoint(
    api_client: httpx.AsyncClient,
) -> None:
    _user, _key, _agent = await _setup(api_client)
    event_id = (await api_client.get("/v1/ledger/events")).json()["items"][0]["event_id"]
    response = await api_client.get("/v1/ledger/proof", params={"event_id": event_id})
    assert response.status_code == 404


async def test_consistency_proof_verifies(api_client: httpx.AsyncClient, api_settings) -> None:
    user, key, agent = await _setup(api_client)
    first = await _checkpoint(api_settings, user["org"]["id"], agent)
    assert first is not None
    assert (await _ingest(api_client, key["key"], _ingest_body(agent))).status_code == 201
    second = await _checkpoint(api_settings, user["org"]["id"], agent)
    assert second is not None

    response = await api_client.get(
        "/v1/ledger/proof",
        params={
            "stream_id": f"agent:{agent}:production",
            "first_to_seq": 4,
            "second_to_seq": 8,
        },
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["mode"] == "consistency"
    assert (
        verify_consistency_proof(
            body["first_to_seq"],
            body["second_to_seq"],
            parse_hash(body["first_root"]),
            parse_hash(body["second_root"]),
            [parse_hash(node) for node in body["consistency_path"]],
        )
        is True
    )


async def test_proof_requires_exactly_one_mode(api_client: httpx.AsyncClient) -> None:
    await register_user(api_client)
    response = await api_client.get("/v1/ledger/proof")
    assert response.status_code == 422


async def test_decisions_list_detail_and_trace(api_client: httpx.AsyncClient, db_conn) -> None:
    user, key, agent = await _setup(api_client)
    assert (await _ingest(api_client, key["key"], _ingest_body(agent))).status_code == 201

    decisions = (await api_client.get("/v1/decisions")).json()
    assert len(decisions["items"]) == 2
    assert decisions["next_cursor"] is None

    high = (await api_client.get("/v1/decisions", params={"risk": "high"})).json()["items"]
    assert len(high) == 2
    low = (await api_client.get("/v1/decisions", params={"risk": "low"})).json()["items"]
    assert low == []

    with db_conn.cursor() as cur:
        cur.execute(
            """
            SELECT decision_id, trace_id FROM decisions
            WHERE org_id = %s ORDER BY occurred_at LIMIT 1
            """,
            (user["org"]["id"],),
        )
        decision_id, trace_id = cur.fetchone()

    detail_response = await api_client.get(f"/v1/decisions/{decision_id}")
    assert detail_response.status_code == 200, detail_response.text
    detail = detail_response.json()
    assert detail["decision_id"] == decision_id
    assert len(detail["evidence"]) == 1
    assert detail["subject_ref_hash"] and "customer:9f2c" not in json.dumps(detail)
    assert len(detail["subject_ref_hash"]) == 64

    trace_response = await api_client.get(f"/v1/decisions/{decision_id}/trace")
    assert trace_response.status_code == 200, trace_response.text
    trace = trace_response.json()
    assert trace["trace_id"] == trace_id
    assert len(trace["spans"]) == 2
    assert len(trace["events"]) >= 3

    cross = await api_client.get(f"/v1/decisions/{uuid.uuid4().hex}")
    assert cross.status_code == 404


async def test_decisions_pagination(api_client: httpx.AsyncClient, db_conn) -> None:
    _user, key, agent = await _setup(api_client)
    await _ingest(api_client, key["key"], _ingest_body(agent))

    first = (await api_client.get("/v1/decisions", params={"limit": 1})).json()
    assert len(first["items"]) == 1 and first["next_cursor"]
    second = (
        await api_client.get("/v1/decisions", params={"limit": 1, "cursor": first["next_cursor"]})
    ).json()
    assert len(second["items"]) == 1 and second["next_cursor"] is None
    assert first["items"][0]["decision_id"] != second["items"][0]["decision_id"]


async def test_read_requires_scope(api_client: httpx.AsyncClient, client_factory) -> None:
    await register_user(api_client)
    read_key = await create_api_key(api_client, ["read"], name="read key")
    ingest_key = await create_api_key(api_client, ["ingest"], name="ingest key")

    reader = client_factory()
    reader.headers["Authorization"] = f"Bearer {read_key['key']}"
    assert (await reader.get("/v1/decisions")).status_code == 200

    ingester = client_factory()
    ingester.headers["Authorization"] = f"Bearer {ingest_key['key']}"
    assert (await ingester.get("/v1/decisions")).status_code == 403

    api_client.cookies.clear()
    assert (await api_client.get("/v1/decisions")).status_code == 401


async def test_bad_cursor_is_422(api_client: httpx.AsyncClient) -> None:
    await register_user(api_client)
    for path in ("/v1/ledger/events", "/v1/decisions", "/v1/ledger/checkpoints"):
        response = await api_client.get(path, params={"cursor": "not-a-cursor"})
        assert response.status_code == 422, path
        assert response.json()["code"] == "validation_failed"


async def test_project_bound_key_is_scoped(
    api_client: httpx.AsyncClient, client_factory, db_conn
) -> None:
    user = await register_user(api_client)
    with db_conn.cursor() as cur:
        cur.execute("SELECT id FROM projects WHERE org_id = %s", (user["org"]["id"],))
        project_id = cur.fetchone()[0]
    bound = await api_client.post(
        "/v1/api-keys",
        json={"name": "project key", "scopes": ["read"], "project_id": str(project_id)},
        headers={
            "X-VL-CSRF": api_client.cookies["vl_csrf"],
            "Origin": "http://127.0.0.1:5173",
        },
    )
    assert bound.status_code == 201, bound.text

    scoped = client_factory()
    scoped.headers["Authorization"] = f"Bearer {bound.json()['key']}"
    assert (await scoped.get("/v1/decisions")).status_code == 200
    conflict = await scoped.get("/v1/decisions", params={"project_id": str(uuid.uuid4())})
    assert conflict.status_code == 422
