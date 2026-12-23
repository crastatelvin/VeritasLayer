"""Minimal OIDC relying-party client (authorization code + PKCE).

Supports discovery, the authorization redirect, code exchange and RS256 ID-token
verification (issuer, audience, expiry and nonce). Only the standard library,
httpx and ``cryptography`` are used; the verifier never trusts unverified claims.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import ipaddress
import json
import secrets
import time
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlencode, urlsplit

import httpx
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import padding, rsa

from ..errors import ValidationFailed


class OidcError(ValidationFailed):
    """The identity provider response could not be trusted."""


@dataclass(frozen=True)
class OidcConfig:
    issuer: str
    authorization_endpoint: str
    token_endpoint: str
    jwks_uri: str


def _b64url_decode(value: str) -> bytes:
    return base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))


def _b64url_encode(value: bytes) -> str:
    return base64.urlsafe_b64encode(value).rstrip(b"=").decode()


def pkce_pair() -> tuple[str, str]:
    """Return ``(code_verifier, code_challenge)`` using S256."""
    verifier = secrets.token_urlsafe(48)
    challenge = _b64url_encode(hashlib.sha256(verifier.encode()).digest())
    return verifier, challenge


def check_issuer(issuer: str, *, allow_http_localhost: bool) -> str:
    issuer = issuer.strip().rstrip("/")
    parsed = urlsplit(issuer)
    if parsed.scheme != "https" and not (
        allow_http_localhost
        and parsed.scheme == "http"
        and parsed.hostname in {"127.0.0.1", "localhost"}
    ):
        raise ValidationFailed(
            "OIDC issuer must use https (http is allowed only for localhost in development)"
        )
    host = parsed.hostname
    if not host:
        raise ValidationFailed("OIDC issuer must include a host")
    if allow_http_localhost and host in {"localhost", "127.0.0.1", "::1"}:
        return issuer
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        pass  # A DNS name: discovery resolves it at request time.
    else:
        if not address.is_global:
            raise ValidationFailed("OIDC issuer must be a publicly routable address")
    return issuer


async def discover(
    issuer: str, client: httpx.AsyncClient, *, allow_http_localhost: bool = False
) -> OidcConfig:
    issuer = check_issuer(issuer, allow_http_localhost=allow_http_localhost)
    response = await client.get(f"{issuer}/.well-known/openid-configuration")
    if response.status_code != 200:
        raise OidcError(f"OIDC discovery failed with status {response.status_code}")
    try:
        data = response.json()
    except ValueError as exc:
        raise OidcError("OIDC discovery document is not JSON") from exc
    for field in ("authorization_endpoint", "token_endpoint", "jwks_uri"):
        value = data.get(field)
        if not isinstance(value, str) or not value.startswith(
            ("https://", "http://127.0.0.1", "http://localhost")
        ):
            raise OidcError(f"OIDC discovery is missing a valid {field}")
    discovered_issuer = data.get("issuer")
    if isinstance(discovered_issuer, str) and discovered_issuer.rstrip("/") != issuer:
        raise OidcError("OIDC discovery issuer does not match the configured issuer")
    return OidcConfig(
        issuer=issuer,
        authorization_endpoint=data["authorization_endpoint"],
        token_endpoint=data["token_endpoint"],
        jwks_uri=data["jwks_uri"],
    )


def authorization_url(
    config: OidcConfig,
    *,
    client_id: str,
    redirect_uri: str,
    state: str,
    nonce: str,
    code_challenge: str,
    scopes: str = "openid email profile",
) -> str:
    query = urlencode(
        {
            "response_type": "code",
            "client_id": client_id,
            "redirect_uri": redirect_uri,
            "scope": scopes,
            "state": state,
            "nonce": nonce,
            "code_challenge": code_challenge,
            "code_challenge_method": "S256",
        }
    )
    return f"{config.authorization_endpoint}?{query}"


async def exchange_code(
    config: OidcConfig,
    client: httpx.AsyncClient,
    *,
    client_id: str,
    client_secret: str,
    code: str,
    code_verifier: str,
    redirect_uri: str,
) -> dict[str, Any]:
    response = await client.post(
        config.token_endpoint,
        data={
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": redirect_uri,
            "client_id": client_id,
            "code_verifier": code_verifier,
        },
        auth=(client_id, client_secret),
    )
    if response.status_code != 200:
        raise OidcError(f"OIDC token exchange failed with status {response.status_code}")
    try:
        payload = response.json()
    except ValueError as exc:
        raise OidcError("OIDC token response is not JSON") from exc
    if not isinstance(payload.get("id_token"), str):
        raise OidcError("OIDC token response has no id_token")
    return dict(payload)


async def fetch_jwks(config: OidcConfig, client: httpx.AsyncClient) -> list[dict[str, Any]]:
    response = await client.get(config.jwks_uri)
    if response.status_code != 200:
        raise OidcError(f"OIDC JWKS fetch failed with status {response.status_code}")
    try:
        keys = response.json().get("keys")
    except ValueError as exc:
        raise OidcError("OIDC JWKS is not JSON") from exc
    if not isinstance(keys, list):
        raise OidcError("OIDC JWKS has no keys")
    return keys


def _rsa_key(jwk: dict[str, Any]) -> rsa.RSAPublicKey:
    if jwk.get("kty") != "RSA":
        raise OidcError("unsupported signing key type")
    try:
        modulus = int.from_bytes(_b64url_decode(jwk["n"]), "big")
        exponent = int.from_bytes(_b64url_decode(jwk["e"]), "big")
    except (KeyError, ValueError) as exc:
        raise OidcError("signing key is malformed") from exc
    return rsa.RSAPublicNumbers(exponent, modulus).public_key()


def verify_id_token(
    id_token: str,
    jwks: list[dict[str, Any]],
    *,
    issuer: str,
    client_id: str,
    nonce: str,
    now: int | None = None,
) -> dict[str, Any]:
    """Verify an RS256 ID token and return its claims, or raise :class:`OidcError`."""
    parts = id_token.split(".")
    if len(parts) != 3:
        raise OidcError("id_token is not a JWT")
    header_b64, payload_b64, signature_b64 = parts
    try:
        header = json.loads(_b64url_decode(header_b64))
        claims = json.loads(_b64url_decode(payload_b64))
        signature = _b64url_decode(signature_b64)
    except (ValueError, json.JSONDecodeError) as exc:
        raise OidcError("id_token is malformed") from exc
    if header.get("alg") != "RS256":
        raise OidcError("id_token must use RS256")

    key = next(
        (
            jwk
            for jwk in jwks
            if jwk.get("kid") == header.get("kid") and jwk.get("use", "sig") == "sig"
        ),
        None,
    )
    if key is None:
        raise OidcError("id_token signing key was not found in the JWKS")
    try:
        _rsa_key(key).verify(
            signature,
            f"{header_b64}.{payload_b64}".encode(),
            padding.PKCS1v15(),
            hashes.SHA256(),
        )
    except InvalidSignature as exc:
        raise OidcError("id_token signature is invalid") from exc

    current = int(time.time()) if now is None else now
    if str(claims.get("iss", "")).rstrip("/") != issuer.rstrip("/"):
        raise OidcError("id_token issuer mismatch")
    audience = claims.get("aud")
    audiences = audience if isinstance(audience, list) else [audience]
    if client_id not in audiences:
        raise OidcError("id_token audience mismatch")
    if len(audiences) > 1 and claims.get("azp") != client_id:
        raise OidcError("id_token authorized party mismatch")
    expires = claims.get("exp")
    if not isinstance(expires, int) or current >= expires:
        raise OidcError("id_token is expired")
    issued = claims.get("iat")
    if isinstance(issued, int) and issued > current + 300:
        raise OidcError("id_token was issued in the future")
    token_nonce = claims.get("nonce")
    if not isinstance(token_nonce, str) or not hmac.compare_digest(token_nonce, nonce):
        raise OidcError("id_token nonce mismatch")
    return dict(claims)


def new_state_nonce() -> tuple[str, str]:
    return secrets.token_urlsafe(24), secrets.token_urlsafe(24)


def _state_key(secret: str) -> bytes:
    return hashlib.sha256(("sso-state:" + secret).encode()).digest()


def seal_state(secret: str, payload: dict[str, Any]) -> str:
    from ..crypto import encrypt_payload

    sealed = encrypt_payload(json.dumps(payload).encode(), _state_key(secret), b"vl-sso-state")
    return _b64url_encode(sealed)


def open_state(secret: str, value: str, *, now: int | None = None) -> dict[str, Any]:
    from ..crypto import decrypt_payload

    try:
        raw = decrypt_payload(_b64url_decode(value), _state_key(secret), b"vl-sso-state")
        payload = json.loads(raw)
    except Exception as exc:
        raise OidcError("SSO state is invalid or expired") from exc
    if not isinstance(payload, dict):
        raise OidcError("SSO state is invalid")
    current = int(time.time()) if now is None else now
    if int(payload.get("expires_at", 0)) <= current:
        raise OidcError("SSO state has expired")
    if payload.get("id") is None:
        raise OidcError("SSO state is invalid")
    return payload


def state_payload(
    *,
    state: str,
    org_id: str,
    provider_id: str,
    nonce: str,
    verifier: str,
    redirect_uri: str,
) -> dict[str, Any]:
    return {
        "id": state,
        "org_id": org_id,
        "provider_id": provider_id,
        "nonce": nonce,
        "verifier": verifier,
        "redirect_uri": redirect_uri,
        "expires_at": int(time.time()) + 600,
    }


__all__ = [
    "OidcConfig",
    "OidcError",
    "authorization_url",
    "check_issuer",
    "discover",
    "exchange_code",
    "fetch_jwks",
    "new_state_nonce",
    "open_state",
    "pkce_pair",
    "seal_state",
    "state_payload",
    "verify_id_token",
]
