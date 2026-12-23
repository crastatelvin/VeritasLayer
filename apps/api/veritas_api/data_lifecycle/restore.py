"""Restore-drill key replay (DESIGN §5.8).

If an old database backup is restored, an ``encryption_keys`` row may show an
event key as active with its wrapped value even though the key was destroyed after
the backup was taken. ``key_destroyed_audit`` is append-only and separate from the
key row, so restore procedures replay it before serving traffic and crypto-shred
every recorded key again. The offline verifier and tombstones remain the backstop.
"""

from __future__ import annotations

import uuid
from typing import Any

from ..db import DbConnection, advisory_lock, execute, fetchall


async def replay_key_destructions(
    conn: DbConnection, *, org_id: uuid.UUID | None = None
) -> dict[str, Any]:
    """Re-apply destroyed-key status from ``key_destroyed_audit``.

    With ``org_id`` the replay is tenant-scoped (and takes the lifecycle advisory
    lock); without it the caller is expected to be a restore/admin connection.
    """
    if org_id is not None:
        await advisory_lock(conn, f"lifecycle:{org_id}")
        rows = await fetchall(
            conn,
            """
            SELECT org_id, key_id, destroyed_at, reason
            FROM key_destroyed_audit
            WHERE org_id = %s
            ORDER BY destroyed_at, id
            """,
            (org_id,),
        )
    else:
        rows = await fetchall(
            conn,
            """
            SELECT org_id, key_id, destroyed_at, reason
            FROM key_destroyed_audit
            ORDER BY org_id, destroyed_at, id
            """,
        )
    replayed = 0
    for row in rows:
        replayed += await execute(
            conn,
            """
            UPDATE encryption_keys
            SET wrapped_key = NULL, status = 'destroyed',
                destroyed_at = %s, destroy_reason = %s
            WHERE org_id = %s AND id = %s AND status = 'active'
            """,
            (row["destroyed_at"], row["reason"], row["org_id"], row["key_id"]),
        )
    return {"audit_rows": len(rows), "keys_destroyed": replayed}


__all__ = ["replay_key_destructions"]
