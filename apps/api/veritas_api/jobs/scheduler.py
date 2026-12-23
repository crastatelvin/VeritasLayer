"""Single-leader scheduler: one worker enqueues periodic jobs.

Leadership is a session-level Postgres advisory lock held by a dedicated
connection for the worker's lifetime; if the leader dies the lock is released
and another worker takes over on its next attempt.
"""

from __future__ import annotations

import asyncio
import contextlib
from typing import Any

from ..db import connect, fetchone
from ..log import get_logger
from ..settings import Settings
from .handlers import CHECKPOINT_SCAN, RETENTION_EXPIRE
from .queue import enqueue_if_absent, enqueue_if_due

log = get_logger("scheduler")

SCHEDULER_LOCK_KEY = "vl:scheduler"
SCHEDULED_KINDS = (CHECKPOINT_SCAN, RETENTION_EXPIRE)


async def try_acquire(conn: Any) -> bool:
    row = await fetchone(
        conn,
        "SELECT pg_try_advisory_lock(hashtextextended(%s, 0)) AS locked",
        (SCHEDULER_LOCK_KEY,),
    )
    return bool(row and row["locked"])


class Scheduler:
    """Enqueues periodic jobs while this process holds the leader lock."""

    def __init__(self, settings: Settings, *, interval_seconds: float = 10.0) -> None:
        self.settings = settings
        self.interval_seconds = interval_seconds

    async def enqueue_periodic(self, conn: Any) -> None:
        intervals = {RETENTION_EXPIRE: self.settings.retention_job_interval_seconds}
        for kind in SCHEDULED_KINDS:
            interval = intervals.get(kind)
            if interval is None:
                await enqueue_if_absent(conn, kind)
            else:
                await enqueue_if_due(conn, kind, interval)

    async def run_forever(self, stop: asyncio.Event) -> None:
        conn = await connect(self.settings)
        is_leader = False
        try:
            while not stop.is_set():
                if not is_leader:
                    is_leader = await try_acquire(conn)
                    if is_leader:
                        log.info("scheduler became leader", extra={"event": "scheduler_leader"})
                if is_leader:
                    await self.enqueue_periodic(conn)
                await conn.commit()
                with contextlib.suppress(TimeoutError):
                    await asyncio.wait_for(stop.wait(), timeout=self.interval_seconds)
        finally:
            await conn.close()
