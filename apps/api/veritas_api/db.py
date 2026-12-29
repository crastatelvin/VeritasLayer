"""Async database access with tenant scoping.

Every tenant query runs on a connection where ``app.org_id`` is set, so the
forced-RLS policies in the migrations apply. Deployments connect as
``veritas_app``; local development and tests may connect as the owner and set
``VERITAS_DB_ROLE=veritas_app`` so ``SET ROLE`` enforces the same restrictions.
"""

from __future__ import annotations

import contextlib
import re
import uuid
from collections.abc import AsyncIterator, Mapping
from contextlib import asynccontextmanager
from typing import Any

import psycopg
from psycopg import sql
from psycopg.rows import dict_row
from psycopg_pool import AsyncConnectionPool

from .settings import Settings

DbRow = dict[str, Any]
DbParams = tuple[object, ...] | Mapping[str, object]
DbConnection = psycopg.AsyncConnection[DbRow]

_ROLE_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


async def connect(settings: Settings) -> DbConnection:
    """Open one async connection with dict rows."""
    return await psycopg.AsyncConnection.connect(settings.database_url, row_factory=dict_row)


async def reset_pool_connection(conn: DbConnection) -> None:
    """Clear session role/tenant state before a pooled connection is reused."""
    await execute(conn, "RESET ROLE")
    await conn.execute("SELECT set_config('app.org_id', '', false)")
    await conn.commit()


def create_pool(settings: Settings) -> AsyncConnectionPool[DbConnection]:
    """Create a lazy async connection pool for latency-sensitive paths."""
    return AsyncConnectionPool(
        settings.database_url,
        open=False,
        min_size=settings.db_pool_min,
        max_size=settings.db_pool_max,
        kwargs={"row_factory": dict_row},
        check=AsyncConnectionPool.check_connection,
        reset=reset_pool_connection,
        timeout=5.0,
        name="veritas-api",
    )


async def fetchone(conn: DbConnection, query: str, params: DbParams = ()) -> DbRow | None:
    async with conn.cursor() as cur:
        await cur.execute(query, params)
        return await cur.fetchone()


async def fetchall(conn: DbConnection, query: str, params: DbParams = ()) -> list[DbRow]:
    async with conn.cursor() as cur:
        await cur.execute(query, params)
        return list(await cur.fetchall())


async def execute(conn: DbConnection, query: str, params: DbParams = ()) -> int:
    async with conn.cursor() as cur:
        await cur.execute(query, params)
        return cur.rowcount


async def advisory_lock(conn: DbConnection, key: str) -> None:
    """Take a transaction-scoped advisory lock (released on commit/rollback)."""
    await fetchone(conn, "SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", (key,))


async def set_org(conn: DbConnection, org_id: uuid.UUID) -> None:
    """Bind the tenant for the rest of the session (RLS reads ``app.org_id``)."""
    await conn.execute("SELECT set_config('app.org_id', %s, false)", (str(org_id),))


async def apply_role(conn: DbConnection, settings: Settings) -> None:
    """Switch to the configured least-privilege runtime role for this session."""
    if not settings.db_role:
        return
    if not _ROLE_RE.match(settings.db_role):
        raise ValueError("VERITAS_DB_ROLE must be a simple role name")
    await conn.execute(sql.SQL("SET ROLE {}").format(sql.Identifier(settings.db_role)))


@asynccontextmanager
async def pooled_connection(
    pool: AsyncConnectionPool[DbConnection], settings: Settings
) -> AsyncIterator[DbConnection]:
    """Check out a pooled tenant connection switched to the runtime role.

    Transaction control belongs to the caller (the hot path commits its auth and
    audit steps explicitly and treats audit failures as non-fatal). Any open
    transaction is rolled back on exit, and the pool reset callback clears
    session role and tenant state before the connection is reused.
    """
    if pool.closed:
        await pool.open(wait=False)
    conn = await pool.getconn()
    try:
        try:
            await apply_role(conn, settings)
        except BaseException:
            with contextlib.suppress(Exception):
                await conn.rollback()
            raise
        yield conn
    except BaseException:
        with contextlib.suppress(Exception):
            await conn.rollback()
        raise
    finally:
        with contextlib.suppress(Exception):
            if (
                not conn.closed
                and conn.info.transaction_status != psycopg.pq.TransactionStatus.IDLE
            ):
                await conn.rollback()
        with contextlib.suppress(Exception):
            await pool.putconn(conn)


@asynccontextmanager
async def pooled_tenant(
    settings: Settings,
    pool: AsyncConnectionPool[DbConnection],
    *,
    org_id: uuid.UUID | None = None,
) -> AsyncIterator[DbConnection]:
    """Use a pooled connection scoped to one tenant, committing on success.

    Equivalent to tenant_connection without opening a fresh TCP/Postgres
    session per request; pooled connections are reset by the pool callback.
    """
    async with pooled_connection(pool, settings) as conn:
        if org_id is not None:
            await set_org(conn, org_id)
        yield conn
        if not conn.closed and conn.info.transaction_status != psycopg.pq.TransactionStatus.IDLE:
            await conn.commit()


@asynccontextmanager
async def tenant_connection(
    settings: Settings, *, org_id: uuid.UUID | None = None
) -> AsyncIterator[DbConnection]:
    """Connection scoped to one tenant, committed on success and rolled back on error."""
    conn = await connect(settings)
    try:
        await apply_role(conn, settings)
        if org_id is not None:
            await set_org(conn, org_id)
        yield conn
        await conn.commit()
    except BaseException:
        await conn.rollback()
        raise
    finally:
        await conn.close()
