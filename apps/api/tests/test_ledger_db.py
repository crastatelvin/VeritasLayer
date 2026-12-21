"""Ledger schema, append-only triggers, least-privilege roles and RLS tests.

The API tests run as the local database owner (superuser in dev/CI). The runtime role
``veritas_app`` is exercised explicitly with ``SET LOCAL ROLE`` so the tests verify the
grants from ``scripts/db_roles.sql`` and the RLS policies from ``0002_ledger.sql`` the
same way deployments use them.
"""

from __future__ import annotations

import hashlib
import uuid
from pathlib import Path
from types import ModuleType

import psycopg
import pytest
from psycopg import Connection
from psycopg.types.json import Jsonb

ROOT = Path(__file__).resolve().parents[3]
APP_ROLE = "veritas_app"

Row = tuple[object, ...]
Cur = psycopg.Cursor[Row]
Conn = Connection[Row]


def _new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex}"


def _hash(seed: str) -> bytes:
    return hashlib.sha256(seed.encode()).digest()


def _create_org(cur: Cur) -> uuid.UUID:
    cur.execute(
        "INSERT INTO orgs (name, slug) VALUES (%s, %s) RETURNING id",
        ("Ledger Test Org", f"ledger-{uuid.uuid4().hex[:12]}"),
    )
    row = cur.fetchone()
    assert row is not None
    return row[0]  # type: ignore[return-value]


def _create_project(cur: Cur, org_id: uuid.UUID) -> uuid.UUID:
    cur.execute(
        "INSERT INTO projects (org_id, name, slug) VALUES (%s, %s, %s) RETURNING id",
        (org_id, "Claims Triage", f"claims-{uuid.uuid4().hex[:12]}"),
    )
    row = cur.fetchone()
    assert row is not None
    return row[0]  # type: ignore[return-value]


def _insert_event(
    cur: Cur,
    org_id: uuid.UUID,
    project_id: uuid.UUID,
    *,
    seq: int = 1,
    stream_id: str = "governance",
    event_id: str | None = None,
) -> str:
    event_id = event_id or _new_id("evt")
    cur.execute(
        """
        INSERT INTO ledger_events (
            org_id, project_id, stream_id, seq, event_id, event_type, occurred_at,
            prev_hash, event_hash, envelope, actor
        ) VALUES (%s, %s, %s, %s, %s, %s, now(), %s, %s, %s, %s)
        """,
        (
            org_id,
            project_id,
            stream_id,
            seq,
            event_id,
            "decision.recorded",
            bytes(32),
            _hash(event_id),
            Jsonb({"spec_version": "1.0", "event_id": event_id}),
            Jsonb({"type": "api_key", "id": "key_test"}),
        ),
    )
    return event_id


def _set_app_role(cur: Cur) -> None:
    cur.execute(f"SET LOCAL ROLE {APP_ROLE}")


def _set_org(cur: Cur, org_id: uuid.UUID) -> None:
    cur.execute("SELECT set_config('app.org_id', %s, true)", (str(org_id),))


def _visible_event_ids(cur: Cur) -> set[str]:
    cur.execute("SELECT event_id FROM ledger_events")
    return {row[0] for row in cur.fetchall()}  # type: ignore[misc]


def _assert_rejected(
    conn: Conn,
    cur: Cur,
    statement: str,
    params: tuple[object, ...] = (),
    *,
    error: type[Exception] = psycopg.errors.InsufficientPrivilege,
    match: str | None = None,
) -> None:
    """Run a statement in a savepoint and assert it is rejected."""
    with pytest.raises(error, match=match), conn.transaction():
        cur.execute(statement, params)


def test_app_role_is_least_privilege(db_conn: Conn) -> None:
    with db_conn.cursor() as cur:
        cur.execute(
            """
            SELECT rolsuper, rolbypassrls, rolcanlogin, rolcreatedb, rolcreaterole
            FROM pg_roles WHERE rolname = %s
            """,
            (APP_ROLE,),
        )
        assert cur.fetchone() == (False, False, False, False, False)


def test_app_role_has_no_update_or_delete_on_ledger_events(db_conn: Conn) -> None:
    with db_conn.cursor() as cur:
        org_id = _create_org(cur)
        project_id = _create_project(cur, org_id)
        event_id = _insert_event(cur, org_id, project_id)
        _set_app_role(cur)
        _set_org(cur, org_id)

        _assert_rejected(
            db_conn,
            cur,
            "UPDATE ledger_events SET event_type = 'tampered' WHERE event_id = %s",
            (event_id,),
        )
        _assert_rejected(db_conn, cur, "DELETE FROM ledger_events WHERE event_id = %s", (event_id,))
        _assert_rejected(db_conn, cur, "TRUNCATE ledger_events")


def test_append_only_triggers_block_even_the_owner(db_conn: Conn) -> None:
    """Triggers are the defence if a grant is ever wrong; they fire for the owner too."""
    with db_conn.cursor() as cur:
        org_id = _create_org(cur)
        project_id = _create_project(cur, org_id)
        event_id = _insert_event(cur, org_id, project_id)

        _assert_rejected(
            db_conn,
            cur,
            "UPDATE ledger_events SET event_type = 'tampered' WHERE event_id = %s",
            (event_id,),
            match="append-only",
        )
        _assert_rejected(
            db_conn,
            cur,
            "DELETE FROM ledger_events WHERE event_id = %s",
            (event_id,),
            match="append-only",
        )
        _assert_rejected(db_conn, cur, "TRUNCATE ledger_checkpoints", match="append-only")


def test_app_role_rls_isolates_orgs(db_conn: Conn) -> None:
    with db_conn.cursor() as cur:
        org_a = _create_org(cur)
        org_b = _create_org(cur)
        project_a = _create_project(cur, org_a)
        project_b = _create_project(cur, org_b)
        event_a = _insert_event(cur, org_a, project_a)
        event_b = _insert_event(cur, org_b, project_b)

        _set_app_role(cur)
        _set_org(cur, org_a)
        assert _visible_event_ids(cur) == {event_a}

        # Cross-tenant write is rejected by WITH CHECK.
        _assert_rejected(
            db_conn,
            cur,
            """
            INSERT INTO ledger_events (
                org_id, project_id, stream_id, seq, event_id, event_type, occurred_at,
                prev_hash, event_hash, envelope
            ) VALUES (%s, %s, 'access', 2, %s, 'access.logged', now(), %s, %s, %s)
            """,
            (org_b, project_b, _new_id("evt"), bytes(32), _hash("cross-tenant"), Jsonb({})),
        )

        _set_org(cur, org_b)
        assert _visible_event_ids(cur) == {event_b}


def test_app_role_can_only_destroy_encryption_keys(db_conn: Conn) -> None:
    with db_conn.cursor() as cur:
        org_id = _create_org(cur)
        cur.execute(
            """
            INSERT INTO encryption_keys (org_id, kind, wrapped_key, kek_id)
            VALUES (%s, 'event', %s, 'local:master') RETURNING id
            """,
            (org_id, b"wrapped-event-key"),
        )
        row = cur.fetchone()
        assert row is not None
        key_id = row[0]

        _set_app_role(cur)
        _set_org(cur, org_id)

        # Only the destroy columns are granted.
        _assert_rejected(
            db_conn, cur, "UPDATE encryption_keys SET kek_id = 'other' WHERE id = %s", (key_id,)
        )

        cur.execute(
            """
            UPDATE encryption_keys
            SET wrapped_key = NULL, status = 'destroyed',
                destroyed_at = now(), destroy_reason = 'retention_expired'
            WHERE id = %s
            """,
            (key_id,),
        )

        # A destroyed key is terminal and cannot be deleted.
        _assert_rejected(
            db_conn,
            cur,
            "UPDATE encryption_keys SET destroy_reason = 'again' WHERE id = %s",
            (key_id,),
        )
        _assert_rejected(db_conn, cur, "DELETE FROM encryption_keys WHERE id = %s", (key_id,))


def test_migrations_are_idempotent(migrated_test_db: str, migrate_module: ModuleType) -> None:
    conn = migrate_module.connect(migrated_test_db)
    try:
        applied = migrate_module.apply_migrations(conn, ROOT / "db" / "migrations")
    finally:
        conn.close()
    assert applied == []


def test_checkpoint_constraints_reject_inconsistent_ranges(db_conn: Conn) -> None:
    with db_conn.cursor() as cur:
        org_id = _create_org(cur)
        cur.execute(
            """
            INSERT INTO signing_keys (org_id, algorithm, public_key, fingerprint)
            VALUES (%s, 'ed25519', %s, %s) RETURNING id
            """,
            (org_id, b"public-key", f"sha256:{'a' * 64}"),
        )
        key_row = cur.fetchone()
        assert key_row is not None
        key_id = key_row[0]

        _assert_rejected(
            db_conn,
            cur,
            """
            INSERT INTO ledger_checkpoints (
                org_id, stream_id, to_seq, from_seq, event_count, merkle_root,
                head_event_hash, prev_checkpoint_hash, checkpoint_hash,
                signing_key_id, algorithm, signature
            ) VALUES (%s, 'governance', 5, 1, 99, %s, %s, %s, %s, %s, 'ed25519', %s)
            """,
            (org_id, bytes(32), bytes(32), bytes(32), bytes(32), key_id, b"sig"),
            error=psycopg.errors.CheckViolation,
        )
