"""Integration tests for authentication, CSRF, sessions and scoped API keys.

The app runs against the migrated test database with ``SET ROLE veritas_app`` so
these tests exercise the real RLS-enforced runtime role.
"""

from __future__ import annotations

import logging
import uuid
from collections.abc import Callable
from datetime import UTC

import httpx
import pytest

from veritas_api.identity.tokens import CSRF_COOKIE, SESSION_COOKIE

ALLOWED_ORIGIN = "http://127.0.0.1:5173"
PASSWORD = "correct horse battery staple"

ClientFactory = Callable[[], httpx.AsyncClient]


def _unique_email() -> str:
    return f"user-{uuid.uuid4().hex[:12]}@example.test"


async def _register(
    client: httpx.AsyncClient, *, email: str | None = None, org_name: str = "Acme AI"
) -> dict:
    response = await client.post(
        "/v1/auth/register",
        json={
            "email": email or _unique_email(),
            "password": PASSWORD,
            "name": "Test User",
            "org_name": f"{org_name} {uuid.uuid4().hex[:6]}",
        },
    )
    assert response.status_code == 201, response.text
    return response.json()


def _csrf_headers(client: httpx.AsyncClient, *, origin: str = ALLOWED_ORIGIN) -> dict[str, str]:
    return {"X-VL-CSRF": client.cookies[CSRF_COOKIE], "Origin": origin}


async def _login(client: httpx.AsyncClient, email: str, password: str = PASSWORD) -> httpx.Response:
    return await client.post("/v1/auth/login", json={"email": email, "password": password})


async def test_register_bootstraps_org_and_session(api_client: httpx.AsyncClient) -> None:
    email = _unique_email()
    body = await _register(api_client, email=email)

    assert body["auth"] == "session"
    assert body["user"]["email"] == email
    assert body["org"]["role"] == "owner"
    assert body["org"]["slug"]
    assert api_client.cookies[SESSION_COOKIE]
    assert api_client.cookies[CSRF_COOKIE]

    me = await api_client.get("/v1/auth/me")
    assert me.status_code == 200, me.text
    assert me.json()["org"]["id"] == body["org"]["id"]


async def test_register_rejects_duplicate_email(api_client: httpx.AsyncClient) -> None:
    email = _unique_email()
    await _register(api_client, email=email)
    duplicate = await api_client.post(
        "/v1/auth/register",
        json={
            "email": email,
            "password": PASSWORD,
            "name": "Someone Else",
            "org_name": "Other Org",
        },
    )
    assert duplicate.status_code == 409
    assert duplicate.json()["code"] == "conflict"


async def test_register_validates_input(api_client: httpx.AsyncClient) -> None:
    response = await api_client.post(
        "/v1/auth/register",
        json={"email": "not-an-email", "password": "short", "name": "", "org_name": ""},
    )
    assert response.status_code == 422
    body = response.json()
    assert body["code"] == "validation_failed"
    assert len(body["errors"]) >= 3


async def test_login_logout_and_session_revocation(
    api_client: httpx.AsyncClient, client_factory: ClientFactory
) -> None:
    email = _unique_email()
    await _register(api_client, email=email)
    registration_session = api_client.cookies[SESSION_COOKIE]

    # A second login issues a new opaque session token (rotation).
    login = await _login(api_client, email)
    assert login.status_code == 200, login.text
    assert api_client.cookies[SESSION_COOKIE] != registration_session
    current_session = api_client.cookies[SESSION_COOKIE]

    logout = await api_client.post("/v1/auth/logout", headers=_csrf_headers(api_client))
    assert logout.status_code == 204
    assert (await api_client.get("/v1/auth/me")).status_code == 401

    # The revoked token cannot be replayed.
    replay = client_factory()
    replay.cookies.set(SESSION_COOKIE, current_session)
    assert (await replay.get("/v1/auth/me")).status_code == 401


async def test_login_failures_are_generic(api_client: httpx.AsyncClient) -> None:
    email = _unique_email()
    await _register(api_client, email=email)
    await api_client.post("/v1/auth/logout", headers=_csrf_headers(api_client))

    wrong = await _login(api_client, email, "wrong password entirely")
    unknown = await _login(api_client, _unique_email(), PASSWORD)
    assert wrong.status_code == unknown.status_code == 401
    assert wrong.json()["detail"] == unknown.json()["detail"] == "invalid email or password"


async def test_cookie_mutations_require_csrf(api_client: httpx.AsyncClient) -> None:
    await _register(api_client)
    payload = {"name": "deploy key", "scopes": ["read"]}

    missing = await api_client.post("/v1/api-keys", json=payload)
    assert missing.status_code == 403

    wrong = await api_client.post(
        "/v1/api-keys",
        json=payload,
        headers={"X-VL-CSRF": "not-the-token", "Origin": ALLOWED_ORIGIN},
    )
    assert wrong.status_code == 403

    bad_origin = await api_client.post(
        "/v1/api-keys",
        json=payload,
        headers=_csrf_headers(api_client, origin="https://evil.example"),
    )
    assert bad_origin.status_code == 403

    ok = await api_client.post("/v1/api-keys", json=payload, headers=_csrf_headers(api_client))
    assert ok.status_code == 201, ok.text


async def test_api_key_lifecycle_and_scopes(
    api_client: httpx.AsyncClient, client_factory: ClientFactory
) -> None:
    await _register(api_client)

    admin = await api_client.post(
        "/v1/api-keys",
        json={"name": "admin key", "scopes": ["admin"]},
        headers=_csrf_headers(api_client),
    )
    assert admin.status_code == 201, admin.text
    admin_body = admin.json()
    assert admin_body["key"].startswith("vl_live_")
    assert admin_body["key_last4"] == admin_body["key"][-4:]

    admin_client = client_factory()
    admin_client.headers["Authorization"] = f"Bearer {admin_body['key']}"
    listed = await admin_client.get("/v1/api-keys")
    assert listed.status_code == 200, listed.text
    assert [item["id"] for item in listed.json()["items"]] == [admin_body["id"]]

    read_key = await api_client.post(
        "/v1/api-keys",
        json={"name": "read key", "scopes": ["read"]},
        headers=_csrf_headers(api_client),
    )
    read_client = client_factory()
    read_client.headers["Authorization"] = f"Bearer {read_key.json()['key']}"
    assert (await read_client.get("/v1/api-keys")).status_code == 200
    assert (await read_client.post("/v1/api-keys", json={"name": "nope"})).status_code == 403

    ingest_key = await api_client.post(
        "/v1/api-keys",
        json={"name": "ingest key", "scopes": ["ingest"]},
        headers=_csrf_headers(api_client),
    )
    ingest_client = client_factory()
    ingest_client.headers["Authorization"] = f"Bearer {ingest_key.json()['key']}"
    assert (await ingest_client.get("/v1/api-keys")).status_code == 403
    assert (await ingest_client.get("/v1/auth/me")).status_code == 200

    # Revoking the admin key makes it unusable immediately.
    revoked = await api_client.delete(
        f"/v1/api-keys/{admin_body['id']}", headers=_csrf_headers(api_client)
    )
    assert revoked.status_code == 204
    assert (await admin_client.get("/v1/api-keys")).status_code == 401


async def test_api_key_last_used_is_touched_at_most_once_a_minute(
    api_client: httpx.AsyncClient, client_factory: ClientFactory, db_conn
) -> None:
    await _register(api_client)
    created = await api_client.post(
        "/v1/api-keys",
        json={"name": "hot path key", "scopes": ["read"]},
        headers=_csrf_headers(api_client),
    )
    key_id = created.json()["id"]
    key_client = client_factory()
    key_client.headers["Authorization"] = f"Bearer {created.json()['key']}"

    assert (await key_client.get("/v1/auth/me")).status_code == 200
    with db_conn.cursor() as cur:
        cur.execute("SELECT last_used_at FROM api_keys WHERE id = %s", (key_id,))
        first_use = cur.fetchone()[0]
    db_conn.commit()
    assert first_use is not None

    # Within the throttle window a second use leaves the timestamp untouched.
    with db_conn.cursor() as cur:
        cur.execute("UPDATE api_keys SET last_used_at = now() WHERE id = %s", (key_id,))
        cur.execute("SELECT last_used_at FROM api_keys WHERE id = %s", (key_id,))
        pinned = cur.fetchone()[0]
    db_conn.commit()
    assert (await key_client.get("/v1/auth/me")).status_code == 200
    with db_conn.cursor() as cur:
        cur.execute("SELECT last_used_at FROM api_keys WHERE id = %s", (key_id,))
        unchanged = cur.fetchone()[0]
    db_conn.commit()
    assert unchanged == pinned

    # Once stale, the next use refreshes it.
    with db_conn.cursor() as cur:
        cur.execute(
            "UPDATE api_keys SET last_used_at = now() - interval '2 minutes' WHERE id = %s",
            (key_id,),
        )
    db_conn.commit()
    assert (await key_client.get("/v1/auth/me")).status_code == 200
    with db_conn.cursor() as cur:
        cur.execute("SELECT last_used_at FROM api_keys WHERE id = %s", (key_id,))
        refreshed = cur.fetchone()[0]
    db_conn.commit()
    assert refreshed > pinned


async def test_session_last_used_is_touched_at_most_once_a_minute(
    api_client: httpx.AsyncClient, db_conn
) -> None:
    user = await _register(api_client)
    with db_conn.cursor() as cur:
        cur.execute(
            """
            SELECT id, last_used_at FROM sessions
            WHERE user_id = %s AND revoked_at IS NULL
            """,
            (user["user"]["id"],),
        )
        session_id, first_use = cur.fetchone()
    db_conn.commit()
    assert first_use is not None

    # Within the throttle window a request leaves last_used_at untouched so the
    # hot path does not rewrite the session row on every call.
    with db_conn.cursor() as cur:
        cur.execute("UPDATE sessions SET last_used_at = now() WHERE id = %s", (session_id,))
        cur.execute("SELECT last_used_at FROM sessions WHERE id = %s", (session_id,))
        pinned = cur.fetchone()[0]
    db_conn.commit()
    assert (await api_client.get("/v1/auth/me")).status_code == 200
    with db_conn.cursor() as cur:
        cur.execute("SELECT last_used_at FROM sessions WHERE id = %s", (session_id,))
        unchanged = cur.fetchone()[0]
    db_conn.commit()
    assert unchanged == pinned

    # Once stale, the next request refreshes it (idle expiry needs minute precision).
    with db_conn.cursor() as cur:
        cur.execute(
            "UPDATE sessions SET last_used_at = now() - interval '2 minutes' WHERE id = %s",
            (session_id,),
        )
    db_conn.commit()
    assert (await api_client.get("/v1/auth/me")).status_code == 200
    with db_conn.cursor() as cur:
        cur.execute("SELECT last_used_at FROM sessions WHERE id = %s", (session_id,))
        refreshed = cur.fetchone()[0]
    db_conn.commit()
    assert refreshed > pinned


async def test_api_keys_are_tenant_isolated(
    api_client: httpx.AsyncClient, client_factory: ClientFactory
) -> None:
    await _register(api_client)
    other = client_factory()
    await _register(other)

    key = await api_client.post(
        "/v1/api-keys",
        json={"name": "a key", "scopes": ["read"]},
        headers=_csrf_headers(api_client),
    )
    key_id = key.json()["id"]

    # The other tenant sees neither the key nor an existence leak.
    cross = await other.delete(f"/v1/api-keys/{key_id}", headers=_csrf_headers(other))
    assert cross.status_code == 404
    listed = await other.get("/v1/api-keys")
    assert listed.json()["items"] == []


async def test_api_key_create_rejects_unknown_scope(api_client: httpx.AsyncClient) -> None:
    await _register(api_client)
    response = await api_client.post(
        "/v1/api-keys",
        json={"name": "bad", "scopes": ["root"]},
        headers=_csrf_headers(api_client),
    )
    assert response.status_code == 422


async def test_login_rate_limit_returns_429(
    api_client: httpx.AsyncClient,
    api_settings,
    db_conn,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Freeze the clock mid-window so a minute boundary cannot reset the counters.
    # Anchor to the current time: the production cleanup drops windows older than
    # a day relative to the database clock, which would erase a stale frozen one.
    from datetime import datetime

    from veritas_api.identity import service as identity_service

    frozen = datetime.now(UTC).replace(second=30, microsecond=0)
    monkeypatch.setattr(identity_service, "_utcnow", lambda: frozen)

    # Clear windows left by other tests and lower the limit for this test only.
    with db_conn.cursor() as cur:
        cur.execute("DELETE FROM rate_limits")
    db_conn.commit()
    api_settings.rate_limit_login_per_min = 2
    email = _unique_email()
    try:
        assert (await _login(api_client, email)).status_code == 401
        assert (await _login(api_client, email)).status_code == 401
        limited = await _login(api_client, email)
        assert limited.status_code == 429
        assert limited.json()["code"] == "rate_limited"
        assert int(limited.headers["Retry-After"]) >= 1
    finally:
        api_settings.rate_limit_login_per_min = 1000


async def test_no_secrets_are_logged(
    api_client: httpx.AsyncClient, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    email = _unique_email()
    await _register(api_client, email=email)
    session = api_client.cookies[SESSION_COOKIE]
    csrf = api_client.cookies[CSRF_COOKIE]
    created = await api_client.post(
        "/v1/api-keys",
        json={"name": "logged key", "scopes": ["admin"]},
        headers=_csrf_headers(api_client),
    )
    full_key = created.json()["key"]
    await _login(api_client, email)

    logs = caplog.text
    for secret in (PASSWORD, session, csrf, full_key):
        assert secret not in logs


async def test_expired_session_is_rejected_and_revoked(
    api_client: httpx.AsyncClient, db_conn
) -> None:
    body = await _register(api_client)
    with db_conn.cursor() as cur:
        cur.execute(
            "UPDATE sessions SET expires_at = now() - interval '1 minute' WHERE org_id = %s",
            (body["org"]["id"],),
        )
    db_conn.commit()

    assert (await api_client.get("/v1/auth/me")).status_code == 401
    with db_conn.cursor() as cur:
        cur.execute(
            "SELECT count(*) FROM sessions WHERE org_id = %s AND revoked_at IS NULL",
            (body["org"]["id"],),
        )
        assert cur.fetchone() == (0,)


async def test_disabled_user_session_is_rejected(api_client: httpx.AsyncClient, db_conn) -> None:
    body = await _register(api_client)
    with db_conn.cursor() as cur:
        cur.execute("UPDATE users SET status = 'disabled' WHERE id = %s", (body["user"]["id"],))
    db_conn.commit()
    assert (await api_client.get("/v1/auth/me")).status_code == 401


async def test_expired_api_key_is_rejected(
    api_client: httpx.AsyncClient, client_factory: ClientFactory, db_conn
) -> None:
    await _register(api_client)
    created = await api_client.post(
        "/v1/api-keys",
        json={"name": "short lived", "scopes": ["read"]},
        headers=_csrf_headers(api_client),
    )
    key_id = created.json()["id"]
    with db_conn.cursor() as cur:
        cur.execute(
            "UPDATE api_keys SET expires_at = now() - interval '1 minute' WHERE id = %s",
            (key_id,),
        )
    db_conn.commit()

    key_client = client_factory()
    key_client.headers["Authorization"] = f"Bearer {created.json()['key']}"
    assert (await key_client.get("/v1/api-keys")).status_code == 401


async def test_api_key_create_rejects_unknown_project(api_client: httpx.AsyncClient) -> None:
    await _register(api_client)
    response = await api_client.post(
        "/v1/api-keys",
        json={"name": "project key", "scopes": ["read"], "project_id": str(uuid.uuid4())},
        headers=_csrf_headers(api_client),
    )
    assert response.status_code == 404


async def test_api_key_expiry_validation(api_client: httpx.AsyncClient) -> None:
    await _register(api_client)
    for expires_at in ("2020-01-01T00:00:00Z", "2030-01-01T00:00:00"):
        response = await api_client.post(
            "/v1/api-keys",
            json={"name": "expiring", "scopes": ["read"], "expires_at": expires_at},
            headers=_csrf_headers(api_client),
        )
        assert response.status_code == 422


async def test_login_org_selection(
    api_client: httpx.AsyncClient, client_factory: ClientFactory, db_conn
) -> None:
    first = await _register(api_client)
    email = first["user"]["email"]
    other = client_factory()
    second = await _register(other)
    with db_conn.cursor() as cur:
        cur.execute(
            "INSERT INTO org_memberships (org_id, user_id, role) VALUES (%s, %s, 'auditor')",
            (second["org"]["id"], first["user"]["id"]),
        )
    db_conn.commit()

    selected = await api_client.post(
        "/v1/auth/login", json={"email": email, "password": PASSWORD, "org_id": second["org"]["id"]}
    )
    assert selected.status_code == 200, selected.text
    assert selected.json()["org"]["id"] == second["org"]["id"]
    assert selected.json()["org"]["role"] == "auditor"

    forbidden = await api_client.post(
        "/v1/auth/login",
        json={"email": email, "password": PASSWORD, "org_id": str(uuid.uuid4())},
    )
    assert forbidden.status_code == 403


async def test_invalid_db_role_name_is_rejected(api_settings) -> None:
    from veritas_api.db import tenant_connection

    settings = api_settings.model_copy(update={"db_role": "bad role; drop"})
    with pytest.raises(ValueError, match="simple role name"):
        async with tenant_connection(settings):
            pass
