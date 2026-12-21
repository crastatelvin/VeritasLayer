"""Async database access with tenant scoping.

Every tenant query runs on a connection where ``app.org_id`` is set, so the
forced-RLS policies in the migrations apply. Deployments connect as
``veritas_app``; local development and tests may connect as the owner and set
``VERITAS_DB_ROLE=veritas_app`` so ``SET ROLE`` enforces the same restrictions.
"""

from __future__ import annotations

import re
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

import psycopg
from psycopg import sql
from psycopg.rows import dict_row

from .settings import Settings

DbRow = dict[str, Any]
DbConnection = psycopg.AsyncConnection[DbRow]

_ROLE_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


async def connect(settings: Settings) -> DbConnection:
    """Open one async connection with dict rows."""
    return await psycopg.AsyncConnection.connect(settings.database_url, row_factory=dict_row)


async def fetchone(conn: DbConnection, query: str, params: tuple[object, ...] = ()) -> DbRow | None:
    async with conn.cursor() as cur:
        await cur.execute(query, params)
        return await cur.fetchone()


async def fetchall(conn: DbConnection, query: str, params: tuple[object, ...] = ()) -> list[DbRow]:
    async with conn.cursor() as cur:
        await cur.execute(query, params)
        return list(await cur.fetchall())


async def execute(conn: DbConnection, query: str, params: tuple[object, ...] = ()) -> int:
    async with conn.cursor() as cur:
        await cur.execute(query, params)
        return cur.rowcount


async def advisory_lock(conn: DbConnection, key: str) -> None:
    """Take a transaction-scoped advisory lock (released on commit/rollback)."""
    await fetchone(conn, "SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", (key,))


async def set_org(conn: DbConnection, org_id: uuid.UUID) -> None:
    """Bind the tenant for the rest of the session (RLS reads ``app.org_id``)."""
    await conn.execute("SELECT set_config('app.org_id', %s, false)", (str(org_id),))


@asynccontextmanager
async def tenant_connection(
    settings: Settings, *, org_id: uuid.UUID | None = None
) -> AsyncIterator[DbConnection]:
    """Connection scoped to one tenant, committed on success and rolled back on error."""
    conn = await connect(settings)
    try:
        if settings.db_role:
            if not _ROLE_RE.match(settings.db_role):
                raise ValueError("VERITAS_DB_ROLE must be a simple role name")
            await conn.execute(sql.SQL("SET ROLE {}").format(sql.Identifier(settings.db_role)))
        if org_id is not None:
            await set_org(conn, org_id)
        yield conn
        await conn.commit()
    except BaseException:
        await conn.rollback()
        raise
    finally:
        await conn.close()
