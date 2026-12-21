"""SQL for ledger read APIs. Every query is org-scoped and runs under forced RLS."""

from __future__ import annotations

import uuid
from typing import Any

from ..db import DbConnection, DbRow, fetchall, fetchone


async def list_events(
    conn: DbConnection,
    org_id: uuid.UUID,
    *,
    limit: int,
    after_global_seq: int | None,
    stream_id: str | None,
    event_type: str | None,
    project_id: uuid.UUID | None,
) -> list[DbRow]:
    return await fetchall(
        conn,
        """
        SELECT global_seq, event_id, event_type, stream_id, seq, occurred_at, received_at,
               trace_id, span_id, actor, envelope -> 'decision' AS decision
        FROM ledger_events
        WHERE org_id = %s
          AND (%s::bigint IS NULL OR global_seq > %s)
          AND (%s::text IS NULL OR stream_id = %s)
          AND (%s::text IS NULL OR event_type = %s)
          AND (%s::uuid IS NULL OR project_id = %s)
        ORDER BY global_seq
        LIMIT %s
        """,
        (
            org_id,
            after_global_seq,
            after_global_seq,
            stream_id,
            stream_id,
            event_type,
            event_type,
            project_id,
            project_id,
            limit,
        ),
    )


async def get_event(conn: DbConnection, org_id: uuid.UUID, event_id: str) -> DbRow | None:
    return await fetchone(
        conn,
        """
        SELECT global_seq, event_id, event_type, stream_id, seq, occurred_at, received_at,
               trace_id, span_id, actor, envelope -> 'decision' AS decision,
               project_id, prev_hash, event_hash, payload_ref, plaintext_hash,
               ciphertext_hash, key_id, envelope
        FROM ledger_events
        WHERE org_id = %s AND event_id = %s
        """,
        (org_id, event_id),
    )


async def list_streams(
    conn: DbConnection,
    org_id: uuid.UUID,
    *,
    limit: int,
    after_stream_id: str | None,
) -> list[DbRow]:
    return await fetchall(
        conn,
        """
        SELECT e.stream_id,
               count(*) AS event_count,
               min(e.seq) AS first_seq,
               max(e.seq) AS head_seq,
               max(e.occurred_at) AS last_event_at,
               COALESCE((
                   SELECT cp.to_seq FROM ledger_checkpoints cp
                   WHERE cp.org_id = e.org_id AND cp.stream_id = e.stream_id
                   ORDER BY cp.to_seq DESC LIMIT 1
               ), 0) AS checkpointed_seq
        FROM ledger_events e
        WHERE e.org_id = %s AND (%s::text IS NULL OR e.stream_id > %s)
        GROUP BY e.org_id, e.stream_id
        ORDER BY e.stream_id
        LIMIT %s
        """,
        (org_id, after_stream_id, after_stream_id, limit),
    )


async def list_checkpoints(
    conn: DbConnection,
    org_id: uuid.UUID,
    *,
    limit: int,
    after: tuple[str, int] | None,
    stream_id: str | None,
) -> list[DbRow]:
    cursor_stream, cursor_seq = after if after is not None else ("", 0)
    return await fetchall(
        conn,
        """
        SELECT org_id, stream_id, to_seq, from_seq, event_count, merkle_root,
               head_event_hash, prev_checkpoint_hash, checkpoint_hash, algorithm,
               signing_key_id, signature, created_at
        FROM ledger_checkpoints
        WHERE org_id = %s
          AND (%s::text IS NULL OR stream_id = %s)
          AND (stream_id, to_seq) > (%s, %s)
        ORDER BY stream_id, to_seq
        LIMIT %s
        """,
        (org_id, stream_id, stream_id, cursor_stream, cursor_seq, limit),
    )


async def list_signing_keys(
    conn: DbConnection,
    org_id: uuid.UUID,
    *,
    limit: int,
    after: tuple[Any, uuid.UUID] | None,
) -> list[DbRow]:
    cursor_created, cursor_id = after if after is not None else (None, None)
    return await fetchall(
        conn,
        """
        SELECT id, algorithm, fingerprint, public_key, status, valid_from, valid_until,
               created_at, retired_at
        FROM signing_keys
        WHERE org_id = %s
          AND (%s::timestamptz IS NULL OR (created_at, id) > (%s, %s))
        ORDER BY created_at, id
        LIMIT %s
        """,
        (org_id, cursor_created, cursor_created, cursor_id, limit),
    )


async def event_range_hashes(
    conn: DbConnection, org_id: uuid.UUID, stream_id: str, from_seq: int, to_seq: int
) -> list[DbRow]:
    return await fetchall(
        conn,
        """
        SELECT seq, event_hash FROM ledger_events
        WHERE org_id = %s AND stream_id = %s AND seq > %s AND seq <= %s
        ORDER BY seq
        """,
        (org_id, stream_id, from_seq, to_seq),
    )


async def checkpoint_covering(
    conn: DbConnection, org_id: uuid.UUID, stream_id: str, seq: int
) -> DbRow | None:
    return await fetchone(
        conn,
        """
        SELECT * FROM ledger_checkpoints
        WHERE org_id = %s AND stream_id = %s AND from_seq < %s AND to_seq >= %s
        ORDER BY to_seq LIMIT 1
        """,
        (org_id, stream_id, seq, seq),
    )


async def checkpoint_at(
    conn: DbConnection, org_id: uuid.UUID, stream_id: str, to_seq: int
) -> DbRow | None:
    return await fetchone(
        conn,
        """
        SELECT * FROM ledger_checkpoints
        WHERE org_id = %s AND stream_id = %s AND to_seq = %s
        """,
        (org_id, stream_id, to_seq),
    )
