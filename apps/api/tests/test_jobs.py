"""Tests for the durable job queue, worker and scheduler."""

from __future__ import annotations

import asyncio
import uuid

import psycopg
import pytest
from psycopg.rows import dict_row

from veritas_api.jobs import queue as job_queue
from veritas_api.jobs.scheduler import Scheduler, try_acquire
from veritas_api.jobs.worker import Worker


def _kind() -> str:
    """A unique job kind per test so leftover rows never interfere."""
    return f"test.{uuid.uuid4().hex[:12]}"


async def _fetch_job(conn, job_id):  # type: ignore[no-untyped-def]
    async with conn.cursor() as cur:
        await cur.execute(
            "SELECT status, attempts, locked_by, last_error FROM jobs WHERE id = %s", (job_id,)
        )
        return await cur.fetchone()


async def _connect(url: str) -> psycopg.AsyncConnection:
    return await psycopg.AsyncConnection.connect(url, row_factory=dict_row)


async def test_enqueue_claim_complete(async_db_conn) -> None:
    kind = _kind()
    job_id = await job_queue.enqueue(async_db_conn, kind, {"stream": "s1"})
    await async_db_conn.commit()

    job = await job_queue.claim(async_db_conn, "worker-a", kinds=(kind,))
    assert job is not None
    assert job["id"] == job_id
    assert job["payload"] == {"stream": "s1"}
    assert job["attempts"] == 1
    # A claimed job with a live lease is not claimable again.
    assert await job_queue.claim(async_db_conn, "worker-b", kinds=(kind,)) is None
    assert await job_queue.complete(async_db_conn, job_id, "worker-a") is True
    assert (await _fetch_job(async_db_conn, job_id))["status"] == "done"


async def test_skip_locked_between_workers(async_db_conn, migrated_test_db) -> None:
    kind = _kind()
    first = await job_queue.enqueue(async_db_conn, kind)
    second = await job_queue.enqueue(async_db_conn, kind)
    await async_db_conn.commit()

    other = await _connect(migrated_test_db)
    try:
        claimed_a = await job_queue.claim(async_db_conn, "worker-a", kinds=(kind,))
        claimed_b = await job_queue.claim(other, "worker-b", kinds=(kind,))
    finally:
        await other.close()
    assert {claimed_a["id"], claimed_b["id"]} == {first, second}


async def test_expired_lease_is_reclaimable(async_db_conn) -> None:
    kind = _kind()
    job_id = await job_queue.enqueue(async_db_conn, kind)
    await async_db_conn.commit()
    assert (await job_queue.claim(async_db_conn, "worker-a", kinds=(kind,)))["id"] == job_id

    async with async_db_conn.cursor() as cur:
        await cur.execute(
            "UPDATE jobs SET lease_expires_at = now() - interval '1 minute' WHERE id = %s",
            (job_id,),
        )
    reclaimed = await job_queue.claim(async_db_conn, "worker-b", kinds=(kind,))
    assert reclaimed["id"] == job_id
    assert reclaimed["attempts"] == 2


async def test_failure_backoff_and_dead_letter(async_db_conn) -> None:
    kind = _kind()
    job_id = await job_queue.enqueue(async_db_conn, kind, max_attempts=2)
    await async_db_conn.commit()

    await job_queue.claim(async_db_conn, "worker-a", kinds=(kind,))
    assert await job_queue.fail(async_db_conn, job_id, "worker-a", "boom") == "queued"
    row = await _fetch_job(async_db_conn, job_id)
    assert (row["status"], row["attempts"], row["locked_by"]) == ("queued", 1, None)
    assert row["last_error"] == "boom"

    # Backoff pushes run_at into the future: not claimable yet.
    assert await job_queue.claim(async_db_conn, "worker-a", kinds=(kind,)) is None
    async with async_db_conn.cursor() as cur:
        await cur.execute(
            "UPDATE jobs SET run_at = now() - interval '1 second' WHERE id = %s", (job_id,)
        )

    await job_queue.claim(async_db_conn, "worker-b", kinds=(kind,))
    assert await job_queue.fail(async_db_conn, job_id, "worker-b", "boom again") == "dead"
    assert (await _fetch_job(async_db_conn, job_id))["status"] == "dead"


async def test_heartbeat_and_wrong_worker(async_db_conn) -> None:
    kind = _kind()
    job_id = await job_queue.enqueue(async_db_conn, kind)
    await async_db_conn.commit()
    await job_queue.claim(async_db_conn, "worker-a", kinds=(kind,))

    assert await job_queue.heartbeat(async_db_conn, job_id, "worker-a", lease_seconds=300) is True
    assert await job_queue.heartbeat(async_db_conn, job_id, "worker-b") is False
    assert await job_queue.complete(async_db_conn, job_id, "worker-b") is False
    assert await job_queue.fail(async_db_conn, job_id, "worker-b", "nope") is None


async def test_enqueue_if_absent(async_db_conn) -> None:
    kind = _kind()
    first = await job_queue.enqueue_if_absent(async_db_conn, kind)
    second = await job_queue.enqueue_if_absent(async_db_conn, kind)
    assert first is not None and second is None

    job = await job_queue.claim(async_db_conn, "worker-a", kinds=(kind,))
    await job_queue.complete(async_db_conn, job["id"], "worker-a")
    assert await job_queue.enqueue_if_absent(async_db_conn, kind) is not None


async def test_worker_processes_jobs_and_records_failures(async_db_conn, api_settings) -> None:
    kind = _kind()
    seen: list[dict] = []

    async def handler(payload: dict) -> None:
        seen.append(payload)

    await job_queue.enqueue(async_db_conn, kind, {"value": 7})
    await async_db_conn.commit()

    worker = Worker(
        api_settings,
        {kind: handler},
        worker_id="test-worker",
        poll_interval_seconds=0.01,
        kinds=(kind,),
    )
    assert await worker.run_once() is True
    assert seen == [{"value": 7}]
    assert await worker.run_once() is False

    failing_kind = _kind()

    async def broken(payload: dict) -> None:
        raise RuntimeError("handler exploded")

    failed_id = await job_queue.enqueue(async_db_conn, failing_kind, max_attempts=1)
    await async_db_conn.commit()
    failing_worker = Worker(
        api_settings, {failing_kind: broken}, worker_id="test-worker", kinds=(failing_kind,)
    )
    assert await failing_worker.run_once() is True
    row = await _fetch_job(async_db_conn, failed_id)
    assert (row["status"], row["attempts"]) == ("dead", 1)
    assert "handler exploded" in row["last_error"]


async def test_worker_without_handler_fails_the_job(async_db_conn, api_settings) -> None:
    kind = _kind()
    job_id = await job_queue.enqueue(async_db_conn, kind, max_attempts=1)
    await async_db_conn.commit()
    worker = Worker(api_settings, {}, worker_id="test-worker", kinds=(kind,))
    assert await worker.run_once() is True
    row = await _fetch_job(async_db_conn, job_id)
    assert row["status"] == "dead"
    assert "no handler" in row["last_error"]


async def test_worker_stops_when_stop_is_set(api_settings) -> None:
    stop = asyncio.Event()
    stop.set()
    worker = Worker(api_settings, {}, worker_id="test-worker", poll_interval_seconds=0.01)
    await asyncio.wait_for(worker.run_forever(stop), timeout=5)


async def test_scheduler_leader_election(migrated_test_db: str) -> None:
    conn_a = await _connect(migrated_test_db)
    conn_b = await _connect(migrated_test_db)
    try:
        assert await try_acquire(conn_a) is True
        assert await try_acquire(conn_b) is False
        await conn_a.close()
        # Session-level advisory locks are released by the server when the
        # backend exits; under load that can trail the client-side close.
        for _ in range(100):
            if await try_acquire(conn_b):
                break
            await asyncio.sleep(0.01)
        else:
            raise AssertionError("scheduler leader lock was not released after close")
    finally:
        await conn_b.close()


async def test_scheduler_enqueues_periodic_jobs_once(async_db_conn, api_settings) -> None:
    async with async_db_conn.cursor() as cur:
        await cur.execute("DELETE FROM jobs WHERE kind = 'checkpoint.scan'")
    await async_db_conn.commit()

    scheduler = Scheduler(api_settings)
    await scheduler.enqueue_periodic(async_db_conn)
    await scheduler.enqueue_periodic(async_db_conn)
    async with async_db_conn.cursor() as cur:
        await cur.execute(
            """
            SELECT count(*) FROM jobs
            WHERE kind = 'checkpoint.scan' AND status IN ('queued', 'running')
            """
        )
        count = (await cur.fetchone())["count"]
    assert count == 1


async def test_enqueue_rejects_empty_kind(async_db_conn) -> None:
    with pytest.raises(psycopg.errors.CheckViolation):
        await job_queue.enqueue(async_db_conn, "")
    await async_db_conn.rollback()


async def test_enqueue_parameterizes_kind(async_db_conn) -> None:
    # SQL-looking text is stored literally; the jobs table is untouched.
    job_id = await job_queue.enqueue(async_db_conn, "x'); DROP TABLE jobs; --")
    assert (await _fetch_job(async_db_conn, job_id)) is not None
