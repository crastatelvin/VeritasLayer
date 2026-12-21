"""Integration tests against the real local PostgreSQL test database."""

from __future__ import annotations

import uuid

import psycopg
import pytest


def test_identity_tables_exist(db_conn: psycopg.Connection[tuple[object, ...]]) -> None:
    with db_conn.cursor() as cur:
        cur.execute(
            "SELECT tablename FROM pg_tables WHERE schemaname = 'public' ORDER BY tablename"
        )
        tables = {row[0] for row in cur.fetchall()}
    expected = {
        "agents",
        "api_keys",
        "decision_evidence",
        "decisions",
        "encryption_keys",
        "environments",
        "ledger_anchors",
        "ledger_checkpoints",
        "ledger_events",
        "ledger_idempotency",
        "org_memberships",
        "orgs",
        "project_members",
        "projects",
        "rate_limits",
        "schema_migrations",
        "sessions",
        "signing_keys",
        "spans",
        "traces",
        "users",
    }
    assert expected <= tables


def test_tenant_tables_have_forced_rls(db_conn: psycopg.Connection[tuple[object, ...]]) -> None:
    with db_conn.cursor() as cur:
        cur.execute(
            """
            SELECT relname, relrowsecurity, relforcerowsecurity
            FROM pg_class
            WHERE relname = ANY(%s)
            """,
            (
                [
                    "orgs",
                    "org_memberships",
                    "projects",
                    "environments",
                    "project_members",
                    "sessions",
                    "api_keys",
                    "signing_keys",
                    "encryption_keys",
                    "ledger_events",
                    "ledger_idempotency",
                    "ledger_checkpoints",
                    "ledger_anchors",
                    "agents",
                    "traces",
                    "spans",
                    "decisions",
                    "decision_evidence",
                ],
            ),
        )
        rows = cur.fetchall()
    assert len(rows) == 18
    for name, enabled, forced in rows:
        assert enabled and forced, f"{name} must have RLS enabled and forced"


def test_insert_org_project_environment_and_membership(
    db_conn: psycopg.Connection[tuple[object, ...]],
) -> None:
    suffix = uuid.uuid4().hex[:10]
    with db_conn.cursor() as cur:
        cur.execute(
            "INSERT INTO orgs (name, slug) VALUES (%s, %s) RETURNING id",
            ("Acme AI", f"acme-{suffix}"),
        )
        row = cur.fetchone()
        assert row is not None
        org_id = row[0]

        cur.execute(
            "INSERT INTO users (email, password_hash, name) VALUES (%s, %s, %s) RETURNING id",
            (f"user-{suffix}@example.test", "argon2-placeholder", "Test User"),
        )
        user_row = cur.fetchone()
        assert user_row is not None
        user_id = user_row[0]

        cur.execute(
            "INSERT INTO org_memberships (org_id, user_id, role) VALUES (%s, %s, %s)",
            (org_id, user_id, "owner"),
        )
        cur.execute(
            """
            INSERT INTO projects (org_id, name, slug, retention_days)
            VALUES (%s, %s, %s, %s) RETURNING id
            """,
            (org_id, "Claims Triage", "claims-triage", 90),
        )
        project_row = cur.fetchone()
        assert project_row is not None
        project_id = project_row[0]

        cur.execute(
            """
            INSERT INTO environments (project_id, org_id, name, is_production)
            VALUES (%s, %s, %s, true)
            """,
            (project_id, org_id, "production"),
        )
        cur.execute(
            """
            SELECT o.slug, u.email, m.role, p.slug, p.retention_days, e.name
            FROM orgs o
            JOIN org_memberships m ON m.org_id = o.id
            JOIN users u ON u.id = m.user_id
            JOIN projects p ON p.org_id = o.id
            JOIN environments e ON e.project_id = p.id
            WHERE o.id = %s
            """,
            (org_id,),
        )
        joined = cur.fetchone()
    assert joined == (
        f"acme-{suffix}",
        f"user-{suffix}@example.test",
        "owner",
        "claims-triage",
        90,
        "production",
    )


def test_duplicate_org_slug_is_rejected(db_conn: psycopg.Connection[tuple[object, ...]]) -> None:
    slug = f"dup-{uuid.uuid4().hex[:10]}"
    with db_conn.cursor() as cur:
        cur.execute("INSERT INTO orgs (name, slug) VALUES (%s, %s)", ("One", slug))
        with pytest.raises(psycopg.errors.UniqueViolation):
            cur.execute("INSERT INTO orgs (name, slug) VALUES (%s, %s)", ("Two", slug))
    db_conn.rollback()
