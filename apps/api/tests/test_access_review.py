"""Access review evidence script: flags, rendering, secret hygiene and filters."""

from __future__ import annotations

import importlib.util
import json
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import ModuleType
from typing import Any

import psycopg
import pytest

ROOT = Path(__file__).resolve().parents[3]


def _load_script() -> ModuleType:
    spec = importlib.util.spec_from_file_location(
        "vl_access_review", ROOT / "scripts" / "access_review.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def access_review() -> ModuleType:
    return _load_script()


def _create_org(
    conn: psycopg.Connection[Any],
    *,
    slug: str,
    settings: dict[str, Any] | None = None,
) -> str:
    org_id = str(uuid.uuid4())
    with conn.cursor() as cur:
        cur.execute(
            "INSERT INTO orgs (id, name, slug, settings) VALUES (%s, %s, %s, %s::jsonb)",
            (org_id, f"Org {slug}", slug, json.dumps(settings or {})),
        )
    return org_id


def _create_user(
    conn: psycopg.Connection[Any],
    org_id: str,
    *,
    email: str,
    role: str,
    mfa: bool = False,
    status: str = "active",
) -> str:
    user_id = str(uuid.uuid4())
    with conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO users (id, email, password_hash, name, mfa_enabled, status)
            VALUES (%s, %s, 'not-a-real-hash', %s, %s, %s)
            """,
            (user_id, email, f"User {email}", mfa, status),
        )
        cur.execute(
            "INSERT INTO org_memberships (org_id, user_id, role) VALUES (%s, %s, %s)",
            (org_id, user_id, role),
        )
    return user_id


def test_review_detects_exceptions_and_omits_secrets(
    db_conn: psycopg.Connection[Any], access_review: ModuleType
) -> None:
    now = datetime(2026, 12, 29, 12, 0, tzinfo=UTC)
    slug = f"review-{uuid.uuid4().hex[:10]}"
    org_id = _create_org(
        db_conn,
        slug=slug,
        settings={"mfa_required_roles": ["owner", "admin"]},
    )
    owner = _create_user(
        db_conn, org_id, email=f"owner-{slug}@example.test", role="owner", mfa=True
    )
    _create_user(db_conn, org_id, email=f"admin-{slug}@example.test", role="admin", mfa=False)
    _create_user(
        db_conn,
        org_id,
        email=f"disabled-{slug}@example.test",
        role="developer",
        status="disabled",
    )
    _create_user(db_conn, org_id, email=f"viewer-{slug}@example.test", role="viewer")

    old = now - timedelta(days=120)
    recent = now - timedelta(days=2)
    with db_conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO api_keys (
                org_id, name, key_prefix, key_hash, scopes, created_at, last_used_at, expires_at,
                revoked_at
            ) VALUES
                (%s, 'legacy admin', 'vl_live_aaa', 'SECRET_KEY_HASH_SENTINEL',
                 ARRAY['admin', 'read'], %s, NULL, NULL, NULL),
                (%s, 'unused ingest', 'vl_live_bbb', 'hash-b', ARRAY['ingest'],
                 %s, %s, %s, NULL),
                (%s, 'revoked read', 'vl_live_ccc', 'hash-c', ARRAY['read'],
                 %s, %s, NULL, %s),
                (%s, 'manual admin', 'vl_live_ddd', 'hash-d', ARRAY['admin'],
                 %s, %s, %s, NULL)
            """,
            (
                org_id,
                old,
                org_id,
                old,
                old,
                now + timedelta(days=30),
                org_id,
                old,
                old,
                recent,
                org_id,
                old,
                recent,
                now + timedelta(days=30),
            ),
        )
        cur.execute(
            """
            INSERT INTO sessions (
                user_id, org_id, token_hash, csrf_hash, expires_at, last_used_at, revoked_at
            ) VALUES
                (%s, %s, 'SECRET_TOKEN_HASH_SENTINEL', 'csrf-a', %s, %s, NULL),
                (%s, %s, 'token-b', 'csrf-b', %s, %s, NULL),
                (%s, %s, 'token-c', 'csrf-c', %s, %s, %s)
            """,
            (
                owner,
                org_id,
                now + timedelta(hours=1),
                recent,
                owner,
                org_id,
                now - timedelta(hours=1),
                old,
                owner,
                org_id,
                now + timedelta(hours=1),
                recent,
                recent,
            ),
        )
        cur.execute(
            """
            INSERT INTO sso_providers (
                org_id, issuer, client_id, client_secret_enc, allowed_domains, default_role,
                group_role_map, enabled
            ) VALUES
                (%s, 'https://idp.example.test', 'client-1', 'SSO_SECRET_SENTINEL'::bytea,
                 ARRAY['example.test'], 'admin', '{"admins":"admin"}'::jsonb, true),
                (%s, 'https://disabled-idp.example.test', 'client-2', 'other'::bytea,
                 ARRAY['example.test'], 'viewer', '{}'::jsonb, false)
            """,
            (org_id, org_id),
        )
        cur.execute(
            """
            INSERT INTO org_invitations (
                org_id, email, role, token_hash, expires_at, created_at
            ) VALUES
                (%s, %s, 'viewer', 'invite-token-expired', %s, %s),
                (%s, %s, 'developer', 'invite-token-stale', %s, %s)
            """,
            (
                org_id,
                f"expired-{slug}@example.test",
                now - timedelta(days=1),
                now - timedelta(days=20),
                org_id,
                f"stale-{slug}@example.test",
                now + timedelta(days=5),
                now - timedelta(days=20),
            ),
        )

    payload = access_review.collect_access_review(db_conn, org_slug=slug, now=now)
    assert payload["kind"] == "veritaslayer.access_review.v1"
    assert payload["summary"]["organizations"] == 1
    assert payload["summary"]["high"] == 2
    assert payload["summary"]["medium"] == 4
    assert payload["summary"]["low"] == 2
    assert payload["summary"]["review_required"] is True

    org = payload["organizations"][0]
    assert org["slug"] == slug
    assert org["required_mfa_roles"] == ["admin", "owner"]
    assert org["counts"] == {
        "members": 4,
        "active_members": 3,
        "owners": 1,
        "admins": 1,
        "privileged_members": 2,
        "members_without_mfa": 2,
        "api_keys": 4,
        "active_api_keys": 3,
        "privileged_active_api_keys": 2,
        "sso_providers": 2,
        "enabled_sso_providers": 1,
        "pending_invitations": 2,
        "active_sessions": 1,
        "total_sessions": 3,
    }
    codes = [(item["severity"], item["code"]) for item in org["exceptions"]]
    assert codes == [
        ("high", "disabled_member_assigned"),
        ("high", "mfa_missing_for_required_role"),
        ("medium", "privileged_key_without_expiry"),
        ("medium", "sso_default_role_admin"),
        ("medium", "stale_api_key"),
        ("medium", "stale_api_key"),
        ("low", "expired_invitation_open"),
        ("low", "stale_pending_invitation"),
    ]
    stale_keys = [item for item in org["exceptions"] if item["code"] == "stale_api_key"]
    assert {item["subject"] for item in stale_keys} == {
        "legacy admin (vl_live_aaa)",
        "unused ingest (vl_live_bbb)",
    }
    assert org["sessions"]["active"] == 1
    assert org["sessions"]["latest_active_used_at"] == recent.isoformat().replace("+00:00", "Z")

    markdown = access_review.render_markdown(payload)
    rendered_json = access_review.render_json(payload)
    assert f"## Org {slug} (`{slug}`)" in markdown
    assert "### Exceptions" in markdown
    assert "mfa_missing_for_required_role" in markdown
    assert "SECRET_KEY_HASH_SENTINEL" not in markdown + rendered_json
    assert "SECRET_TOKEN_HASH_SENTINEL" not in markdown + rendered_json
    assert "SSO_SECRET_SENTINEL" not in markdown + rendered_json
    assert "invite-token-expired" not in markdown + rendered_json


def test_org_with_clean_controls_has_no_review_exceptions(
    db_conn: psycopg.Connection[Any], access_review: ModuleType
) -> None:
    now = datetime(2026, 12, 29, 12, 0, tzinfo=UTC)
    slug = f"clean-{uuid.uuid4().hex[:10]}"
    org_id = _create_org(db_conn, slug=slug, settings={"mfa_required_roles": ["owner", "admin"]})
    _create_user(db_conn, org_id, email=f"owner-{slug}@example.test", role="owner", mfa=True)

    payload = access_review.collect_access_review(db_conn, org_slug=slug, now=now)
    org = payload["organizations"][0]
    assert org["exceptions"] == []
    assert org["review_required"] is False
    assert payload["summary"]["review_required"] is False
    markdown = access_review.render_markdown(payload)
    assert "No exceptions detected." in markdown


def test_review_flags_missing_mfa_policy_missing_owner_and_unknown_org(
    db_conn: psycopg.Connection[Any], access_review: ModuleType
) -> None:
    now = datetime(2026, 12, 29, 12, 0, tzinfo=UTC)
    slug = f"nopolicy-{uuid.uuid4().hex[:10]}"
    org_id = _create_org(db_conn, slug=slug)
    _create_user(db_conn, org_id, email=f"owner-{slug}@example.test", role="owner", mfa=False)

    payload = access_review.collect_access_review(db_conn, org_slug=slug, now=now)
    org = payload["organizations"][0]
    assert [item["code"] for item in org["exceptions"]] == ["mfa_policy_not_configured"]
    assert org["required_mfa_roles"] == []

    with pytest.raises(LookupError):
        access_review.collect_access_review(db_conn, org_slug=f"missing-{uuid.uuid4().hex}")

    parsed = access_review.parse_now("2026-12-29T17:00:00+05:00")
    assert parsed == datetime(2026, 12, 29, 12, 0, tzinfo=UTC)


def test_markdown_escapes_table_cells(access_review: ModuleType) -> None:
    payload = {
        "kind": "veritaslayer.access_review.v1",
        "generated_at": "2026-12-29T12:00:00Z",
        "summary": {
            "organizations": 1,
            "high": 0,
            "medium": 0,
            "low": 0,
            "review_required": False,
        },
        "organizations": [
            {
                "org_id": "org-1",
                "name": "Name | with pipe",
                "slug": "pipe",
                "plan": "free",
                "created_at": "2026-01-01T00:00:00Z",
                "required_mfa_roles": ["admin"],
                "counts": {
                    "members": 1,
                    "active_members": 1,
                    "owners": 1,
                    "admins": 0,
                    "privileged_members": 1,
                    "members_without_mfa": 0,
                    "api_keys": 0,
                    "active_api_keys": 0,
                    "privileged_active_api_keys": 0,
                    "sso_providers": 0,
                    "enabled_sso_providers": 0,
                    "pending_invitations": 0,
                    "active_sessions": 0,
                    "total_sessions": 0,
                },
                "members": [
                    {
                        "email": "a@example.test",
                        "name": "A | B",
                        "role": "owner",
                        "status": "active",
                        "mfa_enabled": True,
                        "joined_at": "2026-01-01T00:00:00Z",
                        "last_session_used_at": None,
                    }
                ],
                "api_keys": [],
                "sso_providers": [],
                "pending_invitations": [],
                "sessions": {"active": 0, "total": 0, "latest_active_used_at": None},
                "exceptions": [],
                "review_required": False,
            }
        ],
    }
    markdown = access_review.render_markdown(payload)
    assert "## Name | with pipe (`pipe`)" in markdown
    assert "| a@example.test | A \\| B | owner | active | yes |" in markdown
