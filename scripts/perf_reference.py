#!/usr/bin/env python3
"""Measure decision list/detail and search latency on reference-sized data.

Seeds a disposable organisation with synthetic projections (default 100,000
decisions in one project, the DESIGN §12.3 "hot window" reference size) and
then drives the public read API over HTTP with a real session cookie. This is a
development benchmark tool: it connects to the database as the configured
owner role only to seed and clean up rows, and registers a throwaway org via
the API. Never run it against production.

Usage:
    make dev-api
    uv run python scripts/perf_reference.py --assert
    uv run python scripts/perf_reference.py --decision-rows 100000 --requests 300 --json
"""

from __future__ import annotations

import argparse
import asyncio
import json
import math
import statistics
import sys
import time
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

import httpx
import psycopg
from psycopg.rows import dict_row

from veritas_api.settings import Settings

PASSWORD = "correct horse battery staple"  # noqa: S105 - harness account only
LIST_P99_TARGET_MS = 500.0
DETAIL_P99_TARGET_MS = 500.0
SEARCH_P99_TARGET_MS = 500.0


@dataclass
class Stats:
    latencies_ms: list[float]
    errors: int = 0
    sample_error: str | None = None


def _unique(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex[:12]}"


def _summary(samples: list[float]) -> dict[str, float | int]:
    if not samples:
        return {"count": 0, "p50_ms": 0.0, "p95_ms": 0.0, "p99_ms": 0.0, "mean_ms": 0.0}
    ordered = sorted(samples)
    p95 = ordered[max(0, math.ceil(0.95 * len(ordered)) - 1)]
    p99 = ordered[max(0, math.ceil(0.99 * len(ordered)) - 1)]
    return {
        "count": len(ordered),
        "p50_ms": round(statistics.median(ordered), 2),
        "p95_ms": round(p95, 2),
        "p99_ms": round(p99, 2),
        "mean_ms": round(statistics.fmean(ordered), 2),
    }


async def _register_owner(client: httpx.AsyncClient) -> dict[str, Any]:
    response = await client.post(
        "/v1/auth/register",
        json={
            "email": f"{_unique('perf')}@example.test",
            "password": PASSWORD,
            "name": "Perf Harness",
            "org_name": _unique("Perf Harness Org"),
        },
    )
    response.raise_for_status()
    return response.json()


async def _seed_reference_data(
    database_url: str, org_id: uuid.UUID, *, decision_rows: int
) -> dict[str, Any]:
    run = uuid.uuid4().hex[:8]
    agent_ids = [uuid.uuid4() for _ in range(10)]
    trace_ids = [f"trc_perf_{run}_{index:05d}" for index in range(200)]
    started = time.perf_counter()
    conn = await psycopg.AsyncConnection.connect(database_url, row_factory=dict_row)
    try:
        async with conn.transaction():
            await conn.execute("SELECT set_config('app.org_id', %s, true)", (str(org_id),))
            cur = await conn.execute(
                "SELECT id FROM projects WHERE org_id = %s ORDER BY created_at, id LIMIT 1",
                (org_id,),
            )
            project = await cur.fetchone()
            if project is None:
                raise RuntimeError("registered org has no project to seed")
            project_id = project["id"]

            for index, agent_id in enumerate(agent_ids):
                await conn.execute(
                    """
                    INSERT INTO agents (id, org_id, project_id, name, version, framework,
                                        risk_class)
                    VALUES (%s, %s, %s, %s, '1.0.0', 'perf-harness', %s)
                    """,
                    (
                        agent_id,
                        org_id,
                        project_id,
                        f"perf-agent-{run}-{index:02d}",
                        "high" if index % 2 == 0 else "standard",
                    ),
                )
            for index, trace_id in enumerate(trace_ids):
                await conn.execute(
                    """
                    INSERT INTO traces (org_id, project_id, agent_id, trace_id, name, status,
                                        started_at, ended_at)
                    VALUES (%s, %s, %s, %s, %s, 'ok', now() - (%s * interval '7 minutes'),
                            now() - (%s * interval '7 minutes') + interval '4 seconds')
                    """,
                    (
                        org_id,
                        project_id,
                        agent_ids[index % len(agent_ids)],
                        trace_id,
                        f"Reference claim workflow {index}",
                        index,
                        index,
                    ),
                )

            selective_token = f"zzperf{run}"
            await conn.execute(
                """
                INSERT INTO decisions (
                    org_id, project_id, agent_id, decision_id, trace_id, decision_type,
                    outcome, risk, status, summary, attributes, occurred_at
                )
                SELECT %(org_id)s,
                       %(project_id)s,
                       (%(agent_ids)s::uuid[])[1 + (g %% 10)],
                       'dec_perf_' || %(run)s || '_' || lpad(g::text, 7, '0'),
                       (%(trace_ids)s::text[])[1 + (g %% 200)],
                       (ARRAY['claim_denial', 'refund', 'approval'])[1 + (g %% 3)],
                       (ARRAY['deny', 'approve', 'escalate'])[1 + (g %% 3)],
                       (ARRAY['low', 'medium', 'high', 'critical', 'unknown'])[1 + (g %% 5)],
                       (ARRAY['recorded', 'approved', 'denied', 'pending_review', 'executed'])
                           [1 + (g %% 5)],
                       CASE WHEN g = %(decision_rows)s THEN %(selective)s
                            ELSE 'Reference decision ' || g || ' for claim ' || (g %% 1000)
                       END,
                       '{}'::jsonb,
                       now() - (g * interval '26 seconds')
                FROM generate_series(1, %(decision_rows)s) AS g
                """,
                {
                    "org_id": org_id,
                    "project_id": project_id,
                    "agent_ids": agent_ids,
                    "trace_ids": trace_ids,
                    "run": run,
                    "decision_rows": decision_rows,
                    "selective": (
                        f"Reference decision {selective_token} for claim {selective_token}"
                    ),
                },
            )
            await conn.execute(
                """
                INSERT INTO decision_evidence (org_id, decision_id, kind, label, source_event_id)
                SELECT org_id, decision_id, 'policy', 'Reference policy evaluation', NULL
                FROM decisions
                WHERE org_id = %s AND decision_id LIKE %s
                ORDER BY occurred_at DESC
                LIMIT 500
                """,
                (org_id, f"dec_perf_{run}_%"),
            )
    finally:
        await conn.close()
    # A one-shot 100k-row bulk insert is not steady state: without stats the
    # planner cannot see the new org's distribution, and the GIN fastupdate
    # pending list would be folded into the index by whichever search request
    # arrived first (a once-per-seed ~1 s stall). Stabilise in the background
    # before timing so endpoints are measured on their steady-state plans.
    async with await psycopg.AsyncConnection.connect(database_url, autocommit=True) as maint:
        for table in ("decisions", "traces", "agents"):
            await maint.execute(f"VACUUM (ANALYZE) {table}")
        for index in (
            "decisions_search_fts_idx",
            "traces_search_fts_idx",
            "agents_search_fts_idx",
        ):
            await maint.execute("SELECT gin_clean_pending_list(%s::regclass)", (index,))
    return {
        "project_id": project_id,
        "agent_id": agent_ids[0],
        "run": run,
        "selective_token": selective_token,
        "seeded_in_seconds": round(time.perf_counter() - started, 2),
    }


async def _drive(
    client: httpx.AsyncClient,
    *,
    method: str,
    path: str,
    params: dict[str, Any] | None,
    requests: int,
    concurrency: int,
) -> Stats:
    stats = Stats(latencies_ms=[])
    per_worker = max(1, requests // concurrency)
    remaining = requests - per_worker * concurrency

    async def worker(count: int) -> None:
        for _ in range(count):
            started = time.perf_counter()
            try:
                response = await client.request(method, path, params=params)
                elapsed = (time.perf_counter() - started) * 1000
                if response.status_code != 200:
                    stats.errors += 1
                    stats.sample_error = stats.sample_error or (
                        f"HTTP {response.status_code}: {response.text[:160]}"
                    )
                    continue
                stats.latencies_ms.append(elapsed)
            except httpx.HTTPError as exc:
                stats.errors += 1
                stats.sample_error = stats.sample_error or str(exc)

    counts = [per_worker] * concurrency
    counts[0] += remaining
    await asyncio.gather(*(worker(count) for count in counts))
    return stats


async def _measure(args: argparse.Namespace) -> dict[str, Any]:
    settings = Settings()
    started_at = datetime.now(UTC)
    async with httpx.AsyncClient(base_url=args.base_url, timeout=httpx.Timeout(120.0)) as client:
        identity = await _register_owner(client)
        org_id = uuid.UUID(identity["org"]["id"])
        seeded: dict[str, Any] | None = None
        try:
            seeded = await _seed_reference_data(
                settings.database_url, org_id, decision_rows=args.decision_rows
            )
            prefix = f"dec_perf_{seeded['run']}_"
            sample_ids = [
                f"{prefix}{index:07d}"
                for index in (
                    1,
                    37,
                    500,
                    1234,
                    5000,
                    20000,
                    50000,
                    75000,
                    max(1, args.decision_rows - 10),
                    args.decision_rows,
                )
            ]

            endpoints: list[tuple[str, str, dict[str, Any] | None, str]] = [
                ("decisions_list", "/v1/decisions", {"limit": 50}, "list"),
                (
                    "decisions_list_project",
                    "/v1/decisions",
                    {"limit": 50, "project_id": seeded["project_id"]},
                    "list",
                ),
                (
                    "decisions_list_agent",
                    "/v1/decisions",
                    {"limit": 50, "agent_id": seeded["agent_id"]},
                    "list",
                ),
                (
                    "decisions_list_status",
                    "/v1/decisions",
                    {"limit": 50, "status": "approved", "risk": "high"},
                    "list",
                ),
                (
                    "search_broad",
                    "/v1/search",
                    {"q": "reference", "limit": 50},
                    "search",
                ),
                (
                    "search_selective",
                    "/v1/search",
                    {"q": seeded["selective_token"], "limit": 50},
                    "search",
                ),
            ]

            results: dict[str, Any] = {}
            for name, path, params, _kind in endpoints:
                for _ in range(min(5, args.requests)):
                    response = await client.get(path, params=params)
                    response.raise_for_status()
                stats = await _drive(
                    client,
                    method="GET",
                    path=path,
                    params=params,
                    requests=args.requests,
                    concurrency=args.concurrency,
                )
                results[name] = {
                    **_summary(stats.latencies_ms),
                    "errors": stats.errors,
                    **({"sample_error": stats.sample_error} if stats.sample_error else {}),
                }

            if args.requests > 0:
                per_worker = max(1, args.requests // args.concurrency)

                async def detail_worker(count: int, worker_index: int) -> Stats:
                    local: list[float] = []
                    errors = 0
                    sample_error: str | None = None
                    for offset in range(count):
                        decision_id = sample_ids[(worker_index + offset) % len(sample_ids)]
                        started = time.perf_counter()
                        try:
                            response = await client.get(f"/v1/decisions/{decision_id}")
                            elapsed = (time.perf_counter() - started) * 1000
                            if response.status_code != 200:
                                errors += 1
                                sample_error = sample_error or (
                                    f"HTTP {response.status_code}: {response.text[:160]}"
                                )
                                continue
                            local.append(elapsed)
                        except httpx.HTTPError as exc:
                            errors += 1
                            sample_error = sample_error or str(exc)
                    return Stats(local, errors, sample_error)

                detail_stats = await asyncio.gather(
                    *(
                        detail_worker(
                            per_worker
                            + (args.requests - per_worker * args.concurrency if index == 0 else 0),
                            index,
                        )
                        for index in range(args.concurrency)
                    )
                )
                merged = Stats(latencies_ms=[])
                for part in detail_stats:
                    merged.latencies_ms.extend(part.latencies_ms)
                    merged.errors += part.errors
                    merged.sample_error = merged.sample_error or part.sample_error
                results["decision_detail"] = {
                    **_summary(merged.latencies_ms),
                    "errors": merged.errors,
                    **({"sample_error": merged.sample_error} if merged.sample_error else {}),
                }
            else:
                results["decision_detail"] = _summary([])

            targets = {
                "decisions_list": LIST_P99_TARGET_MS,
                "decisions_list_project": LIST_P99_TARGET_MS,
                "decisions_list_agent": LIST_P99_TARGET_MS,
                "decisions_list_status": LIST_P99_TARGET_MS,
                "decision_detail": DETAIL_P99_TARGET_MS,
                "search_broad": SEARCH_P99_TARGET_MS,
                "search_selective": SEARCH_P99_TARGET_MS,
            }
            checks = {
                name: {
                    "p99_ms": results[name]["p99_ms"],
                    "target_ms": target,
                    "ok": results[name]["errors"] == 0 and float(results[name]["p99_ms"]) < target,
                }
                for name, target in targets.items()
            }
            return {
                "date": started_at.isoformat(timespec="seconds"),
                "base_url": args.base_url,
                "decision_rows": args.decision_rows,
                "requests_per_endpoint": args.requests,
                "concurrency": args.concurrency,
                "seeded": seeded,
                "results": results,
                "targets": checks,
                "all_ok": all(check["ok"] for check in checks.values()),
            }
        finally:
            if not args.keep and seeded is not None:
                await _cleanup(settings.database_url, org_id, seeded["run"])


async def _cleanup(database_url: str, org_id: uuid.UUID, run: str) -> None:
    conn = await psycopg.AsyncConnection.connect(database_url, row_factory=dict_row)
    try:
        async with conn.transaction():
            await conn.execute("SELECT set_config('app.org_id', %s, true)", (str(org_id),))
            await conn.execute(
                "DELETE FROM decision_evidence WHERE org_id = %s AND decision_id LIKE %s",
                (org_id, f"dec_perf_{run}_%"),
            )
            await conn.execute(
                "DELETE FROM decisions WHERE org_id = %s AND decision_id LIKE %s",
                (org_id, f"dec_perf_{run}_%"),
            )
            await conn.execute(
                "DELETE FROM traces WHERE org_id = %s AND trace_id LIKE 'trc_perf_%%'", (org_id,)
            )
            await conn.execute(
                "DELETE FROM agents WHERE org_id = %s AND name LIKE 'perf-agent-%%'", (org_id,)
            )
            # Append-only ledger triggers reject DELETE and RESTRICT foreign keys
            # block org removal. Disable triggers only for these dependent rows,
            # then restore normal trigger/FK behavior before deleting the org.
            await conn.execute("SET LOCAL session_replication_role = replica")
            try:
                for statement in (
                    "DELETE FROM key_destroyed_audit WHERE org_id = %s",
                    "DELETE FROM ledger_anchors WHERE org_id = %s",
                    "DELETE FROM ledger_checkpoints WHERE org_id = %s",
                    "DELETE FROM ledger_idempotency WHERE org_id = %s",
                    "DELETE FROM ledger_events WHERE org_id = %s",
                    "DELETE FROM signing_keys WHERE org_id = %s",
                    "DELETE FROM encryption_keys WHERE org_id = %s",
                ):
                    await conn.execute(statement, (org_id,))
            finally:
                await conn.execute("SET LOCAL session_replication_role = origin")
            await conn.execute("DELETE FROM orgs WHERE id = %s", (org_id,))
            await conn.execute(
                """
                DELETE FROM users u
                WHERE u.email LIKE 'perf-%%@example.test'
                  AND NOT EXISTS (SELECT 1 FROM org_memberships m WHERE m.user_id = u.id)
                """
            )
        await conn.set_autocommit(True)
        for table in ("decision_evidence", "decisions", "traces", "agents"):
            await conn.execute(f"VACUUM (ANALYZE) {table}")
    except Exception as exc:  # pragma: no cover - cleanup diagnostics only
        print(f"cleanup failed for org {org_id}: {exc}", file=sys.stderr)
    finally:
        await conn.close()


def _print_human(report: dict[str, Any]) -> None:
    seeded = report["seeded"]
    print(
        f"Reference data: {report['decision_rows']} decisions in one project "
        f"(seeded in {seeded['seeded_in_seconds']} s)"
    )
    print(
        f"Requests per endpoint: {report['requests_per_endpoint']} "
        f"at concurrency {report['concurrency']}"
    )
    print(f"{'Endpoint':<24} {'p50 ms':>8} {'p95 ms':>8} {'p99 ms':>8} {'errors':>6}  status")
    print("-" * 76)
    for name, result in report["results"].items():
        check = report["targets"].get(name)
        status = "OK" if check and check["ok"] else "MISS"
        print(
            f"{name:<24} {result['p50_ms']:>8.1f} {result['p95_ms']:>8.1f} "
            f"{result['p99_ms']:>8.1f} {result['errors']:>6}  {status}"
        )
    print(f"All p99 targets met: {report['all_ok']}")


async def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    parser.add_argument("--decision-rows", type=int, default=100_000)
    parser.add_argument("--requests", type=int, default=200)
    parser.add_argument("--concurrency", type=int, default=8)
    parser.add_argument("--keep", action="store_true", help="keep the seeded org")
    parser.add_argument("--json", action="store_true", help="print raw JSON results")
    parser.add_argument("--assert", dest="assert_targets", action="store_true")
    args = parser.parse_args()
    if args.decision_rows < 1000:
        parser.error("--decision-rows must be at least 1000")
    if args.requests < 20:
        parser.error("--requests must be at least 20")
    report = await _measure(args)
    if args.json:
        print(json.dumps(report, indent=2, default=str))
    else:
        _print_human(report)
    if args.assert_targets and not report["all_ok"]:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
