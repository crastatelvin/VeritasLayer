#!/usr/bin/env python
"""End-to-end load, soak, evaluate and SSE harness against a running API (M4.8).

Start the API first (``make dev-api`` or uvicorn) and then, from the repo root:

    uv run python scripts/loadtest.py --scenario ingest --rate 200 --duration 15
    uv run python scripts/loadtest.py --scenario soak --rate 100 --duration 30
    uv run python scripts/loadtest.py --scenario ingest --rate 100 --duration 10 --fault-rate 0.2
    uv run python scripts/loadtest.py --scenario evaluate --rate 50 --duration 10
    uv run python scripts/loadtest.py --scenario sse --clients 5 --duration 10
    uv run python scripts/loadtest.py --scenario all --json

The ingest scenario reconciles against Postgres afterwards: the run fails if any
acknowledged event is missing, duplicated or breaks the hash chain. ``--fault-rate``
injects lost responses *after* the server processed the request; the client retries
with the same ``Idempotency-Key``, which exercises exactly-once acknowledgement.

Results are machine-dependent. Record measured numbers in ``docs/SCALING.md``.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import math
import random
import statistics
import sys
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import httpx
import psycopg

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "packages" / "verifier"))

from veritas_verify.events import verify_event_chain  # noqa: E402

PASSWORD = "correct horse battery staple"  # noqa: S105 - harness account only


def _unique(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex[:12]}"


def _iso(offset: float = 0.0) -> str:
    from datetime import UTC, datetime, timedelta

    return (datetime.now(UTC) + timedelta(seconds=offset)).isoformat(timespec="milliseconds")


def _summary(samples: list[float]) -> dict[str, float]:
    if not samples:
        return {"count": 0, "p50_ms": 0.0, "p95_ms": 0.0, "p99_ms": 0.0, "mean_ms": 0.0}
    ordered = sorted(samples)
    p95 = ordered[max(0, math.ceil(0.95 * len(ordered)) - 1)]
    p99 = ordered[max(0, math.ceil(0.99 * len(ordered)) - 1)]
    return {
        "count": len(samples),
        "p50_ms": round(statistics.median(ordered), 2),
        "p95_ms": round(p95, 2),
        "p99_ms": round(p99, 2),
        "mean_ms": round(statistics.fmean(ordered), 2),
    }


@dataclass
class Stats:
    latencies_ms: list[float] = field(default_factory=list)
    retries: int = 0
    errors: dict[str, int] = field(default_factory=dict)
    acked_events: int = 0
    acked_decisions: int = 0
    received_frames: int = 0

    def error(self, label: str) -> None:
        self.errors[label] = self.errors.get(label, 0) + 1

    def as_dict(self) -> dict[str, Any]:
        return {
            "latency": _summary(self.latencies_ms),
            "retries": self.retries,
            "errors": self.errors,
            "acked_events": self.acked_events,
            "acked_decisions": self.acked_decisions,
            "received_frames": self.received_frames,
        }


class FaultInjectingTransport(httpx.AsyncBaseTransport):
    """Forward the request, then sometimes drop the response (a lost reply).

    The server *did* commit the request; the client sees a timeout and retries the
    same Idempotency-Key. Data must not be lost or duplicated.
    """

    def __init__(self, inner: httpx.AsyncBaseTransport, rate: float, rng: random.Random) -> None:
        self.inner = inner
        self.rate = rate
        self.rng = rng

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        response = await self.inner.handle_async_request(request)
        if self.rate > 0 and self.rng.random() < self.rate:
            await response.aclose()
            raise httpx.ReadTimeout("injected lost response", request=request)
        return response


def _client(base_url: str, transport: httpx.AsyncBaseTransport | None = None) -> httpx.AsyncClient:
    return httpx.AsyncClient(
        base_url=base_url,
        transport=transport,
        timeout=httpx.Timeout(30.0),
    )


async def _csrf(client: httpx.AsyncClient) -> str:
    return client.cookies["vl_csrf"]


async def _setup(base_url: str) -> dict[str, Any]:
    """Register a user/org, create an ingest key and an evaluate key, return context."""
    owner = _client(base_url)
    email = f"{_unique('load')}@example.test"
    registered = await owner.post(
        "/v1/auth/register",
        json={
            "email": email,
            "password": PASSWORD,
            "name": "Load Harness",
            "org_name": _unique("Load Harness Org"),
        },
    )
    registered.raise_for_status()
    identity = registered.json()
    csrf = await _csrf(owner)

    ingest = await owner.post(
        "/v1/api-keys",
        json={"name": "load ingest", "scopes": ["ingest"]},
        headers={"X-VL-CSRF": csrf},
    )
    ingest.raise_for_status()
    evaluate = await owner.post(
        "/v1/api-keys",
        json={"name": "load evaluate", "scopes": ["policy:evaluate"]},
        headers={"X-VL-CSRF": csrf},
    )
    evaluate.raise_for_status()
    return {
        "owner": owner,
        "org_id": identity["org"]["id"],
        "org_slug": identity["org"]["slug"],
        "ingest_key": ingest.json()["key"],
        "evaluate_key": evaluate.json()["key"],
    }


def _ingest_body(agent: str, decisions: int, run_prefix: str, batch: str) -> dict[str, Any]:
    return {
        "agent": {
            "name": agent,
            "version": "1.0.0",
            "framework": "load-harness",
            "risk_class": "high",
        },
        "environment": "production",
        "trace": {
            "trace_id": uuid.uuid4().hex,
            "name": "load trace",
            "status": "ok",
            "started_at": _iso(),
            "ended_at": _iso(0.5),
        },
        "decisions": [
            {
                "decision_id": f"dec_{run_prefix}{batch}{index:06d}",
                "decision_type": "claim_denial",
                "outcome": "deny",
                "risk": "high",
                "summary": f"Load harness decision {index}.",
                "rationale": "Generated by scripts/loadtest.py.",
            }
            for index in range(decisions)
        ],
    }


async def _ingest_worker(
    args: argparse.Namespace,
    setup: dict[str, Any],
    agent: str,
    run_prefix: str,
    stats: Stats,
    deadline: float,
) -> None:
    transport = FaultInjectingTransport(
        httpx.AsyncHTTPTransport(),
        args.fault_rate,
        random.Random(),  # noqa: S311 - fault injection
    )
    async with _client(args.base_url, transport) as client:
        client.headers["Authorization"] = f"Bearer {setup['ingest_key']}"
        index = 0
        interval = args.decisions / args.rate * max(1, args.workers)
        while time.monotonic() < deadline:
            loop_started = time.monotonic()
            body = _ingest_body(agent, args.decisions, run_prefix, uuid.uuid4().hex[:6])
            index += 1
            key = uuid.uuid4().hex
            attempt = 0
            started = time.perf_counter()
            while True:
                try:
                    response = await client.post(
                        "/v1/ingest", json=body, headers={"Idempotency-Key": key}
                    )
                except httpx.HTTPError as exc:
                    if attempt >= args.max_retries:
                        stats.error(type(exc).__name__)
                        break
                    attempt += 1
                    stats.retries += 1
                    await asyncio.sleep(min(2.0, 0.1 * 2**attempt))
                    continue
                if response.status_code in (429, 500, 502, 503, 504) and attempt < args.max_retries:
                    retry_after = float(response.headers.get("retry-after", 0) or 0)
                    attempt += 1
                    stats.retries += 1
                    await asyncio.sleep(retry_after or min(2.0, 0.1 * 2**attempt))
                    continue
                if response.status_code != 201:
                    stats.error(f"HTTP {response.status_code}")
                    break
                stats.latencies_ms.append((time.perf_counter() - started) * 1000)
                receipts = response.json()["receipts"]
                stats.acked_events += len(receipts)
                stats.acked_decisions += len(body["decisions"])
                break
            elapsed = time.monotonic() - loop_started
            await asyncio.sleep(max(0.0, interval - elapsed))


async def _evaluate_worker(
    args: argparse.Namespace, setup: dict[str, Any], stats: Stats, deadline: float
) -> None:
    context = {
        "agent": {"name": "load-agent", "version": "1.0.0", "risk_class": "high"},
        "decision": {"type": "refund", "outcome": "refund", "amount_usd": 900.0},
        "environment": "production",
    }
    async with _client(args.base_url) as client:
        client.headers["Authorization"] = f"Bearer {setup['evaluate_key']}"
        interval = 1.0 / args.rate
        while time.monotonic() < deadline:
            loop_started = time.monotonic()
            started = time.perf_counter()
            response = await client.post("/v1/policies/evaluate", json={"context": context})
            if response.status_code == 200:
                stats.latencies_ms.append((time.perf_counter() - started) * 1000)
            else:
                stats.error(f"HTTP {response.status_code}")
            await asyncio.sleep(max(0.0, interval - (time.monotonic() - loop_started)))


async def _sse_client(
    args: argparse.Namespace,
    setup: dict[str, Any],
    stats: Stats,
    deadline: float,
) -> None:
    cookies = dict(setup["owner"].cookies)
    async with (
        httpx.AsyncClient(
            base_url=args.base_url, cookies=cookies, timeout=httpx.Timeout(60.0)
        ) as client,
        client.stream("GET", "/v1/stream", params={"after": 0}) as response,
    ):
        if response.status_code != 200:
            stats.error(f"HTTP {response.status_code}")
            return
        async for line in response.aiter_lines():
            if time.monotonic() >= deadline:
                return
            if line.startswith("data: "):
                stats.received_frames += 1


async def _reconcile(
    args: argparse.Namespace, setup: dict[str, Any], stats: Stats
) -> dict[str, Any]:
    """Compare acknowledged events with the ledger and verify every agent stream chain."""
    conn = await psycopg.AsyncConnection.connect(args.database_url)
    try:
        async with conn.cursor() as cur:
            await cur.execute(
                """
                SELECT stream_id, seq, envelope FROM ledger_events
                WHERE org_id = %s AND stream_id LIKE 'agent:%%'
                ORDER BY stream_id, seq
                """,
                (setup["org_id"],),
            )
            rows = await cur.fetchall()
            await cur.execute(
                "SELECT count(*) FROM decisions WHERE org_id = %s", (setup["org_id"],)
            )
            decision_count = (await cur.fetchone())[0]
    finally:
        await conn.close()
    by_stream: dict[str, dict[str, Any]] = {}
    for stream_id, seq, envelope in rows:
        entry = by_stream.setdefault(stream_id, {"seqs": [], "envelopes": []})
        entry["seqs"].append(seq)
        entry["envelopes"].append(envelope)
    chain_errors: list[str] = []
    duplicate_seqs = 0
    for stream_id, entry in by_stream.items():
        duplicate_seqs += len(entry["seqs"]) - len(set(entry["seqs"]))
        errors = verify_event_chain(entry["envelopes"])
        chain_errors.extend(f"{stream_id}: {error}" for error in errors)
    return {
        "streams": len(by_stream),
        "expected_events": stats.acked_events,
        "ledger_events": len(rows),
        "duplicate_seqs": duplicate_seqs,
        "expected_decisions": stats.acked_decisions,
        "decision_rows": decision_count,
        "chain_errors": chain_errors[:5],
        "ok": (
            len(rows) == stats.acked_events
            and duplicate_seqs == 0
            and decision_count == stats.acked_decisions
            and not chain_errors
        ),
    }


async def _run_ingest(
    args: argparse.Namespace, setup: dict[str, Any], result: dict[str, Any]
) -> None:
    stats = Stats()
    agent = _unique("load-agent").replace("-", "-")
    run_prefix = uuid.uuid4().hex[:8]
    setup["run_prefix"] = run_prefix
    deadline = time.monotonic() + args.duration
    started = time.monotonic()
    await asyncio.gather(
        *(
            _ingest_worker(args, setup, f"{agent}-{index}", run_prefix, stats, deadline)
            for index in range(args.workers)
        )
    )
    elapsed = time.monotonic() - started
    result["ingest"] = {
        **stats.as_dict(),
        "duration_s": round(elapsed, 2),
        "target_rate": args.rate,
        "achieved_rate": round(stats.acked_events / elapsed, 1) if elapsed else 0,
        "fault_rate": args.fault_rate,
        "workers": args.workers,
        "decisions_per_batch": args.decisions,
    }
    if not args.skip_reconcile:
        result["reconciliation"] = await _reconcile(args, setup, stats)


async def _run_evaluate(
    args: argparse.Namespace, setup: dict[str, Any], result: dict[str, Any]
) -> None:
    stats = Stats()
    deadline = time.monotonic() + args.duration
    await asyncio.gather(
        *(_evaluate_worker(args, setup, stats, deadline) for _ in range(args.workers))
    )
    result["evaluate"] = {
        **stats.as_dict(),
        "target_rate": args.rate,
        "workers": args.workers,
    }


async def _run_sse(args: argparse.Namespace, setup: dict[str, Any], result: dict[str, Any]) -> None:
    stats = Stats()
    deadline = time.monotonic() + args.duration
    await asyncio.gather(*(_sse_client(args, setup, stats, deadline) for _ in range(args.clients)))
    result["sse"] = {
        "clients": args.clients,
        "duration_s": args.duration,
        "received_frames": stats.received_frames,
        "errors": stats.errors,
    }


async def main_async(args: argparse.Namespace) -> dict[str, Any]:
    setup = await _setup(args.base_url)
    result: dict[str, Any] = {
        "base_url": args.base_url,
        "org_id": setup["org_id"],
        "org_slug": setup["org_slug"],
    }
    try:
        if args.scenario in ("ingest", "soak", "all"):
            await _run_ingest(args, setup, result)
        if args.scenario in ("evaluate", "all"):
            await _run_evaluate(args, setup, result)
        if args.scenario in ("sse", "all"):
            await _run_sse(args, setup, result)
    finally:
        await setup["owner"].aclose()
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    parser.add_argument(
        "--database-url",
        default="postgresql://127.0.0.1:55432/veritas_dev",
        help="Postgres URL for reconciliation (default: local dev database).",
    )
    parser.add_argument(
        "--scenario", choices=("ingest", "soak", "evaluate", "sse", "all"), default="ingest"
    )
    parser.add_argument(
        "--rate", type=float, default=200.0, help="Target events (or requests) per second."
    )
    parser.add_argument("--duration", type=float, default=15.0)
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--decisions", type=int, default=4, help="Decisions per ingest batch.")
    parser.add_argument("--clients", type=int, default=5, help="SSE clients.")
    parser.add_argument("--fault-rate", type=float, default=0.0, help="Fraction of lost responses.")
    parser.add_argument("--max-retries", type=int, default=5)
    parser.add_argument("--skip-reconcile", action="store_true")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()

    result = asyncio.run(main_async(args))
    if args.json:
        print(json.dumps(result, indent=2, default=str))
    else:
        print(f"VeritasLayer load harness → {result['base_url']} (org {result['org_slug']})")
        for scenario in ("ingest", "evaluate", "sse"):
            if scenario not in result:
                continue
            data = result[scenario]
            print(f"\n[{scenario}]")
            if "latency" in data:
                latency = data["latency"]
                print(
                    f"  requests={latency['count']}  p50={latency['p50_ms']}ms  "
                    f"p95={latency['p95_ms']}ms  p99={latency['p99_ms']}ms"
                )
                print(
                    f"  acked events={data.get('acked_events', 0)}  "
                    f"achieved={data.get('achieved_rate', 'n/a')} ev/s  "
                    f"retries={data.get('retries', 0)}  errors={data.get('errors')}"
                )
            else:
                print(f"  frames={data['received_frames']}  errors={data['errors']}")
        if "reconciliation" in result:
            reconciliation = result["reconciliation"]
            print(
                f"\n[reconciliation] events {reconciliation['ledger_events']}/"
                f"{reconciliation['expected_events']}, decisions "
                f"{reconciliation['decision_rows']}/{reconciliation['expected_decisions']}, "
                f"duplicate seqs={reconciliation['duplicate_seqs']}, "
                f"chain errors={len(reconciliation['chain_errors'])}, ok={reconciliation['ok']}"
            )
    reconciled = result.get("reconciliation")
    return 0 if reconciled is None or reconciled["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
