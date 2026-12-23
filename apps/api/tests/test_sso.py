"""OIDC SSO: authorization flow, JIT provisioning, group mapping and state/nonce checks."""

from __future__ import annotations

import base64
import json
import time
import uuid
from typing import Any

import httpx
import pytest
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import padding, rsa

from veritas_api.identity import oidc
from veritas_api.identity import routes as identity_routes

from .helpers import csrf_headers, register_user

ISSUER = "https://idp.example.test"
KID = "test-key"
CLIENT_ID = "vl-test-client"


def _b64(value: bytes) -> str:
    return base64.urlsafe_b64encode(value).rstrip(b"=").decode()


def _jwk(key: rsa.RSAPrivateKey) -> dict[str, Any]:
    numbers = key.public_key().public_numbers()
    return {
        "kty": "RSA",
        "kid": KID,
        "use": "sig",
        "alg": "RS256",
        "n": _b64(numbers.n.to_bytes((numbers.n.bit_length() + 7) // 8, "big")),
        "e": _b64(numbers.e.to_bytes((numbers.e.bit_length() + 7) // 8, "big")),
    }


def _sign(key: rsa.RSAPrivateKey, claims: dict[str, Any]) -> str:
    header = _b64(json.dumps({"alg": "RS256", "typ": "JWT", "kid": KID}).encode())
    payload = _b64(json.dumps(claims).encode())
    signature = key.sign(f"{header}.{payload}".encode(), padding.PKCS1v15(), hashes.SHA256())
    return f"{header}.{payload}.{_b64(signature)}"


class MockIdp:
    def __init__(self, key: rsa.RSAPrivateKey) -> None:
        self.key = key
        self.nonce: str | None = None
        self.email = "sso-user@example.test"
        self.groups: list[str] = []
        self.claims: dict[str, Any] = {}

    def handler(self, request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if url == f"{ISSUER}/.well-known/openid-configuration":
            return httpx.Response(
                200,
                json={
                    "issuer": ISSUER,
                    "authorization_endpoint": f"{ISSUER}/authorize",
                    "token_endpoint": f"{ISSUER}/token",
                    "jwks_uri": f"{ISSUER}/jwks",
                },
            )
        if url == f"{ISSUER}/jwks":
            return httpx.Response(200, json={"keys": [_jwk(self.key)]})
        if url == f"{ISSUER}/token":
            assert request.method == "POST"
            claims = {
                "iss": ISSUER,
                "aud": CLIENT_ID,
                "exp": int(time.time()) + 300,
                "iat": int(time.time()),
                "nonce": self.nonce,
                "email": self.email,
                "email_verified": True,
                "name": "SSO User",
                "groups": self.groups,
                **self.claims,
            }
            return httpx.Response(
                200, json={"id_token": _sign(self.key, claims), "token_type": "Bearer"}
            )
        return httpx.Response(404)


@pytest.fixture(scope="module")
def rsa_key() -> rsa.RSAPrivateKey:
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


@pytest.fixture
def idp(monkeypatch: pytest.MonkeyPatch, rsa_key: rsa.RSAPrivateKey) -> MockIdp:
    mock = MockIdp(rsa_key)
    monkeypatch.setattr(
        identity_routes,
        "_oidc_client",
        lambda: httpx.AsyncClient(transport=httpx.MockTransport(mock.handler)),
    )
    return mock


async def _provider(api_client: httpx.AsyncClient, **overrides: Any) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "issuer": ISSUER,
        "client_id": CLIENT_ID,
        "client_secret": "super-secret",
        "allowed_domains": ["example.test"],
        "default_role": "viewer",
        "group_role_map": {"eng": "developer", "security": "admin"},
    }
    payload.update(overrides)
    response = await api_client.post(
        "/v1/auth/sso/providers", json=payload, headers=csrf_headers(api_client)
    )
    assert response.status_code == 201, response.text
    return response.json()


async def _start(api_client: httpx.AsyncClient, org_slug: str) -> dict[str, Any]:
    response = await api_client.get("/v1/auth/sso/start", params={"org_slug": org_slug})
    assert response.status_code == 200, response.text
    return response.json()


async def _callback(
    api_client: httpx.AsyncClient, settings: Any, idp: MockIdp, *, state: str | None = None
) -> httpx.Response:
    cookie = api_client.cookies.get("vl_sso_state")
    assert cookie
    payload = oidc.open_state(settings.session_secret, cookie)
    idp.nonce = payload["nonce"]
    return await api_client.get(
        "/v1/auth/sso/callback",
        params={"code": "test-code", "state": state if state is not None else payload["id"]},
    )


async def test_sso_login_jit_provisioning_and_group_mapping(
    api_client: httpx.AsyncClient,
    client_factory: Any,
    api_settings: Any,
    idp: MockIdp,
    db_conn: Any,
) -> None:
    owner = await register_user(api_client)
    org_slug = owner["org"]["slug"]
    org_id = owner["org"]["id"]
    created = await _provider(api_client)
    assert "client_secret" not in created
    assert created["allowed_domains"] == ["example.test"]

    idp.email = "new-user@example.test"
    idp.groups = ["eng"]
    started = await _start(api_client, org_slug)
    assert started["authorization_url"].startswith(f"{ISSUER}/authorize?")
    assert "code_challenge=" in started["authorization_url"]
    assert "code_challenge_method=S256" in started["authorization_url"]
    callback = await _callback(api_client, api_settings, idp)
    assert callback.status_code == 302, callback.text
    assert callback.headers["location"].endswith("/")
    assert "vl_session" in api_client.cookies

    me = await api_client.get("/v1/auth/me")
    assert me.status_code == 200
    assert me.json()["user"]["email"] == "new-user@example.test"
    assert me.json()["org"]["role"] == "developer"

    # Existing membership is not downgraded on a later login.
    idp.groups = []
    await _start(api_client, org_slug)
    assert (await _callback(api_client, api_settings, idp)).status_code == 302
    assert (await api_client.get("/v1/auth/me")).json()["org"]["role"] == "developer"

    # Default role applies to a second JIT user.
    second = client_factory()
    idp.email = "second-user@example.test"
    idp.groups = []
    await _start(second, org_slug)
    assert (await _callback(second, api_settings, idp)).status_code == 302
    assert (await second.get("/v1/auth/me")).json()["org"]["role"] == "viewer"

    with db_conn.cursor() as cur:
        cur.execute(
            """
            SELECT count(*) FROM ledger_events
            WHERE org_id = %s AND stream_id = 'access'
              AND envelope -> 'payload_inline' ->> 'action' = 'auth.sso_login'
            """,
            (org_id,),
        )
        assert cur.fetchone()[0] == 3


async def test_sso_state_nonce_and_cookie_failures(
    api_client: httpx.AsyncClient, api_settings: Any, idp: MockIdp, client_factory: Any
) -> None:
    owner = await register_user(api_client)
    await _provider(api_client)
    idp.email = "state-user@example.test"

    await _start(api_client, owner["org"]["slug"])
    mismatch = await _callback(api_client, api_settings, idp, state="not-the-state")
    assert mismatch.status_code == 422
    assert "state" in mismatch.json()["detail"].lower()

    await _start(api_client, owner["org"]["slug"])
    cookie = api_client.cookies.get("vl_sso_state")
    assert cookie
    payload = oidc.open_state(api_settings.session_secret, cookie)
    idp.nonce = "wrong-nonce"
    nonce_failure = await api_client.get(
        "/v1/auth/sso/callback", params={"code": "c", "state": payload["id"]}
    )
    assert nonce_failure.status_code == 422
    assert "nonce" in nonce_failure.json()["detail"].lower()

    await _start(api_client, owner["org"]["slug"])
    api_client.cookies.set("vl_sso_state", "tampered")
    tampered = await api_client.get(
        "/v1/auth/sso/callback", params={"code": "c", "state": "whatever"}
    )
    assert tampered.status_code == 422

    fresh = client_factory()
    no_cookie = await fresh.get("/v1/auth/sso/callback", params={"code": "c", "state": "s"})
    assert no_cookie.status_code == 422
    assert "cookie" in no_cookie.json()["detail"].lower()


async def test_sso_domain_and_provider_rules(
    api_client: httpx.AsyncClient, api_settings: Any, idp: MockIdp
) -> None:
    owner = await register_user(api_client)
    await _provider(api_client)
    org_slug = owner["org"]["slug"]

    idp.email = "user@evil.test"
    await _start(api_client, org_slug)
    wrong_domain = await _callback(api_client, api_settings, idp)
    assert wrong_domain.status_code == 403
    assert "domain" in wrong_domain.json()["detail"].lower()

    idp.email = "user@example.test"
    idp.claims = {"email_verified": False}
    await _start(api_client, org_slug)
    unverified = await _callback(api_client, api_settings, idp)
    assert unverified.status_code == 403
    idp.claims = {}

    unknown_org = await api_client.get(
        "/v1/auth/sso/start", params={"org_slug": f"missing-{uuid.uuid4().hex[:6]}"}
    )
    assert unknown_org.status_code == 404

    # A disabled provider is not offered for login.
    providers = (await api_client.get("/v1/auth/sso/providers")).json()["items"]
    disabled = await api_client.patch(
        f"/v1/auth/sso/providers/{providers[0]['id']}",
        json={"enabled": False},
        headers=csrf_headers(api_client),
    )
    assert disabled.status_code == 200
    unavailable = await api_client.get("/v1/auth/sso/start", params={"org_slug": org_slug})
    assert unavailable.status_code == 404


async def test_sso_provider_rbac_and_tenant_isolation(
    api_client: httpx.AsyncClient, client_factory: Any, db_conn: Any
) -> None:
    user = await register_user(api_client)
    org_id = user["org"]["id"]

    viewer = client_factory()
    second = await register_user(viewer)
    with db_conn.cursor() as cur:
        cur.execute(
            "INSERT INTO org_memberships (org_id, user_id, role) VALUES (%s, %s, 'viewer')",
            (org_id, second["user"]["id"]),
        )
    db_conn.commit()
    login = await viewer.post(
        "/v1/auth/login",
        json={
            "email": second["user"]["email"],
            "password": "correct horse battery staple",
            "org_id": org_id,
        },
    )
    assert login.status_code == 200
    assert (await viewer.get("/v1/auth/sso/providers")).status_code == 403
    assert (
        await viewer.post(
            "/v1/auth/sso/providers",
            json={
                "issuer": ISSUER,
                "client_id": "x",
                "client_secret": "y",
                "allowed_domains": ["example.test"],
            },
            headers=csrf_headers(viewer),
        )
    ).status_code == 403

    provider = await _provider(api_client)
    listed = await api_client.get("/v1/auth/sso/providers")
    assert [item["id"] for item in listed.json()["items"]] == [provider["id"]]
    assert "client_secret_enc" not in listed.json()["items"][0]

    invalid = await api_client.post(
        "/v1/auth/sso/providers",
        json={
            "issuer": ISSUER,
            "client_id": "x",
            "client_secret": "y",
            "allowed_domains": ["not a domain"],
        },
        headers=csrf_headers(api_client),
    )
    assert invalid.status_code == 422
    invalid_map = await api_client.post(
        "/v1/auth/sso/providers",
        json={
            "issuer": f"{ISSUER}/two",
            "client_id": "x",
            "client_secret": "y",
            "allowed_domains": ["example.test"],
            "group_role_map": {"eng": "owner"},
        },
        headers=csrf_headers(api_client),
    )
    assert invalid_map.status_code == 422

    updated = await api_client.patch(
        f"/v1/auth/sso/providers/{provider['id']}",
        json={"allowed_domains": ["example.test", "sub.example.test"]},
        headers=csrf_headers(api_client),
    )
    assert updated.status_code == 200
    assert updated.json()["allowed_domains"] == ["example.test", "sub.example.test"]

    outsider = client_factory()
    await register_user(outsider)
    assert (await outsider.get("/v1/auth/sso/providers")).json()["items"] == []
    assert (
        await outsider.patch(
            f"/v1/auth/sso/providers/{provider['id']}",
            json={"enabled": False},
            headers=csrf_headers(outsider),
        )
    ).status_code == 404

    removed = await api_client.delete(
        f"/v1/auth/sso/providers/{provider['id']}", headers=csrf_headers(api_client)
    )
    assert removed.status_code == 204
    assert (await api_client.get("/v1/auth/sso/providers")).json()["items"] == []
