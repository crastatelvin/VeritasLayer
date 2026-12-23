#!/usr/bin/env python
"""Backup -> restore -> verify drill with RTO evidence (M4.9).

    uv run python scripts/restore_drill.py [--source-url URL] [--target-db NAME] [--keep]

Steps: take a real backup (scripts/backup.sh), restore it into a scratch
database (scripts/restore.sh, which also replays key destructions), compare row
counts, verify every ledger stream's hash chain, then simulate an old backup that
still contained a destroyed key and prove the audit replay destroys it again.
Prints a JSON report and exits non-zero on any mismatch.

RPO: this drill restores a backup taken seconds earlier. Real RPO is set by the
backup/WAL cadence in the deployment (docs/RUNBOOK.md); RTO is measured here.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

import psycopg
from psycopg.rows import dict_row

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "apps" / "api"))

from veritas_api.data_lifecycle.restore import replay_key_destructions  # noqa: E402
from veritas_verify.events import verify_event_chain  # noqa: E402

CHECKED_TABLES = (
    "orgs",
    "users",
    "org_memberships",
    "projects",
    "agents",
    "traces",
    "spans",
    "decisions",
    "ledger_events",
    "encryption_keys",
    "key_destroyed_audit",
    "approvals",
    "incidents",
    "policies",
    "evidence_exports",
    "dsar_requests",
    "legal_holds",
    "webhooks",
    "webhook_deliveries",
    "usage_meters",
)


def _database_url(url: str, database: str) -> str:
    parts = urlsplit(url)
    return urlunsplit(parts._replace(path=f"/{database}"))


def _counts(url: str) -> dict[str, int]:
    counts: dict[str, int] = {}
    with psycopg.connect(url) as conn, conn.cursor() as cur:
        for table in CHECKED_TABLES:
            cur.execute(f"SELECT count(*) FROM {table}")  # noqa: S608 - fixed list
            counts[table] = cur.fetchone()[0]
    return counts


def _verify_chains(url: str) -> dict[str, object]:
    streams = 0
    events = 0
    errors: list[str] = []
    with psycopg.connect(url) as conn, conn.cursor() as cur:
        cur.execute(
            "SELECT DISTINCT org_id, stream_id FROM ledger_events ORDER BY org_id, stream_id"
        )
        scopes = cur.fetchall()
        for org_id, stream_id in scopes:
            cur.execute(
                """
                SELECT envelope FROM ledger_events
                WHERE org_id = %s AND stream_id = %s ORDER BY seq
                """,
                (org_id, stream_id),
            )
            envelopes = [row[0] for row in cur.fetchall()]
            streams += 1
            events += len(envelopes)
            errors.extend(
                f"{org_id}/{stream_id}: {error}" for error in verify_event_chain(envelopes)
            )
    return {"streams": streams, "events": events, "errors": errors[:5], "ok": not errors}


def _resurrect_one_destroyed_key(url: str) -> dict[str, object] | None:
    """Simulate an old backup by making one destroyed key active again, then replay."""
    with psycopg.connect(url) as conn, conn.cursor() as cur:
        cur.execute(
            """
            SELECT a.key_id, a.destroyed_at, a.reason, k.org_id
            FROM key_destroyed_audit a
            JOIN encryption_keys k ON k.id = a.key_id AND k.org_id = a.org_id
            WHERE k.status = 'destroyed'
            ORDER BY a.created_at, a.id LIMIT 1
            """
        )
        row = cur.fetchone()
        if row is None:
            return None
        key_id, destroyed_at, reason, org_id = row
        cur.execute(
            "ALTER TABLE encryption_keys DISABLE TRIGGER encryption_keys_guard_update_delete"
        )
        try:
            cur.execute(
                """
                UPDATE encryption_keys
                SET wrapped_key = '\\x00112233'::bytea, status = 'active',
                    destroyed_at = NULL, destroy_reason = NULL
                WHERE id = %s
                """,
                (key_id,),
            )
        finally:
            cur.execute(
                "ALTER TABLE encryption_keys ENABLE TRIGGER encryption_keys_guard_update_delete"
            )
        conn.commit()

    async def _replay() -> dict[str, object]:
        conn = await psycopg.AsyncConnection.connect(url, row_factory=dict_row)
        try:
            summary = await replay_key_destructions(conn, org_id=org_id)
            await conn.commit()
            return summary
        finally:
            await conn.close()

    summary = asyncio.run(_replay())

    with psycopg.connect(url) as conn, conn.cursor() as cur:
        cur.execute(
            "SELECT status, wrapped_key, destroy_reason, destroyed_at "
            "FROM encryption_keys WHERE id = %s",
            (key_id,),
        )
        status, wrapped, restored_reason, restored_at = cur.fetchone()
    return {
        "key_id": str(key_id),
        "audit_reason": reason,
        "audit_destroyed_at": destroyed_at.isoformat(),
        "replay": summary,
        "status": status,
        "wrapped_key_is_null": wrapped is None,
        "reason_matches_audit": restored_reason == reason,
        "destroyed_at_matches_audit": restored_at == destroyed_at,
        "ok": status == "destroyed" and wrapped is None and restored_reason == reason,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--source-url",
        default="postgresql://127.0.0.1:55432/veritas_dev",
        help="Database to back up.",
    )
    parser.add_argument("--target-db", default="veritas_restore_drill")
    parser.add_argument("--keep", action="store_true", help="Keep the scratch database.")
    args = parser.parse_args()

    source = args.source_url
    target = _database_url(source, args.target_db)
    maintenance = _database_url(source, "postgres")
    workdir = Path(tempfile.mkdtemp(prefix="vl-restore-drill-"))
    backup_dir = workdir / "backup"
    restored_data = workdir / "data"
    report: dict[str, object] = {"source": source, "target_db": args.target_db}
    started = time.perf_counter()
    ok = False
    try:
        backup_started = time.perf_counter()
        subprocess.run(  # noqa: S603 - fixed repository script
            [str(ROOT / "scripts" / "backup.sh"), str(backup_dir)],
            check=True,
            env={**os.environ, "VERITAS_DATABASE_URL": source},
            capture_output=True,
        )
        report["backup_seconds"] = round(time.perf_counter() - backup_started, 2)

        with psycopg.connect(maintenance, autocommit=True) as conn, conn.cursor() as cur:
            cur.execute(f'DROP DATABASE IF EXISTS "{args.target_db}" WITH (FORCE)')
            cur.execute(f'CREATE DATABASE "{args.target_db}"')

        restore_started = time.perf_counter()
        subprocess.run(  # noqa: S603 - fixed repository script
            [str(ROOT / "scripts" / "restore.sh"), str(backup_dir), target],
            check=True,
            env={**os.environ, "VERITAS_DATA_DIR": str(restored_data)},
            capture_output=True,
        )
        report["restore_seconds"] = round(time.perf_counter() - restore_started, 2)

        source_counts = _counts(source)
        target_counts = _counts(target)
        mismatches = {
            table: [source_counts[table], target_counts[table]]
            for table in CHECKED_TABLES
            if source_counts[table] != target_counts[table]
        }
        report["row_counts"] = {
            "checked_tables": len(CHECKED_TABLES),
            "mismatches": mismatches,
            "ok": not mismatches,
        }

        chains = _verify_chains(target)
        report["chain"] = chains
        replay = _resurrect_one_destroyed_key(target)
        report["key_destruction_replay"] = replay or {"skipped": "no destroyed keys"}

        report["rto_seconds"] = round(time.perf_counter() - started, 2)
        ok = not mismatches and bool(chains["ok"]) and (replay is None or bool(replay["ok"]))
    finally:
        report["ok"] = ok
        if not args.keep:
            with psycopg.connect(maintenance, autocommit=True) as conn, conn.cursor() as cur:
                cur.execute(f'DROP DATABASE IF EXISTS "{args.target_db}" WITH (FORCE)')
            shutil.rmtree(workdir, ignore_errors=True)
    print(json.dumps(report, indent=2, default=str))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
