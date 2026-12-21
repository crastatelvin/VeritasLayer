"""Database-level tampering: owner edits after dropping triggers are still detected."""

from __future__ import annotations

import uuid

import httpx
import psycopg
from psycopg.types.json import Jsonb

from .helpers import csrf_headers
from .helpers import ingest as _ingest
from .helpers import ingest_auth as _ingest_auth
from .helpers import ingest_body as _ingest_body


async def _post_export(client: httpx.AsyncClient, stream: str) -> httpx.Response:
    return await client.post(
        "/v1/exports",
        json={"kind": "proof_bundle", "stream_ids": [stream]},
        headers=csrf_headers(client),
    )


async def test_app_role_cannot_update_or_delete_ledger(db_conn) -> None:  # type: ignore[no-untyped-def]
    suffix = uuid.uuid4().hex[:10]
    with db_conn.cursor() as cur:
        cur.execute(
            "INSERT INTO orgs (name, slug) VALUES ('Tamper Org', %s) RETURNING id",
            (f"tamper-{suffix}",),
        )
        org_id = cur.fetchone()[0]
        cur.execute(
            "INSERT INTO projects (org_id, name, slug) VALUES (%s, 'P', %s) RETURNING id",
            (org_id, f"p-{suffix}"),
        )
        project_id = cur.fetchone()[0]
        cur.execute(
            """
            INSERT INTO ledger_events (
                org_id, project_id, stream_id, seq, event_id, event_type, occurred_at,
                prev_hash, event_hash, envelope
            ) VALUES (%s, %s, 'governance', 1, %s, 'decision.recorded', now(), %s, %s, %s)
            """,
            (org_id, project_id, f"evt_{suffix}", bytes(32), bytes([1]) * 32, Jsonb({"seq": 1})),
        )
        cur.execute("SELECT set_config('app.org_id', %s, true)", (str(org_id),))
        cur.execute("SET LOCAL ROLE veritas_app")
        for statement in (
            "UPDATE ledger_events SET event_type = 'tampered'",
            "DELETE FROM ledger_events",
        ):
            try:
                # The savepoint rolls back the failed statement; catching outside
                # keeps the outer transaction usable.
                with db_conn.transaction():
                    cur.execute(statement)
            except psycopg.errors.InsufficientPrivilege:
                continue
            raise AssertionError(f"app role was allowed to run: {statement}")


async def test_owner_edit_after_trigger_drop_fails_export_verification(
    api_client: httpx.AsyncClient, db_conn
) -> None:
    user, key = await _ingest_auth(api_client)
    agent = f"owner-tamper-{uuid.uuid4().hex[:8]}"
    stream = f"agent:{agent}:production"
    assert (await _ingest(api_client, key["key"], _ingest_body(agent))).status_code == 201

    baseline = await _post_export(api_client, stream)
    assert baseline.json()["status"] == "ready", baseline.text

    with db_conn.cursor() as cur:
        cur.execute("ALTER TABLE ledger_events DISABLE TRIGGER ledger_events_no_update_delete")
        cur.execute(
            """
            UPDATE ledger_events
            SET event_type = 'decision.tampered',
                envelope = jsonb_set(envelope, '{event_type}', '"decision.tampered"')
            WHERE org_id = %s AND stream_id = %s AND seq = 2
            """,
            (user["org"]["id"], stream),
        )
        cur.execute("ALTER TABLE ledger_events ENABLE TRIGGER ledger_events_no_update_delete")
    db_conn.commit()

    # The export builder self-verifies the bundle and must refuse to publish it.
    tampered = await _post_export(api_client, stream)
    assert tampered.status_code == 201, tampered.text
    assert tampered.json()["status"] == "failed"
    assert tampered.json()["manifest_hash"] is None
    assert tampered.json()["error"]
