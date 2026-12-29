"""Fault injection: failures acknowledge nothing and retries never duplicate events."""

from __future__ import annotations

import uuid

import httpx
import psycopg
import pytest

from veritas_api.jobs.queue import claim, enqueue
from veritas_api.jobs.worker import Worker
from veritas_api.storage import LocalFSStore, ObjectHashMismatch

from .helpers import ingest as _ingest
from .helpers import ingest_auth as _ingest_auth
from .helpers import ingest_body as _ingest_body


async def _counts(db_conn, org_id: str) -> tuple[int, int, int]:  # type: ignore[no-untyped-def]
    with db_conn.cursor() as cur:
        result = []
        cur.execute(
            "SELECT count(*) FROM ledger_events WHERE org_id = %s AND payload_ref IS NOT NULL",
            (org_id,),
        )
        result.append(cur.fetchone()[0])
        for table in ("encryption_keys", "ledger_idempotency"):
            cur.execute(f"SELECT count(*) FROM {table} WHERE org_id = %s", (org_id,))  # noqa: S608
            result.append(cur.fetchone()[0])
    return tuple(result)  # type: ignore[return-value]


async def test_object_store_failure_acknowledges_nothing_and_retry_is_clean(
    api_client: httpx.AsyncClient, db_conn, monkeypatch
) -> None:
    user, key = await _ingest_auth(api_client)
    org_id = user["org"]["id"]
    agent = f"fault-object-{uuid.uuid4().hex[:8]}"
    idempotency_key = uuid.uuid4().hex

    state = {"fail": True}
    real_put_many = LocalFSStore.put_many_or_verify

    def flaky_put_many(self, items):  # type: ignore[no-untyped-def]
        if state["fail"]:
            # Leave one durable orphan behind before reporting the disk failure.
            real_put_many(self, items[:1])
            raise OSError("simulated disk full")
        return real_put_many(self, items)

    monkeypatch.setattr(LocalFSStore, "put_many_or_verify", flaky_put_many)
    failed = await _ingest(
        api_client, key["key"], _ingest_body(agent), idempotency_key=idempotency_key
    )
    assert failed.status_code == 503
    assert failed.json()["code"] == "provider_unavailable"
    assert await _counts(db_conn, org_id) == (0, 0, 0)

    state["fail"] = False
    retried = await _ingest(
        api_client, key["key"], _ingest_body(agent), idempotency_key=idempotency_key
    )
    assert retried.status_code == 201, retried.text
    assert [receipt["seq"] for receipt in retried.json()["receipts"]] == [1, 2, 3, 4]
    with db_conn.cursor() as cur:
        cur.execute(
            """
            SELECT count(*), count(DISTINCT event_id) FROM ledger_events
            WHERE org_id = %s AND payload_ref IS NOT NULL
            """,
            (org_id,),
        )
        assert cur.fetchone() == (4, 4)


async def test_object_hash_mismatch_is_an_integrity_failure(
    api_client: httpx.AsyncClient, db_conn, monkeypatch
) -> None:
    user, key = await _ingest_auth(api_client)
    org_id = user["org"]["id"]
    agent = f"fault-hash-{uuid.uuid4().hex[:8]}"

    def mismatched(self, items):  # type: ignore[no-untyped-def]
        raise ObjectHashMismatch("existing object content differs")

    monkeypatch.setattr(LocalFSStore, "put_many_or_verify", mismatched)
    failed = await _ingest(api_client, key["key"], _ingest_body(agent))
    assert failed.status_code == 500
    assert failed.json()["code"] == "internal_error"
    assert await _counts(db_conn, org_id) == (0, 0, 0)


async def test_database_failure_mid_batch_rolls_back_everything(
    api_client: httpx.AsyncClient, db_conn, monkeypatch
) -> None:
    from veritas_api.ingest import service as ingest_service

    user, key = await _ingest_auth(api_client)
    org_id = user["org"]["id"]
    agent = f"fault-db-{uuid.uuid4().hex[:8]}"
    idempotency_key = uuid.uuid4().hex

    state = {"fail": True}
    real_fetchone = ingest_service.fetchone

    async def failing_fetchone(conn, query, params=()):  # type: ignore[no-untyped-def]
        if state["fail"] and "INSERT INTO ledger_events" in query:
            raise psycopg.OperationalError("simulated connection loss")
        return await real_fetchone(conn, query, params)

    monkeypatch.setattr(ingest_service, "fetchone", failing_fetchone)
    failed = await _ingest(
        api_client, key["key"], _ingest_body(agent), idempotency_key=idempotency_key
    )
    assert failed.status_code == 500
    assert await _counts(db_conn, org_id) == (0, 0, 0)

    state["fail"] = False
    retried = await _ingest(
        api_client, key["key"], _ingest_body(agent), idempotency_key=idempotency_key
    )
    assert retried.status_code == 201, retried.text
    with db_conn.cursor() as cur:
        cur.execute(
            """
            SELECT count(*), count(DISTINCT event_id), max(seq)
            FROM ledger_events WHERE org_id = %s AND payload_ref IS NOT NULL
            """,
            (org_id,),
        )
        assert cur.fetchone() == (4, 4, 4)


async def test_worker_crash_lease_is_reclaimed_and_runs_once(async_db_conn, api_settings) -> None:
    kind = f"fault.{uuid.uuid4().hex[:12]}"
    executions: list[dict] = []

    async def handler(payload: dict) -> None:
        executions.append(payload)

    job_id = await enqueue(async_db_conn, kind, {"n": 1})
    await async_db_conn.commit()

    # A worker claims the job and dies before running it.
    claimed = await claim(async_db_conn, "crashed-worker", kinds=(kind,))
    assert claimed["id"] == job_id
    await async_db_conn.commit()
    async with async_db_conn.cursor() as cur:
        await cur.execute(
            "UPDATE jobs SET lease_expires_at = now() - interval '1 minute' WHERE id = %s",
            (job_id,),
        )
    await async_db_conn.commit()

    healthy = Worker(api_settings, {kind: handler}, worker_id="healthy-worker", kinds=(kind,))
    assert await healthy.run_once() is True
    assert executions == [{"n": 1}]

    async with async_db_conn.cursor() as cur:
        await cur.execute("SELECT status FROM jobs WHERE id = %s", (job_id,))
        assert (await cur.fetchone())["status"] == "done"


async def test_notify_is_a_wakeup_not_durability(
    api_client: httpx.AsyncClient, migrated_test_db: str, db_conn
) -> None:
    listener = psycopg.connect(migrated_test_db, autocommit=True)
    try:
        listener.execute("LISTEN vl_events")
        user, key = await _ingest_auth(api_client)
        agent = f"notify-{uuid.uuid4().hex[:8]}"
        assert (await _ingest(api_client, key["key"], _ingest_body(agent))).status_code == 201

        notifications = listener.notifies(timeout=5, stop_after=1)
        payload = next(notifications).payload
        notifications.close()
        project_id, _, global_seq = payload.partition(":")
        with db_conn.cursor() as cur:
            cur.execute("SELECT id FROM projects WHERE org_id = %s", (user["org"]["id"],))
            assert project_id == str(cur.fetchone()[0])
        assert int(global_seq) >= 1

        # Dropping the notification changes nothing: a reconnecting client replays
        # from the cursor because rows are always read from Postgres.
        events = (
            await api_client.get(
                "/v1/ledger/events", params={"stream_id": f"agent:{agent}:production"}
            )
        ).json()["items"]
        assert len(events) == 4
    finally:
        listener.close()


@pytest.mark.parametrize("method", ["GET", "POST"])
async def test_unhandled_exception_returns_problem_with_request_id(
    api_client: httpx.AsyncClient, method: str
) -> None:
    # Unknown routes still return RFC 9457 with a request id (no internals).
    response = await api_client.request(method, "/v1/does-not-exist")
    assert response.status_code in (404, 405)
    assert response.json()["request_id"]
