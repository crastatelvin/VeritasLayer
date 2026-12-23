"""Durable Postgres job queue with leases, backoff and dead-lettering.

Workers claim one job at a time with ``FOR UPDATE SKIP LOCKED`` inside a short
transaction, then run the handler outside it. A lease with heartbeat expiry means
a crashed worker's job becomes claimable again; attempts are bounded and failed
jobs back off exponentially into ``dead``.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, cast

from psycopg.types.json import Jsonb

from ..db import DbConnection, DbRow, execute, fetchone


async def enqueue(
    conn: DbConnection,
    kind: str,
    payload: dict[str, Any] | None = None,
    *,
    max_attempts: int = 5,
    run_at: datetime | None = None,
) -> uuid.UUID:
    """Queue a job, optionally not before ``run_at`` (SLA timers, retries)."""
    row = await fetchone(
        conn,
        """
        INSERT INTO jobs (kind, payload, max_attempts, run_at)
        VALUES (%s, %s, %s, COALESCE(%s, now()))
        RETURNING id
        """,
        (kind, Jsonb(payload or {}), max_attempts, run_at),
    )
    assert row is not None
    return cast(uuid.UUID, row["id"])


async def enqueue_if_absent(
    conn: DbConnection,
    kind: str,
    payload: dict[str, Any] | None = None,
    *,
    max_attempts: int = 5,
) -> uuid.UUID | None:
    """Enqueue only when no queued/running job of this kind exists (scheduler use).

    Callers hold the scheduler leader lock, so the check-then-insert is not racy.
    """
    existing = await fetchone(
        conn,
        "SELECT id FROM jobs WHERE kind = %s AND status IN ('queued', 'running') LIMIT 1",
        (kind,),
    )
    if existing is not None:
        return None
    return await enqueue(conn, kind, payload, max_attempts=max_attempts)


async def enqueue_if_due(
    conn: DbConnection,
    kind: str,
    interval_seconds: float,
    payload: dict[str, Any] | None = None,
    *,
    max_attempts: int = 5,
) -> uuid.UUID | None:
    """Enqueue when no queued/running job exists and the latest finished run is old.

    Used by the scheduler for periodic jobs whose configured interval is longer
    than the scheduler tick (for example hourly retention expiry).
    """
    existing = await fetchone(
        conn,
        """
        SELECT id FROM jobs
        WHERE kind = %s
          AND (
              status IN ('queued', 'running')
              OR (status IN ('done', 'dead') AND updated_at > now() - make_interval(secs => %s))
          )
        LIMIT 1
        """,
        (kind, float(interval_seconds)),
    )
    if existing is not None:
        return None
    return await enqueue(conn, kind, payload, max_attempts=max_attempts)


async def claim(
    conn: DbConnection,
    worker_id: str,
    *,
    lease_seconds: int = 120,
    kinds: tuple[str, ...] | None = None,
) -> DbRow | None:
    """Claim the oldest runnable job (or one with an expired lease) for this worker."""
    kind_list = list(kinds) if kinds else None
    return await fetchone(
        conn,
        """
        WITH candidate AS (
            SELECT id FROM jobs
            WHERE attempts < max_attempts
              AND (%s::text[] IS NULL OR kind = ANY(%s))
              AND (
                  (status = 'queued' AND run_at <= now())
                  OR (status = 'running' AND lease_expires_at < now())
              )
            ORDER BY run_at, id
            FOR UPDATE SKIP LOCKED
            LIMIT 1
        )
        UPDATE jobs SET
            status = 'running',
            locked_by = %s,
            locked_at = now(),
            lease_expires_at = now() + make_interval(secs => %s),
            attempts = attempts + 1,
            updated_at = now()
        FROM candidate
        WHERE jobs.id = candidate.id
        RETURNING jobs.id, jobs.kind, jobs.payload, jobs.attempts, jobs.max_attempts
        """,
        (kind_list, kind_list, worker_id, lease_seconds),
    )


async def heartbeat(
    conn: DbConnection, job_id: uuid.UUID, worker_id: str, *, lease_seconds: int = 120
) -> bool:
    updated = await execute(
        conn,
        """
        UPDATE jobs SET lease_expires_at = now() + make_interval(secs => %s), updated_at = now()
        WHERE id = %s AND locked_by = %s AND status = 'running'
        """,
        (lease_seconds, job_id, worker_id),
    )
    return updated == 1


async def complete(conn: DbConnection, job_id: uuid.UUID, worker_id: str) -> bool:
    updated = await execute(
        conn,
        """
        UPDATE jobs SET status = 'done', locked_by = NULL, locked_at = NULL,
                        lease_expires_at = NULL, updated_at = now()
        WHERE id = %s AND locked_by = %s AND status = 'running'
        """,
        (job_id, worker_id),
    )
    return updated == 1


async def fail(
    conn: DbConnection,
    job_id: uuid.UUID,
    worker_id: str,
    error: str,
    *,
    backoff_base_seconds: int = 5,
    max_backoff_seconds: int = 3600,
) -> str | None:
    """Record a failure: retry with exponential backoff, or dead-letter. Returns the new status."""
    row = await fetchone(
        conn,
        """
        UPDATE jobs SET
            status = CASE WHEN attempts >= max_attempts THEN 'dead' ELSE 'queued' END,
            run_at = CASE
                WHEN attempts >= max_attempts THEN run_at
                ELSE now() + make_interval(secs => LEAST(
                    %s::double precision,
                    %s::double precision * power(2, attempts - 1)
                ))
            END,
            last_error = %s,
            locked_by = NULL,
            locked_at = NULL,
            lease_expires_at = NULL,
            updated_at = now()
        WHERE id = %s AND locked_by = %s AND status = 'running'
        RETURNING status
        """,
        (max_backoff_seconds, backoff_base_seconds, error[:2000], job_id, worker_id),
    )
    return row["status"] if row is not None else None
