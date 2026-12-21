"""Integration tests for ``POST /v1/ingest``: chain, crypto, idempotency, concurrency."""

from __future__ import annotations

import asyncio
import json
import uuid
from datetime import UTC
from pathlib import Path
from typing import Any

import httpx
import pytest

from veritas_api.crypto import (
    LocalKeyProvider,
    decompress,
    decrypt_payload,
    payload_aad,
    unwrap_event_key,
)
from veritas_api.storage import LocalFSStore
from veritas_verify.canonical import sha256_bytes
from veritas_verify.events import verify_event_chain

from .helpers import create_api_key, register_user


def _iso(offset_seconds: int = 0) -> str:
    from datetime import datetime, timedelta

    value = datetime.now(UTC) + timedelta(seconds=offset_seconds)
    return value.isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _ingest_body(
    agent_name: str, *, decision_summary: str = "Denied claim CLM-8841"
) -> dict[str, Any]:
    return {
        "agent": {
            "name": agent_name,
            "version": "2.3.1",
            "framework": "langgraph",
            "risk_class": "high",
        },
        "environment": "production",
        "trace": {
            "trace_id": uuid.uuid4().hex,
            "name": "evaluate_claim",
            "status": "ok",
            "started_at": _iso(),
            "ended_at": _iso(1),
            "attributes": {"model": "test-model"},
        },
        "spans": [
            {
                "span_id": "s1",
                "kind": "retrieval",
                "name": "policy_docs",
                "started_at": _iso(),
                "ended_at": _iso(1),
                "attributes": {"doc_ids": ["pol-17", "pol-42"]},
            },
            {
                "span_id": "s2",
                "parent_span_id": "s1",
                "kind": "llm",
                "name": "reason",
                "started_at": _iso(),
                "ended_at": _iso(1),
                "attributes": {"input_tokens": 912, "output_tokens": 144},
            },
        ],
        "decisions": [
            {
                "decision_type": "claim_denial",
                "subject_ref": "customer:9f2c",
                "outcome": "deny",
                "risk": "high",
                "summary": decision_summary,
                "rationale": (
                    "Policy 17 section 4.2 excludes conditions documented within 12 months."
                ),
                "evidence": [
                    {
                        "kind": "document",
                        "label": "Policy 17 §4.2",
                        "content": {
                            "text": "contact alice@example.com",
                            "api_key": "sk-super-secret-1234567890",
                        },
                        "source_uri": "kb://policies/17#4.2",
                    }
                ],
                "attributes": {"amount_usd": 4200},
            }
        ],
    }


async def _ingest_auth(client: httpx.AsyncClient) -> tuple[dict, dict]:
    """Register a user and return (registration body, an ingest-scoped API key)."""
    user = await register_user(client)
    key = await create_api_key(client, ["ingest"], name="ingest key")
    return user, key


async def _ingest(
    client: httpx.AsyncClient,
    key: str,
    body: dict[str, Any],
    *,
    idempotency_key: str | None = None,
) -> httpx.Response:
    return await client.post(
        "/v1/ingest",
        json=body,
        headers={
            "Authorization": f"Bearer {key}",
            "Idempotency-Key": idempotency_key or uuid.uuid4().hex,
        },
    )


async def test_ingest_records_chained_encrypted_events(
    api_client: httpx.AsyncClient, api_settings, db_conn
) -> None:
    user, key = await _ingest_auth(api_client)
    org_id = user["org"]["id"]
    agent_name = f"claims-{uuid.uuid4().hex[:8]}"

    response = await _ingest(api_client, key["key"], _ingest_body(agent_name))
    assert response.status_code == 201, response.text
    receipts = response.json()["receipts"]
    assert [r["event_type"] for r in receipts] == [
        "trace.recorded",
        "span.recorded",
        "span.recorded",
        "decision.recorded",
    ]
    assert [r["seq"] for r in receipts] == [1, 2, 3, 4]
    assert all(r["stream_id"] == f"agent:{agent_name}:production" for r in receipts)
    assert all(r["event_hash"].startswith("sha256:") for r in receipts)

    with db_conn.cursor() as cur:
        cur.execute(
            """
            SELECT seq, event_id, stream_id, payload_ref, key_id, envelope, prev_hash, event_hash,
                   plaintext_hash
            FROM ledger_events WHERE org_id = %s ORDER BY seq
            """,
            (org_id,),
        )
        events = cur.fetchall()
    assert len(events) == 4

    # The stored envelopes are a valid hash chain.
    assert verify_event_chain([event[5] for event in events]) == []

    # The last event's payload decrypts end-to-end (object -> key -> AES-GCM -> zstd).
    seq, event_id, stream_id, payload_ref, key_id, _envelope, _prev, _hash, plaintext_hash = events[
        -1
    ]
    with db_conn.cursor() as cur:
        cur.execute("SELECT wrapped_key FROM encryption_keys WHERE id = %s", (key_id,))
        event_wrapped = cur.fetchone()[0]
        cur.execute(
            """
            SELECT wrapped_key FROM encryption_keys
            WHERE org_id = %s AND kind = 'tenant' AND status = 'active'
            """,
            (org_id,),
        )
        tenant_wrapped = cur.fetchone()[0]
    provider = LocalKeyProvider(Path(api_settings.data_dir) / "keys")
    tenant_dek = provider.unwrap_tenant_dek(org_id, tenant_wrapped)
    event_key = unwrap_event_key(tenant_dek, event_wrapped)
    ciphertext = LocalFSStore(Path(api_settings.data_dir) / "objects").get(payload_ref)
    plaintext = decompress(
        decrypt_payload(ciphertext, event_key, payload_aad(event_id, org_id, stream_id, seq))
    )
    assert sha256_bytes(plaintext) == plaintext_hash
    decoded = plaintext.decode()
    assert "alice@example.com" not in decoded
    assert "sk-super-secret-1234567890" not in decoded
    assert "[REDACTED:email]" in decoded
    assert json.loads(decoded)["decision"]["summary"] == "Denied claim CLM-8841"

    # Projections were written.
    with db_conn.cursor() as cur:
        cur.execute("SELECT count(*) FROM decisions WHERE org_id = %s", (org_id,))
        assert cur.fetchone()[0] == 1
        cur.execute("SELECT count(*) FROM traces WHERE org_id = %s", (org_id,))
        assert cur.fetchone()[0] == 1
        cur.execute("SELECT count(*) FROM spans WHERE org_id = %s", (org_id,))
        assert cur.fetchone()[0] == 2
        cur.execute("SELECT count(*) FROM decision_evidence WHERE org_id = %s", (org_id,))
        assert cur.fetchone()[0] == 1


async def test_idempotent_replay_returns_original_receipts(
    api_client: httpx.AsyncClient, db_conn
) -> None:
    user, key = await _ingest_auth(api_client)
    body = _ingest_body(f"replay-{uuid.uuid4().hex[:8]}")
    idempotency_key = uuid.uuid4().hex

    first = await _ingest(api_client, key["key"], body, idempotency_key=idempotency_key)
    second = await _ingest(api_client, key["key"], body, idempotency_key=idempotency_key)
    assert first.status_code == second.status_code == 201
    assert first.json() == second.json()
    assert "Idempotent-Replayed" not in first.headers
    assert second.headers["Idempotent-Replayed"] == "true"

    with db_conn.cursor() as cur:
        cur.execute("SELECT count(*) FROM ledger_events WHERE org_id = %s", (user["org"]["id"],))
        assert cur.fetchone()[0] == 4


async def test_idempotency_key_reuse_with_different_body_conflicts(
    api_client: httpx.AsyncClient, db_conn
) -> None:
    user, key = await _ingest_auth(api_client)
    agent_name = f"conflict-{uuid.uuid4().hex[:8]}"
    idempotency_key = uuid.uuid4().hex

    first = await _ingest(
        api_client, key["key"], _ingest_body(agent_name), idempotency_key=idempotency_key
    )
    assert first.status_code == 201
    second = await _ingest(
        api_client,
        key["key"],
        _ingest_body(agent_name, decision_summary="Different body"),
        idempotency_key=idempotency_key,
    )
    assert second.status_code == 409
    assert second.json()["code"] == "idempotency_key_reused"

    with db_conn.cursor() as cur:
        cur.execute("SELECT count(*) FROM ledger_events WHERE org_id = %s", (user["org"]["id"],))
        assert cur.fetchone()[0] == 4


async def test_failed_batch_is_atomic_and_retryable(
    api_client: httpx.AsyncClient, api_settings, db_conn
) -> None:
    user, key = await _ingest_auth(api_client)
    org_id = user["org"]["id"]
    agent_name = f"atomic-{uuid.uuid4().hex[:8]}"
    idempotency_key = uuid.uuid4().hex

    # A decision payload over the per-event limit fails after trace/span objects exist.
    huge = _ingest_body(agent_name)
    huge["decisions"][0]["attributes"] = {f"blob{i}": "x" * 250_000 for i in range(5)}
    original_limit = api_settings.max_event_bytes
    api_settings.max_event_bytes = 300_000
    try:
        failed = await _ingest(api_client, key["key"], huge, idempotency_key=idempotency_key)
    finally:
        api_settings.max_event_bytes = original_limit
    assert failed.status_code == 413

    with db_conn.cursor() as cur:
        cur.execute("SELECT count(*) FROM ledger_events WHERE org_id = %s", (org_id,))
        assert cur.fetchone()[0] == 0
        cur.execute(
            "SELECT count(*) FROM encryption_keys WHERE org_id = %s AND kind = 'event'", (org_id,)
        )
        assert cur.fetchone()[0] == 0

    # The receipt was not stored, so the same key can be retried with a valid body.
    retried = await _ingest(
        api_client, key["key"], _ingest_body(agent_name), idempotency_key=idempotency_key
    )
    assert retried.status_code == 201, retried.text


async def test_concurrent_same_stream_writes_have_no_gaps_or_duplicates(
    api_client: httpx.AsyncClient, db_conn
) -> None:
    _user, key = await _ingest_auth(api_client)
    agent_name = f"concurrent-{uuid.uuid4().hex[:8]}"
    stream_id = f"agent:{agent_name}:production"

    responses = await asyncio.gather(
        *[_ingest(api_client, key["key"], _ingest_body(agent_name)) for _ in range(6)]
    )
    assert all(response.status_code == 201 for response in responses), [
        response.text for response in responses
    ]

    with db_conn.cursor() as cur:
        cur.execute(
            "SELECT seq, event_id FROM ledger_events WHERE stream_id = %s ORDER BY seq",
            (stream_id,),
        )
        rows = cur.fetchall()
    seqs = [row[0] for row in rows]
    assert seqs == list(range(1, len(rows) + 1))
    assert len({row[1] for row in rows}) == len(rows) == 24


async def test_ingest_requires_scope(api_client: httpx.AsyncClient) -> None:
    await register_user(api_client)
    read_key = await create_api_key(api_client, ["read"], name="read key")
    body = _ingest_body(f"scope-{uuid.uuid4().hex[:8]}")

    forbidden = await _ingest(api_client, read_key["key"], body)
    assert forbidden.status_code == 403

    api_client.cookies.clear()  # drop the registration session
    anonymous = await api_client.post(
        "/v1/ingest", json=body, headers={"Idempotency-Key": uuid.uuid4().hex}
    )
    assert anonymous.status_code == 401


async def test_ingest_requires_idempotency_key(api_client: httpx.AsyncClient) -> None:
    _user, key = await _ingest_auth(api_client)
    response = await api_client.post(
        "/v1/ingest",
        json=_ingest_body(f"nokey-{uuid.uuid4().hex[:8]}"),
        headers={"Authorization": f"Bearer {key['key']}"},
    )
    assert response.status_code == 422


async def test_ingest_rejects_unknown_fields(api_client: httpx.AsyncClient) -> None:
    _user, key = await _ingest_auth(api_client)
    body = _ingest_body(f"unknown-{uuid.uuid4().hex[:8]}")
    body["agent"]["unexpected"] = True
    response = await _ingest(api_client, key["key"], body)
    assert response.status_code == 422


async def test_cross_tenant_idempotency_keys_are_isolated(
    api_client: httpx.AsyncClient, client_factory
) -> None:
    user_a, key_a = await _ingest_auth(api_client)
    other = client_factory()
    user_b, key_b = await _ingest_auth(other)
    idempotency_key = uuid.uuid4().hex

    first = await _ingest(
        api_client, key_a["key"], _ingest_body("tenant-a"), idempotency_key=idempotency_key
    )
    second = await _ingest(
        other, key_b["key"], _ingest_body("tenant-b"), idempotency_key=idempotency_key
    )
    assert first.status_code == second.status_code == 201
    assert first.json()["receipts"][0]["event_id"] != second.json()["receipts"][0]["event_id"]
    assert user_a["org"]["id"] != user_b["org"]["id"]


async def test_batch_limit_is_enforced(api_client: httpx.AsyncClient, api_settings) -> None:
    _user, key = await _ingest_auth(api_client)
    original = api_settings.max_batch_items
    api_settings.max_batch_items = 2
    try:
        response = await _ingest(
            api_client, key["key"], _ingest_body(f"limit-{uuid.uuid4().hex[:8]}")
        )
    finally:
        api_settings.max_batch_items = original
    assert response.status_code == 422


async def test_duplicate_ids_in_batch_are_rejected(api_client: httpx.AsyncClient) -> None:
    _user, key = await _ingest_auth(api_client)
    body = _ingest_body(f"dupes-{uuid.uuid4().hex[:8]}")
    body["spans"].append(dict(body["spans"][0]))
    response = await _ingest(api_client, key["key"], body)
    assert response.status_code == 422


def _fake_request(settings):  # type: ignore[no-untyped-def]
    from types import SimpleNamespace

    return SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(settings=settings)))


def test_services_are_lazy_and_production_guarded(api_settings, tmp_path: Path) -> None:
    from veritas_api.crypto import LocalKeyProvider
    from veritas_api.services import get_key_provider, get_object_store
    from veritas_api.storage import LocalFSStore

    request = _fake_request(api_settings)
    store = get_object_store(request)
    assert isinstance(store, LocalFSStore)
    assert get_object_store(request) is store  # cached on app.state

    provider = get_key_provider(request)
    assert isinstance(provider, LocalKeyProvider)
    assert get_key_provider(request) is provider

    s3_request = _fake_request(api_settings.model_copy(update={"object_store": "s3"}))
    with pytest.raises(NotImplementedError, match=r"M4\.9"):
        get_object_store(s3_request)

    kms_request = _fake_request(api_settings.model_copy(update={"key_provider": "aws_kms"}))
    with pytest.raises(NotImplementedError, match=r"M4\.9"):
        get_key_provider(kms_request)
