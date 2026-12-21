"""Durable background worker (``vl-worker``).

Claims one job at a time from the Postgres queue, runs its handler outside the
claim transaction, and records success or failure (retry with backoff / dead).
A lease means a crashed worker's job is reclaimed after expiry.
"""

from __future__ import annotations

import asyncio
import contextlib
import os
import signal
import socket
import uuid
from collections.abc import Awaitable, Callable
from typing import Any

from ..db import tenant_connection
from ..log import configure_logging, get_logger
from ..metrics import JOBS_PROCESSED_TOTAL
from ..settings import Settings, get_settings
from .handlers import default_handlers
from .queue import claim, complete, fail

JobHandler = Callable[[dict[str, Any]], Awaitable[None]]

log = get_logger("worker")


class Worker:
    """Processes jobs from the queue until stopped."""

    def __init__(
        self,
        settings: Settings,
        handlers: dict[str, JobHandler],
        *,
        worker_id: str | None = None,
        lease_seconds: int = 120,
        poll_interval_seconds: float = 1.0,
        kinds: tuple[str, ...] | None = None,
    ) -> None:
        self.settings = settings
        self.handlers = handlers
        self.worker_id = worker_id or f"{socket.gethostname()}:{os.getpid()}:{uuid.uuid4().hex[:8]}"
        self.lease_seconds = lease_seconds
        self.poll_interval_seconds = poll_interval_seconds
        self.kinds = kinds

    async def run_once(self) -> bool:
        """Claim and process at most one job. Returns True if a job was processed."""
        async with tenant_connection(self.settings) as conn:
            job = await claim(
                conn, self.worker_id, lease_seconds=self.lease_seconds, kinds=self.kinds
            )
        if job is None:
            return False

        handler = self.handlers.get(job["kind"])
        try:
            if handler is None:
                raise LookupError(f"no handler for job kind {job['kind']!r}")
            await handler(job["payload"])
        except Exception as exc:
            async with tenant_connection(self.settings) as conn:
                status = await fail(conn, job["id"], self.worker_id, f"{type(exc).__name__}: {exc}")
            JOBS_PROCESSED_TOTAL.labels(kind=job["kind"], result=status or "unknown").inc()
            log.exception(
                "job failed",
                extra={"event": "job_failed", "job_id": str(job["id"]), "kind": job["kind"]},
            )
        else:
            async with tenant_connection(self.settings) as conn:
                await complete(conn, job["id"], self.worker_id)
            JOBS_PROCESSED_TOTAL.labels(kind=job["kind"], result="done").inc()
        return True

    async def run_forever(self, stop: asyncio.Event) -> None:
        while not stop.is_set():
            processed = await self.run_once()
            if not processed:
                with contextlib.suppress(TimeoutError):
                    await asyncio.wait_for(stop.wait(), timeout=self.poll_interval_seconds)


async def _run(stop: asyncio.Event) -> None:
    settings = get_settings()
    configure_logging(settings.log_level)
    from .scheduler import Scheduler

    worker = Worker(settings, default_handlers(settings))
    scheduler = Scheduler(settings)
    await asyncio.gather(worker.run_forever(stop), scheduler.run_forever(stop))


def main() -> None:
    """Entry point for ``vl-worker``."""
    stop = asyncio.Event()
    loop = asyncio.new_event_loop()
    for signum in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(signum, stop.set)
    try:
        loop.run_until_complete(_run(stop))
    finally:
        loop.close()


if __name__ == "__main__":
    main()
