"""Server-sent events for the live tail (DESIGN §6.3).

LISTEN/NOTIFY is only a wake-up signal: every frame is read from ``ledger_events``
with the client's cursor, so a lost notification never loses data. Frames contain
redacted projection metadata only, never payload plaintext.
"""

from __future__ import annotations

import asyncio
import uuid
from collections.abc import AsyncIterator
from typing import Any

import psycopg

from veritas_verify.canonical import canonicalize

from ..db import DbConnection, DbRow, fetchall, tenant_connection
from ..metrics import SSE_CONNECTIONS
from ..settings import Settings
from ..timeutil import isoformat_z

EVENTS_CHANNEL = "vl_events"
REPLAY_LIMIT = 500
HEARTBEAT_SECONDS = 15.0

_CATEGORIES = frozenset(
    {
        "access",
        "approval",
        "checkpoint",
        "data",
        "decision",
        "dsar",
        "explain",
        "export",
        "governance",
        "incident",
        "job",
        "key",
        "legal_hold",
        "policy",
        "retention",
        "span",
        "trace",
        "webhook",
    }
)


def frame_category(event_type: str) -> str:
    prefix = event_type.split(".", 1)[0]
    return prefix if prefix in _CATEGORIES else "ledger"


async def fetch_after(
    conn: DbConnection,
    org_id: uuid.UUID,
    *,
    project_id: uuid.UUID | None,
    after: int,
    limit: int = REPLAY_LIMIT,
) -> list[DbRow]:
    return await fetchall(
        conn,
        """
        SELECT global_seq, event_id, event_type, stream_id, seq, occurred_at,
               trace_id, envelope -> 'decision' AS decision
        FROM ledger_events
        WHERE org_id = %s
          AND global_seq > %s
          AND (%s::uuid IS NULL OR project_id = %s)
        ORDER BY global_seq
        LIMIT %s
        """,
        (org_id, after, project_id, project_id, limit),
    )


def event_frame(row: DbRow) -> str:
    payload = {
        "global_seq": row["global_seq"],
        "event_id": row["event_id"],
        "event_type": row["event_type"],
        "stream_id": row["stream_id"],
        "seq": row["seq"],
        "occurred_at": isoformat_z(row["occurred_at"]),
        "trace_id": row["trace_id"],
        "decision": row["decision"],
    }
    data = canonicalize(payload).decode()
    return f"id: {row['global_seq']}\nevent: {frame_category(row['event_type'])}\ndata: {data}\n\n"


async def event_stream(
    settings: Settings,
    *,
    org_id: uuid.UUID,
    project_id: uuid.UUID | None,
    after: int,
) -> AsyncIterator[str]:
    """Replay events after the cursor, then follow with NOTIFY wake-ups + heartbeats."""
    listen_conn = await psycopg.AsyncConnection.connect(settings.database_url, autocommit=True)
    notifies = listen_conn.notifies()
    SSE_CONNECTIONS.inc()
    pending: asyncio.Task[Any] | None = None
    cursor = after
    try:
        await listen_conn.execute(f"LISTEN {EVENTS_CHANNEL}")
        yield "retry: 2000\n\n"
        while True:
            async with tenant_connection(settings, org_id=org_id) as conn:
                rows = await fetch_after(conn, org_id, project_id=project_id, after=cursor)
            for row in rows:
                cursor = int(row["global_seq"])
                yield event_frame(row)
            if rows:
                continue
            if pending is None:
                pending = asyncio.ensure_future(anext(notifies))
            done, _ = await asyncio.wait({pending}, timeout=HEARTBEAT_SECONDS)
            if not done:
                yield ": heartbeat\n\n"
                continue
            try:
                pending.result()
            except StopAsyncIteration:
                pending = None
                await asyncio.sleep(1)
                continue
            pending = None
    finally:
        if pending is not None:
            pending.cancel()
            await asyncio.gather(pending, return_exceptions=True)
        SSE_CONNECTIONS.dec()
        await listen_conn.close()


__all__ = [
    "EVENTS_CHANNEL",
    "HEARTBEAT_SECONDS",
    "REPLAY_LIMIT",
    "event_frame",
    "event_stream",
    "fetch_after",
    "frame_category",
]
