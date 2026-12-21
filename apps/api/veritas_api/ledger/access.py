"""Append ``access.logged`` events to the audit-of-auditors stream.

Access events carry a small inline payload instead of an encrypted payload
(DESIGN §5.1): the payload is hashed into ``plaintext_hash`` and included in the
hash-chained envelope. The inline payload never contains secrets or raw payload
content, only the action, resource id, result and request id.
"""

from __future__ import annotations

import uuid
from typing import Any, cast

from psycopg.types.json import Jsonb

from veritas_verify.canonical import canonicalize, format_hash, sha256_bytes
from veritas_verify.events import GENESIS_HASH, compute_event_hash

from ..db import DbConnection, advisory_lock, execute, fetchone
from ..ids import new_id
from ..timeutil import isoformat_z, utcnow

ACCESS_STREAM = "access"


async def default_project_id(conn: DbConnection, org_id: uuid.UUID) -> uuid.UUID:
    """First project of the org, used when an access event has no project context."""
    row = await fetchone(
        conn,
        "SELECT id FROM projects WHERE org_id = %s ORDER BY created_at, id LIMIT 1",
        (org_id,),
    )
    if row is None:
        from ..errors import NotFound

        raise NotFound("Project not found")
    return cast(uuid.UUID, row["id"])


async def append_access_event(
    conn: DbConnection,
    *,
    org_id: uuid.UUID,
    project_id: uuid.UUID,
    actor: dict[str, str],
    action: str,
    resource: str,
    result: str = "success",
    request_id: str | None = None,
) -> dict[str, Any]:
    """Append one access event to the org's ``access`` stream and return its receipt."""
    await advisory_lock(conn, f"{org_id}:{ACCESS_STREAM}")
    head = await fetchone(
        conn,
        """
        SELECT seq, event_hash FROM ledger_events
        WHERE org_id = %s AND stream_id = %s
        ORDER BY seq DESC LIMIT 1
        """,
        (org_id, ACCESS_STREAM),
    )
    seq = head["seq"] + 1 if head is not None else 1
    prev_hash: bytes = head["event_hash"] if head is not None else GENESIS_HASH
    event_id = new_id("evt")
    now = utcnow()
    inline_payload = {
        "action": action,
        "resource": resource,
        "result": result,
        "request_id": request_id,
    }
    envelope: dict[str, Any] = {
        "spec_version": "1.0",
        "event_id": event_id,
        "org_id": str(org_id),
        "project_id": str(project_id),
        "environment": "system",
        "stream_id": ACCESS_STREAM,
        "seq": seq,
        "event_type": "access.logged",
        "occurred_at": isoformat_z(now),
        "received_at": isoformat_z(now),
        "actor": actor,
        "payload_inline": inline_payload,
        "prev_hash": format_hash(prev_hash),
    }
    event_hash = compute_event_hash(envelope, prev_hash)
    envelope["event_hash"] = format_hash(event_hash)

    await execute(
        conn,
        """
        INSERT INTO ledger_events (
            org_id, project_id, stream_id, seq, event_id, event_type, occurred_at,
            received_at, prev_hash, event_hash, plaintext_hash, envelope, actor
        ) VALUES (%s, %s, %s, %s, %s, 'access.logged', %s, %s, %s, %s, %s, %s, %s)
        """,
        (
            org_id,
            project_id,
            ACCESS_STREAM,
            seq,
            event_id,
            now,
            now,
            prev_hash,
            event_hash,
            sha256_bytes(canonicalize(inline_payload)),
            Jsonb(envelope),
            Jsonb(actor),
        ),
    )
    return {
        "event_id": event_id,
        "stream_id": ACCESS_STREAM,
        "seq": seq,
        "event_hash": format_hash(event_hash),
    }
