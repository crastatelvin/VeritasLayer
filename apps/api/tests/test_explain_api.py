"""Integration tests for evidence packs and template explanations."""

from __future__ import annotations

import uuid
from pathlib import Path

import httpx

from veritas_api.crypto import LocalKeyProvider
from veritas_api.db import tenant_connection
from veritas_api.explain.evidence import build_evidence_pack
from veritas_api.explain.service import EXPLAIN_BUILD
from veritas_api.jobs.handlers import default_handlers
from veritas_api.jobs.queue import enqueue
from veritas_api.jobs.worker import Worker
from veritas_api.storage import LocalFSStore

from .helpers import (
    create_api_key,
    csrf_headers,
    register_user,
)
from .helpers import ingest as _ingest
from .helpers import ingest_auth as _ingest_auth
from .helpers import ingest_body as _ingest_body


async def _decision_id(db_conn, org_id: str) -> str:  # type: ignore[no-untyped-def]
    with db_conn.cursor() as cur:
        cur.execute(
            "SELECT decision_id FROM decisions WHERE org_id = %s ORDER BY occurred_at LIMIT 1",
            (org_id,),
        )
        return cur.fetchone()[0]


async def _explain(client: httpx.AsyncClient, decision_id: str, *, force: bool = False):  # type: ignore[no-untyped-def]
    return await client.post(
        f"/v1/decisions/{decision_id}/explain",
        json={"force": force},
        headers=csrf_headers(client),
    )


async def test_template_explanation_with_zero_keys(api_client: httpx.AsyncClient, db_conn) -> None:
    user, key = await _ingest_auth(api_client)
    await _ingest(api_client, key["key"], _ingest_body(f"explain-{uuid.uuid4().hex[:8]}"))
    decision_id = await _decision_id(db_conn, user["org"]["id"])

    response = await _explain(api_client, decision_id)
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["generation_mode"] == "template"
    assert body["provider"] == "none"
    assert body["status"] == "current"
    assert body["artifact_hash"].startswith("sha256:")
    assert body["output"]["abstain"] is False
    steps = body["output"]["reasoning_steps"]
    assert steps
    assert all(step["evidence_refs"] for step in steps)
    assert body["verification"]["citation_coverage"] == 1.0
    assert body["verification"]["entailment_checked"] is False

    listed = await api_client.get(f"/v1/decisions/{decision_id}/explanations")
    assert listed.status_code == 200
    assert [item["id"] for item in listed.json()["items"]] == [body["id"]]

    detail = await api_client.get(f"/v1/explanations/{body['id']}")
    assert detail.status_code == 200
    assert detail.json()["output"] == body["output"]

    with db_conn.cursor() as cur:
        cur.execute(
            """
            SELECT envelope FROM ledger_events
            WHERE org_id = %s AND stream_id = 'governance' AND event_type = 'explanation.generated'
            ORDER BY seq DESC LIMIT 1
            """,
            (user["org"]["id"],),
        )
        envelope = cur.fetchone()[0]
    assert envelope["payload_inline"]["artifact_hash"] == body["artifact_hash"]
    assert envelope["payload_inline"]["generation_mode"] == "template"
    assert "summary" not in envelope["payload_inline"]  # prose never enters the ledger


async def test_evidence_pack_is_deterministic_and_cited(
    api_client: httpx.AsyncClient, api_settings, db_conn
) -> None:
    user, key = await _ingest_auth(api_client)
    await _ingest(api_client, key["key"], _ingest_body(f"pack-{uuid.uuid4().hex[:8]}"))
    org_id = user["org"]["id"]
    decision_id = await _decision_id(db_conn, org_id)

    provider = LocalKeyProvider(Path(api_settings.data_dir) / "keys")
    store = LocalFSStore(Path(api_settings.data_dir) / "objects")
    async with tenant_connection(api_settings, org_id=uuid.UUID(org_id)) as conn:
        first = await build_evidence_pack(
            conn, uuid.UUID(org_id), decision_id, key_provider=provider, object_store=store
        )
        second = await build_evidence_pack(
            conn, uuid.UUID(org_id), decision_id, key_provider=provider, object_store=store
        )

    assert first.pack_hash == second.pack_hash
    assert [item.id for item in first.items] == [item.id for item in second.items]
    assert all(item.id.startswith("ev_") and len(item.id) == 15 for item in first.items)
    types = {item.type for item in first.items}
    assert {"decision", "agent", "project", "trace", "span", "evidence", "ledger_event"} <= types
    assert any(item.redacted for item in first.items)  # the evidence payload had PII redacted

    explanation = (await _explain(api_client, decision_id)).json()
    cited = {
        ref for step in explanation["output"]["reasoning_steps"] for ref in step["evidence_refs"]
    }
    assert cited <= first.item_ids()


async def test_regeneration_supersedes_and_caches(api_client: httpx.AsyncClient, db_conn) -> None:
    user, key = await _ingest_auth(api_client)
    await _ingest(api_client, key["key"], _ingest_body(f"regen-{uuid.uuid4().hex[:8]}"))
    decision_id = await _decision_id(db_conn, user["org"]["id"])

    first = (await _explain(api_client, decision_id)).json()
    cached = (await _explain(api_client, decision_id)).json()
    assert cached["id"] == first["id"]

    regenerated = (await _explain(api_client, decision_id, force=True)).json()
    assert regenerated["id"] != first["id"]
    assert regenerated["artifact_hash"] == first["artifact_hash"]  # deterministic content
    assert regenerated["evidence_pack_hash"] == first["evidence_pack_hash"]

    listed = (await api_client.get(f"/v1/decisions/{decision_id}/explanations")).json()["items"]
    statuses = {item["id"]: item["status"] for item in listed}
    assert statuses[first["id"]] == "superseded"
    assert statuses[regenerated["id"]] == "current"


async def test_template_abstains_without_content(api_client: httpx.AsyncClient, db_conn) -> None:
    user = await register_user(api_client)
    key = await create_api_key(api_client, ["ingest"], name="ingest")
    minimal = {
        "agent": {"name": f"minimal-{uuid.uuid4().hex[:8]}", "version": "1.0.0"},
        "decisions": [{"decision_type": "minimal"}],
    }
    assert (await _ingest(api_client, key["key"], minimal)).status_code == 201
    decision_id = await _decision_id(db_conn, user["org"]["id"])

    body = (await _explain(api_client, decision_id)).json()
    assert body["generation_mode"] == "abstained"
    assert body["output"]["abstain"] is True
    assert body["output"]["missing_evidence"]
    assert body["verification"]["citation_coverage"] == 1.0


async def test_explain_is_tenant_isolated(
    api_client: httpx.AsyncClient, client_factory, db_conn
) -> None:
    user, key = await _ingest_auth(api_client)
    await _ingest(api_client, key["key"], _ingest_body(f"iso-{uuid.uuid4().hex[:8]}"))
    decision_id = await _decision_id(db_conn, user["org"]["id"])

    other = client_factory()
    await register_user(other)
    assert (await _explain(other, decision_id)).status_code == 404
    assert (await other.get(f"/v1/decisions/{decision_id}/explanations")).json()["items"] == []


async def test_explain_requires_scope(
    api_client: httpx.AsyncClient, client_factory, db_conn
) -> None:
    user, key = await _ingest_auth(api_client)
    await _ingest(api_client, key["key"], _ingest_body(f"scope-{uuid.uuid4().hex[:8]}"))
    decision_id = await _decision_id(db_conn, user["org"]["id"])

    read_key = await create_api_key(api_client, ["read"], name="read")
    read_client = client_factory()
    read_client.headers["Authorization"] = f"Bearer {read_key['key']}"
    assert (
        await read_client.post(f"/v1/decisions/{decision_id}/explain", json={})
    ).status_code == 403
    assert (await read_client.get(f"/v1/decisions/{decision_id}/explanations")).status_code == 200

    write_key = await create_api_key(api_client, ["write"], name="write")
    write_client = client_factory()
    write_client.headers["Authorization"] = f"Bearer {write_key['key']}"
    assert (
        await write_client.post(f"/v1/decisions/{decision_id}/explain", json={})
    ).status_code == 201

    anonymous = client_factory()
    assert (
        await anonymous.post(f"/v1/decisions/{decision_id}/explain", json={})
    ).status_code == 401


async def test_explain_unknown_decision_is_404(api_client: httpx.AsyncClient) -> None:
    await register_user(api_client)
    response = await _explain(api_client, f"dec_{uuid.uuid4().hex}")
    assert response.status_code == 404


async def test_explain_job_builds_explanation(
    api_client: httpx.AsyncClient, api_settings, db_conn
) -> None:
    user, key = await _ingest_auth(api_client)
    await _ingest(api_client, key["key"], _ingest_body(f"job-{uuid.uuid4().hex[:8]}"))
    org_id = user["org"]["id"]
    decision_id = await _decision_id(db_conn, org_id)

    async with tenant_connection(api_settings, org_id=uuid.UUID(org_id)) as conn:
        await enqueue(conn, EXPLAIN_BUILD, {"org_id": org_id, "decision_id": decision_id})

    worker = Worker(
        api_settings,
        default_handlers(api_settings),
        worker_id="explain-test-worker",
        kinds=(EXPLAIN_BUILD,),
    )
    assert await worker.run_once() is True
    listed = (await api_client.get(f"/v1/decisions/{decision_id}/explanations")).json()["items"]
    assert len(listed) == 1
    assert listed[0]["generation_mode"] == "template"
