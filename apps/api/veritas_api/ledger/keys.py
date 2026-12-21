"""Tenant data-encryption key management (DESIGN §5.3)."""

from __future__ import annotations

import uuid

from ..crypto import LocalKeyProvider, generate_data_key, wrap_event_key  # noqa: F401
from ..db import DbConnection, advisory_lock, execute, fetchone


async def get_or_create_tenant_dek(
    conn: DbConnection, org_id: uuid.UUID, key_provider: LocalKeyProvider
) -> bytes:
    """Return the active tenant DEK, creating it under an advisory lock if absent."""
    await advisory_lock(conn, f"tenant-dek:{org_id}")
    row = await fetchone(
        conn,
        """
        SELECT id, wrapped_key FROM encryption_keys
        WHERE org_id = %s AND kind = 'tenant' AND status = 'active'
        ORDER BY created_at DESC LIMIT 1
        """,
        (org_id,),
    )
    if row is not None:
        return key_provider.unwrap_tenant_dek(str(org_id), row["wrapped_key"])
    dek = generate_data_key()
    wrapped = key_provider.wrap_tenant_dek(str(org_id), dek)
    await execute(
        conn,
        """
        INSERT INTO encryption_keys (id, org_id, kind, wrapped_key, kek_id)
        VALUES (%s, %s, 'tenant', %s, %s)
        """,
        (uuid.uuid4(), org_id, wrapped, key_provider.kek_id),
    )
    return dek
