#!/usr/bin/env python3
"""Idempotent SQL migration runner for VeritasLayer.

Usage:
    python db/migrate.py [--url postgresql://...] [--migrations-dir db/migrations]

Migrations are numbered SQL files applied in filename order. Each migration runs in a
single transaction and is recorded in schema_migrations with a SHA-256 checksum. A
previously applied migration whose file content changed is an error.
"""

from __future__ import annotations

import argparse
import hashlib
import os
import re
import sys
from pathlib import Path

import psycopg

MIGRATION_FILE_RE = re.compile(r"^(\d{4})_[a-z0-9_]+\.sql$")


def split_statements(sql: str) -> list[str]:
    """Split SQL into statements on top-level semicolons.

    Handles line comments (--), single-quoted strings, double-quoted identifiers and
    PostgreSQL dollar-quoted blocks ($$ ... $$ or $tag$ ... $tag$). This is deliberately
    small and tested; migrations should avoid exotic constructs.
    """
    statements: list[str] = []
    buf: list[str] = []
    i = 0
    n = len(sql)
    in_single = False
    in_double = False
    dollar_tag: str | None = None
    line_comment = False

    while i < n:
        ch = sql[i]
        nxt = sql[i + 1] if i + 1 < n else ""

        if line_comment:
            buf.append(ch)
            if ch == "\n":
                line_comment = False
            i += 1
            continue

        if dollar_tag is not None:
            if sql.startswith(dollar_tag, i):
                buf.append(dollar_tag)
                i += len(dollar_tag)
                dollar_tag = None
                continue
            buf.append(ch)
            i += 1
            continue

        if in_single:
            buf.append(ch)
            if ch == "'" and nxt == "'":
                buf.append(nxt)
                i += 2
                continue
            if ch == "'":
                in_single = False
            i += 1
            continue

        if in_double:
            buf.append(ch)
            if ch == '"' and nxt == '"':
                buf.append(nxt)
                i += 2
                continue
            if ch == '"':
                in_double = False
            i += 1
            continue

        if ch == "-" and nxt == "-":
            line_comment = True
            buf.append(ch)
            buf.append(nxt)
            i += 2
            continue
        if ch == "'":
            in_single = True
            buf.append(ch)
            i += 1
            continue
        if ch == '"':
            in_double = True
            buf.append(ch)
            i += 1
            continue
        if ch == "$":
            m = re.match(r"\$[A-Za-z_][A-Za-z0-9_]*\$|\$\$", sql[i:])
            if m:
                dollar_tag = m.group(0)
                buf.append(dollar_tag)
                i += len(dollar_tag)
                continue
        if ch == ";":
            stmt = "".join(buf).strip()
            if stmt:
                statements.append(stmt)
            buf = []
            i += 1
            continue
        buf.append(ch)
        i += 1

    tail = "".join(buf).strip()
    if tail:
        statements.append(tail)
    return statements


def _strip_leading_comments(stmt: str) -> str:
    lines = []
    for line in stmt.splitlines():
        stripped = line.strip()
        if not lines and (stripped.startswith("--") or not stripped):
            continue
        lines.append(line)
    return "\n".join(lines).strip()


def connect(url: str) -> psycopg.Connection[tuple[object, ...]]:
    return psycopg.connect(url, autocommit=False)


def ensure_migrations_table(conn: psycopg.Connection[tuple[object, ...]]) -> None:
    with conn.cursor() as cur:
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS schema_migrations (
                version text PRIMARY KEY,
                checksum text NOT NULL,
                applied_at timestamptz NOT NULL DEFAULT now()
            )
            """
        )
    conn.commit()


def apply_migrations(
    conn: psycopg.Connection[tuple[object, ...]], migrations_dir: Path
) -> list[str]:
    ensure_migrations_table(conn)
    files = sorted(
        p for p in migrations_dir.iterdir() if p.is_file() and MIGRATION_FILE_RE.match(p.name)
    )
    if not files:
        raise SystemExit(f"no migration files found in {migrations_dir}")

    with conn.cursor() as cur:
        cur.execute("SELECT version, checksum FROM schema_migrations")
        applied = {row[0]: row[1] for row in cur.fetchall()}

    newly_applied: list[str] = []
    for path in files:
        version = path.stem
        raw = path.read_bytes()
        checksum = hashlib.sha256(raw).hexdigest()
        if version in applied:
            if applied[version] != checksum:
                raise SystemExit(
                    f"migration {version} was modified after being applied "
                    f"(recorded {applied[version][:12]}, file {checksum[:12]})"
                )
            continue
        sql = raw.decode("utf-8")
        statements = [s for s in (_strip_leading_comments(x) for x in split_statements(sql)) if s]
        try:
            with conn.cursor() as cur:
                for stmt in statements:
                    cur.execute(stmt)
                cur.execute(
                    "INSERT INTO schema_migrations (version, checksum) VALUES (%s, %s)",
                    (version, checksum),
                )
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        newly_applied.append(version)
    return newly_applied


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Apply VeritasLayer SQL migrations")
    parser.add_argument(
        "--url",
        default=os.environ.get(
            "VERITAS_DATABASE_URL",
            f"postgresql://{os.environ.get('USER', 'devi')}@127.0.0.1:55432/veritas_dev",
        ),
        help="PostgreSQL connection URL (default: VERITAS_DATABASE_URL)",
    )
    parser.add_argument(
        "--migrations-dir",
        default=str(Path(__file__).resolve().parent / "migrations"),
        help="Directory containing NNNN_*.sql migrations",
    )
    args = parser.parse_args(argv)
    migrations_dir = Path(args.migrations_dir)
    try:
        conn = connect(args.url)
    except Exception as exc:  # pragma: no cover - CLI error path
        print(f"error: cannot connect to database: {exc}", file=sys.stderr)
        return 1
    try:
        applied = apply_migrations(conn, migrations_dir)
    finally:
        conn.close()
    if applied:
        print(f"applied {len(applied)} migration(s): {', '.join(applied)}")
    else:
        print("database is up to date")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
