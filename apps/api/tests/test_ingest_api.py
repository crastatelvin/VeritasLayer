"""Integration tests for ``POST /v1/ingest``: chain, crypto, idempotency, concurrency."""

from __future__ import annotations

import asyncio
import json
import threading
import time
import uuid
from pathlib import Path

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

from .helpers import (
    create_api_key,
    register_user,
)
from .helpers import ingest as _ingest
from .helpers import ingest_auth as _ingest_auth
from .helpers import ingest_body as _ingest_body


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
            FROM ledger_events WHERE org_id = %s AND stream_id = %s ORDER BY seq
            """,
            (org_id, f"agent:{agent_name}:production"),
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


async def test_ingest_writes_payloads_in_one_batch(
    api_client: httpx.AsyncClient, api_app, api_settings
) -> None:
    _user, key = await _ingest_auth(api_client)
    agent_name = f"batch-{uuid.uuid4().hex[:8]}"
    base = LocalFSStore(Path(api_settings.data_dir) / "objects")
    batches: list[int] = []

    class BatchStore:
        def put_many_or_verify(self, items):  # type: ignore[no-untyped-def]
            batches.append(len(items))
            return base.put_many_or_verify(items)

        def put_or_verify(self, key, data):  # type: ignore[no-untyped-def]
            raise AssertionError("single-object write path used when batch store is available")

        def __getattr__(self, name):  # type: ignore[no-untyped-def]
            return getattr(base, name)

    api_app.state.object_store = BatchStore()
    response = await _ingest(api_client, key["key"], _ingest_body(agent_name))
    assert response.status_code == 201, response.text
    assert len(response.json()["receipts"]) == 4
    assert batches == [4]


async def test_ingest_overlaps_object_writes_with_database_work(
    api_client: httpx.AsyncClient, api_app, api_settings, monkeypatch
) -> None:
    from veritas_api.ingest import service as ingest_service

    _user, key = await _ingest_auth(api_client)
    agent_name = f"overlap-{uuid.uuid4().hex[:8]}"
    base = LocalFSStore(Path(api_settings.data_dir) / "objects")
    db_started = threading.Event()
    order: dict[str, float] = {}

    class OverlapStore:
        def put_many_or_verify(self, items):  # type: ignore[no-untyped-def]
            # Regression check for sequential writes: if ingest awaited the
            # object store before touching the DB, this wait would time out and
            # the DB insert would only start after the write returned.
            db_started.wait(timeout=2.0)
            order["write_returned"] = time.monotonic()
            return base.put_many_or_verify(items)

        def __getattr__(self, name):  # type: ignore[no-untyped-def]
            return getattr(base, name)

    api_app.state.object_store = OverlapStore()
    real_insert = ingest_service._insert_ledger_events

    async def marking_insert(conn, rows):  # type: ignore[no-untyped-def]
        order["db_started"] = time.monotonic()
        db_started.set()
        return await real_insert(conn, rows)

    monkeypatch.setattr(ingest_service, "_insert_ledger_events", marking_insert)
    response = await _ingest(api_client, key["key"], _ingest_body(agent_name))
    assert response.status_code == 201, response.text
    assert "db_started" in order and "write_returned" in order
    assert order["write_returned"] >= order["db_started"]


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
        cur.execute(
            "SELECT count(*) FROM ledger_events WHERE org_id = %s AND stream_id = %s",
            (user["org"]["id"], f"agent:{body['agent']['name']}:production"),
        )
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
        cur.execute(
            "SELECT count(*) FROM ledger_events WHERE org_id = %s AND stream_id = %s",
            (user["org"]["id"], f"agent:{agent_name}:production"),
        )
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
        cur.execute(
            "SELECT count(*) FROM ledger_events WHERE org_id = %s AND stream_id = %s",
            (org_id, f"agent:{agent_name}:production"),
        )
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


async def test_projections_store_only_redacted_text(api_client: httpx.AsyncClient, db_conn) -> None:
    user, key = await _ingest_auth(api_client)
    agent = f"redact-{uuid.uuid4().hex[:8]}"
    body = _ingest_body(agent, decision_summary="Contact alice@example.com about CLM-8841")
    body["decisions"][0]["attributes"] = {"owner_email": "bob@example.com", "amount": 10}
    assert (await _ingest(api_client, key["key"], body)).status_code == 201

    with db_conn.cursor() as cur:
        cur.execute(
            """
            SELECT summary, attributes FROM decisions
            WHERE org_id = %s AND decision_type = 'claim_denial'
            """,
            (user["org"]["id"],),
        )
        summary, attributes = cur.fetchone()
    assert "alice@example.com" not in summary
    assert "[REDACTED:email]" in summary
    assert attributes["owner_email"] == "[REDACTED:email]"
    assert attributes["amount"] == 10
