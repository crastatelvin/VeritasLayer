"""MFA (TOTP + recovery codes), admin MFA policy and session hardening."""

from __future__ import annotations

import base64
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx

from veritas_api.identity.mfa import (
    current_counter,
    generate_recovery_codes,
    generate_secret,
    hash_recovery_code,
    provisioning_uri,
    totp_code,
    verify_totp,
)

from .helpers import PASSWORD, csrf_headers, register_user

# RFC 6238 test secret (ASCII "12345678901234567890"), encoded at runtime so the
# public test vector is not mistaken for a committed credential.
RFC_SECRET = base64.b32encode(b"12345678901234567890").decode()


async def _second_member(
    other_client: httpx.AsyncClient, db_conn: Any, org_id: str, *, role: str
) -> dict[str, Any]:
    second = await register_user(other_client)
    with db_conn.cursor() as cur:
        cur.execute(
            "INSERT INTO org_memberships (org_id, user_id, role) VALUES (%s, %s, %s)",
            (org_id, second["user"]["id"], role),
        )
    db_conn.commit()
    login = await other_client.post(
        "/v1/auth/login",
        json={"email": second["user"]["email"], "password": PASSWORD, "org_id": org_id},
    )
    assert login.status_code == 200, login.text
    return second


async def _enroll(api_client: httpx.AsyncClient) -> tuple[str, list[str]]:
    enrolled = await api_client.post("/v1/auth/mfa/enroll", headers=csrf_headers(api_client))
    assert enrolled.status_code == 200, enrolled.text
    secret = enrolled.json()["secret"]
    assert enrolled.json()["otpauth_uri"].startswith("otpauth://totp/")
    verified = await api_client.post(
        "/v1/auth/mfa/verify",
        json={"code": totp_code(secret, current_counter())},
        headers=csrf_headers(api_client),
    )
    assert verified.status_code == 200, verified.text
    codes = verified.json()["recovery_codes"]
    assert len(codes) == 10
    return secret, codes


def test_totp_matches_rfc6238_vectors() -> None:
    # RFC 6238 Appendix B (SHA-1): 8-digit outputs at known instants.
    vectors = [
        (59, "94287082"),
        (1111111109, "07081804"),
        (1111111111, "14050471"),
        (1234567890, "89005924"),
        (2000000000, "69279037"),
    ]
    for epoch, expected in vectors:
        counter = epoch // 30
        assert totp_code(RFC_SECRET, counter) == expected[-6:]

    secret = generate_secret()
    counter = current_counter()
    code = totp_code(secret, counter)
    assert verify_totp(secret, code) in (counter, counter - 1, counter + 1)
    assert verify_totp(secret, "000000") is None
    assert verify_totp(secret, "abcdef") is None
    assert verify_totp(secret, code, at=datetime.fromtimestamp(counter * 30 + 3600, UTC)) is None


def test_recovery_codes_and_provisioning_uri() -> None:
    codes = generate_recovery_codes()
    assert len(codes) == 10 and len(set(codes)) == 10
    assert hash_recovery_code(codes[0]) == hash_recovery_code(f"  {codes[0].upper()} ")
    assert hash_recovery_code(codes[0]) != hash_recovery_code(codes[1])
    uri = provisioning_uri(RFC_SECRET, email="user@example.test")
    assert uri.startswith("otpauth://totp/")
    assert "user%40example.test" in uri
    assert f"secret={RFC_SECRET}" in uri
    assert "issuer=VeritasLayer" in uri


async def test_mfa_enrollment_login_replay_and_recovery(
    api_client: httpx.AsyncClient, client_factory: Any
) -> None:
    user = await register_user(api_client)
    email = user["user"]["email"]
    org_id = user["org"]["id"]
    secret, recovery = await _enroll(api_client)

    fresh = client_factory()
    no_code = await fresh.post("/v1/auth/login", json={"email": email, "password": PASSWORD})
    assert no_code.status_code == 401
    wrong = await fresh.post(
        "/v1/auth/login",
        json={"email": email, "password": PASSWORD, "totp_code": "000000"},
    )
    assert wrong.status_code == 401

    # The enrollment consumed the current counter, so use the next step.
    code = totp_code(secret, current_counter() + 1)
    ok = await fresh.post(
        "/v1/auth/login", json={"email": email, "password": PASSWORD, "totp_code": code}
    )
    assert ok.status_code == 200, ok.text
    assert ok.json()["org"]["id"] == org_id

    # The same TOTP code can never be replayed.
    replay = await fresh.post(
        "/v1/auth/login", json={"email": email, "password": PASSWORD, "totp_code": code}
    )
    assert replay.status_code == 401

    used_recovery = await fresh.post(
        "/v1/auth/login",
        json={"email": email, "password": PASSWORD, "recovery_code": recovery[0]},
    )
    assert used_recovery.status_code == 200, used_recovery.text
    reused = await fresh.post(
        "/v1/auth/login",
        json={"email": email, "password": PASSWORD, "recovery_code": recovery[0]},
    )
    assert reused.status_code == 401
    both = await fresh.post(
        "/v1/auth/login",
        json={
            "email": email,
            "password": PASSWORD,
            "totp_code": code,
            "recovery_code": recovery[1],
        },
    )
    assert both.status_code == 422

    disabled = await api_client.post(
        "/v1/auth/mfa/disable",
        json={"password": PASSWORD, "code": recovery[1]},
        headers=csrf_headers(api_client),
    )
    assert disabled.status_code == 204, disabled.text
    plain = await fresh.post("/v1/auth/login", json={"email": email, "password": PASSWORD})
    assert plain.status_code == 200


async def test_reenroll_and_regenerate_recovery_codes(
    api_client: httpx.AsyncClient, db_conn: Any
) -> None:
    user = await register_user(api_client)
    org_id = user["org"]["id"]
    secret, recovery = await _enroll(api_client)

    again = await api_client.post("/v1/auth/mfa/enroll", headers=csrf_headers(api_client))
    assert again.status_code == 409

    regenerated = await api_client.post(
        "/v1/auth/mfa/recovery-codes",
        json={"password": PASSWORD, "code": recovery[0]},
        headers=csrf_headers(api_client),
    )
    assert regenerated.status_code == 200, regenerated.text
    new_codes = regenerated.json()["recovery_codes"]
    assert len(new_codes) == 10
    assert not set(new_codes) & set(recovery)
    old = await api_client.post(
        "/v1/auth/login",
        json={"email": user["user"]["email"], "password": PASSWORD, "recovery_code": recovery[1]},
    )
    assert old.status_code == 401
    valid = await api_client.post(
        "/v1/auth/login",
        json={"email": user["user"]["email"], "password": PASSWORD, "recovery_code": new_codes[0]},
    )
    assert valid.status_code == 200

    with db_conn.cursor() as cur:
        cur.execute(
            """
            SELECT envelope -> 'payload_inline' ->> 'action' FROM ledger_events
            WHERE org_id = %s AND stream_id = 'access'
              AND envelope -> 'payload_inline' ->> 'action'
                  IN ('mfa.enabled', 'mfa.recovery_codes_regenerated')
            ORDER BY seq
            """,
            (org_id,),
        )
        actions = [row[0] for row in cur.fetchall()]
    assert actions == ["mfa.enabled", "mfa.recovery_codes_regenerated"]
    assert secret


async def test_admin_mfa_policy_blocks_unenrolled_admin(
    api_client: httpx.AsyncClient, client_factory: Any, db_conn: Any
) -> None:
    user = await register_user(api_client)
    org_id = user["org"]["id"]
    policy = await api_client.put(
        "/v1/auth/mfa-policy",
        json={"required_roles": ["admin"]},
        headers=csrf_headers(api_client),
    )
    assert policy.status_code == 200, policy.text
    assert policy.json()["required_roles"] == ["admin"]

    admin = client_factory()
    await _second_member(admin, db_conn, org_id, role="admin")
    blocked = await admin.get("/v1/api-keys")
    assert blocked.status_code == 403
    assert "MFA is required" in blocked.json()["detail"]
    # Enrollment stays reachable so the admin can satisfy the policy.
    assert (await admin.post("/v1/auth/mfa/enroll", headers=csrf_headers(admin))).status_code == 200
    with db_conn.cursor() as cur:
        cur.execute(
            "SELECT mfa_secret_enc FROM users WHERE id = %s",
            ((await admin.get("/v1/auth/me")).json()["user"]["id"],),
        )
        assert cur.fetchone()[0] is not None


async def test_session_listing_rotation_and_revocation(
    api_client: httpx.AsyncClient, client_factory: Any, db_conn: Any
) -> None:
    user = await register_user(api_client)
    user_id = user["user"]["id"]
    listed = await api_client.get("/v1/auth/sessions")
    assert listed.status_code == 200, listed.text
    sessions = listed.json()["items"]
    assert len(sessions) == 1
    assert sessions[0]["current"] is True

    old_cookies = dict(api_client.cookies)
    rotated = await api_client.post("/v1/auth/sessions/rotate", headers=csrf_headers(api_client))
    assert rotated.status_code == 204, rotated.text
    assert api_client.cookies["vl_session"] != old_cookies["vl_session"]

    stale = client_factory()
    stale.cookies.set("vl_session", old_cookies["vl_session"])
    stale.cookies.set("vl_csrf", old_cookies["vl_csrf"])
    assert (await stale.get("/v1/auth/me")).status_code == 401
    assert (await api_client.get("/v1/auth/me")).status_code == 200

    # Idle expiry revokes the session on the next use.
    with db_conn.cursor() as cur:
        cur.execute(
            """
            UPDATE sessions SET last_used_at = now() - interval '2 days'
            WHERE user_id = %s AND revoked_at IS NULL
            """,
            (user_id,),
        )
    db_conn.commit()
    assert (await api_client.get("/v1/auth/me")).status_code == 401
    with db_conn.cursor() as cur:
        cur.execute(
            "SELECT count(*) FROM sessions WHERE user_id = %s AND revoked_at IS NULL",
            (user_id,),
        )
        assert cur.fetchone()[0] == 0

    # A fresh registration (already logged in), then absolute expiry.
    second = await register_user(api_client)
    with db_conn.cursor() as cur:
        cur.execute(
            """
            UPDATE sessions SET expires_at = now() - interval '1 minute'
            WHERE user_id = %s AND revoked_at IS NULL
            """,
            (second["user"]["id"],),
        )
    db_conn.commit()
    assert (await api_client.get("/v1/auth/me")).status_code == 401


async def test_revoke_all_ends_every_session(
    api_client: httpx.AsyncClient, client_factory: Any
) -> None:
    user = await register_user(api_client)
    other = client_factory()
    login = await other.post(
        "/v1/auth/login",
        json={"email": user["user"]["email"], "password": PASSWORD, "org_id": user["org"]["id"]},
    )
    assert login.status_code == 200
    assert (await other.get("/v1/auth/sessions")).json()["items"]
    revoked = await other.post(
        "/v1/auth/sessions/revoke-all",
        json={"keep_current": False},
        headers=csrf_headers(other),
    )
    assert revoked.status_code == 204
    assert (await other.get("/v1/auth/me")).status_code == 401
    assert (await api_client.get("/v1/auth/me")).status_code == 401


async def test_mfa_policy_requires_owner_or_admin(
    api_client: httpx.AsyncClient, client_factory: Any, db_conn: Any
) -> None:
    user = await register_user(api_client)
    viewer = client_factory()
    await _second_member(viewer, db_conn, user["org"]["id"], role="viewer")
    denied = await viewer.put(
        "/v1/auth/mfa-policy",
        json={"required_roles": ["owner"]},
        headers=csrf_headers(viewer),
    )
    assert denied.status_code == 403
    invalid = await api_client.put(
        "/v1/auth/mfa-policy",
        json={"required_roles": ["wizard"]},
        headers=csrf_headers(api_client),
    )
    assert invalid.status_code == 422
    cleared = await api_client.put(
        "/v1/auth/mfa-policy", json={"required_roles": []}, headers=csrf_headers(api_client)
    )
    assert cleared.status_code == 200
    assert cleared.json()["required_roles"] == []


def test_session_idle_and_absolute_defaults_are_bounded() -> None:
    from veritas_api.settings import Settings

    settings = Settings(_env_file=None)
    assert 0 < settings.session_idle_hours <= settings.session_absolute_days * 24
    assert settings.session_idle_hours <= 24
    assert settings.session_absolute_days <= 30
    assert datetime.now(UTC) + timedelta(days=1)
