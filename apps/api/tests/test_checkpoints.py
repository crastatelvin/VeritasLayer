"""Tests for checkpoint creation, chaining, idempotency and the worker handler."""

from __future__ import annotations

import uuid
from pathlib import Path

import httpx

from veritas_api.db import fetchall, tenant_connection
from veritas_api.jobs.handlers import checkpoint_scan
from veritas_api.ledger.checkpoints import checkpoint_stream
from veritas_api.metrics import REGISTRY
from veritas_api.storage import LocalFSStore
from veritas_verify.canonical import parse_hash, sha256_bytes
from veritas_verify.checkpoints import (
    PublicKey,
    verify_checkpoint_chain,
    verify_checkpoint_signature,
)
from veritas_verify.merkle import merkle_root

from .helpers import ingest as _ingest
from .helpers import ingest_auth as _ingest_auth
from .helpers import ingest_body as _ingest_body


def _store(api_settings) -> LocalFSStore:  # type: ignore[no-untyped-def]
    return LocalFSStore(Path(api_settings.data_dir) / "objects")


async def _public_key(db_conn, api_settings, org_id: str) -> PublicKey:  # type: ignore[no-untyped-def]
    with db_conn.cursor() as cur:
        cur.execute("SELECT id, public_key FROM signing_keys WHERE org_id = %s", (org_id,))
        row = cur.fetchone()
    assert row is not None
    return PublicKey.from_bytes(str(row[0]), "ed25519", row[1])


async def _event_hashes(db_conn, org_id: str, stream_id: str) -> list[bytes]:  # type: ignore[no-untyped-def]
    with db_conn.cursor() as cur:
        cur.execute(
            """
            SELECT event_hash FROM ledger_events
            WHERE org_id = %s AND stream_id = %s ORDER BY seq
            """,
            (org_id, stream_id),
        )
        return [row[0] for row in cur.fetchall()]


async def test_checkpoint_stream_signs_and_stores(
    api_client: httpx.AsyncClient, api_settings, db_conn
) -> None:
    user, key = await _ingest_auth(api_client)
    org_id = user["org"]["id"]
    agent = f"ckpt-{uuid.uuid4().hex[:8]}"
    stream = f"agent:{agent}:production"
    assert (await _ingest(api_client, key["key"], _ingest_body(agent))).status_code == 201

    signed = await checkpoint_stream(
        api_settings, uuid.UUID(org_id), stream, object_store=_store(api_settings)
    )
    assert signed is not None
    assert (signed["from_seq"], signed["to_seq"], signed["event_count"]) == (0, 4, 4)

    public = await _public_key(db_conn, api_settings, org_id)
    assert verify_checkpoint_signature(signed, public)

    hashes = await _event_hashes(db_conn, org_id, stream)
    assert parse_hash(signed["merkle_root"]) == merkle_root(hashes)
    assert parse_hash(signed["head_event_hash"]) == hashes[-1]
    assert signed["prev_checkpoint_hash"] == "sha256:" + "00" * 32

    with db_conn.cursor() as cur:
        cur.execute(
            """
            SELECT merkle_root, signature, checkpoint_hash FROM ledger_checkpoints
            WHERE org_id = %s AND stream_id = %s AND to_seq = %s
            """,
            (org_id, stream, signed["to_seq"]),
        )
        row = cur.fetchone()
    assert row is not None
    assert row[0] == merkle_root(hashes)
    assert row[1] == bytes.fromhex(signed["signature"])
    assert row[2] == parse_hash(signed["checkpoint_hash"])

    object_key = (
        f"orgs/{org_id}/checkpoints/{sha256_bytes(stream.encode()).hex()}/{signed['to_seq']}.json"
    )
    assert _store(api_settings).exists(object_key)


async def test_checkpoint_chain_and_idempotent_rerun(
    api_client: httpx.AsyncClient, api_settings, db_conn
) -> None:
    user, key = await _ingest_auth(api_client)
    org_id = user["org"]["id"]
    agent = f"chain-{uuid.uuid4().hex[:8]}"
    stream = f"agent:{agent}:production"
    await _ingest(api_client, key["key"], _ingest_body(agent))

    first = await checkpoint_stream(
        api_settings, uuid.UUID(org_id), stream, object_store=_store(api_settings)
    )
    assert first is not None
    # Idempotent rerun: nothing new, no second row.
    assert (
        await checkpoint_stream(
            api_settings, uuid.UUID(org_id), stream, object_store=_store(api_settings)
        )
        is None
    )
    with db_conn.cursor() as cur:
        cur.execute(
            "SELECT count(*) FROM ledger_checkpoints WHERE org_id = %s AND stream_id = %s",
            (org_id, stream),
        )
        assert cur.fetchone()[0] == 1

    await _ingest(api_client, key["key"], _ingest_body(agent))
    second = await checkpoint_stream(
        api_settings, uuid.UUID(org_id), stream, object_store=_store(api_settings)
    )
    assert second is not None
    assert (second["from_seq"], second["to_seq"]) == (4, 8)
    assert second["prev_checkpoint_hash"] == first["checkpoint_hash"]

    public = await _public_key(db_conn, api_settings, org_id)
    assert (
        verify_checkpoint_chain(
            [first, second], {public.id: public}, trust_fingerprints=[public.fingerprint]
        )
        == []
    )


async def test_checkpoint_scan_handler_updates_lag_metric(
    api_client: httpx.AsyncClient, api_settings
) -> None:
    _user, key = await _ingest_auth(api_client)
    agent = f"lag-{uuid.uuid4().hex[:8]}"
    await _ingest(api_client, key["key"], _ingest_body(agent))

    from prometheus_client import Gauge

    gauge = REGISTRY._names_to_collectors["vl_checkpoint_lag_events"]
    assert isinstance(gauge, Gauge)
    gauge.set(999)

    await checkpoint_scan({}, settings=api_settings, object_store=_store(api_settings))

    # The gauge is process-wide (other streams may still be pending), but it must have
    # been recomputed from the database rather than keeping the sentinel value.
    assert REGISTRY.get_sample_value("vl_checkpoint_lag_events") != 999


async def test_checkpoint_candidates_respect_interval_and_event_threshold(
    api_client: httpx.AsyncClient, api_settings
) -> None:
    user, key = await _ingest_auth(api_client)
    org_id = user["org"]["id"]
    agent = f"cand-{uuid.uuid4().hex[:8]}"
    stream = f"agent:{agent}:production"
    await _ingest(api_client, key["key"], _ingest_body(agent))

    async def candidates(min_interval: int, min_events: int) -> set[str]:
        async with tenant_connection(api_settings) as conn:
            rows = await fetchall(
                conn,
                "SELECT * FROM vl_checkpoint_candidates(%s, %s, %s)",
                (100, min_interval, min_events),
            )
        return {row["stream_id"] for row in rows}

    assert stream in await candidates(60, 1000)  # no checkpoint yet
    await checkpoint_stream(
        api_settings, uuid.UUID(org_id), stream, object_store=_store(api_settings)
    )
    assert stream not in await candidates(60, 1000)  # fresh checkpoint
    await _ingest(api_client, key["key"], _ingest_body(agent))
    assert stream not in await candidates(60, 1000)  # 60 s interval not reached
    assert stream in await candidates(0, 1000)  # but pending events exist
    assert stream in await candidates(60, 1)  # or the event threshold is reached
