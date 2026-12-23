"""Webhook SSRF protection and HMAC signing (DESIGN §9.10, §11 threat model).

Outbound webhook URLs must be HTTPS (HTTP only for localhost in development), and
every hostname is resolved and rejected when any address is not globally routable:
private, loopback, link-local (including cloud metadata), multicast, reserved or
unspecified. Resolution is repeated at delivery time to defeat DNS rebinding, and
redirects are never followed.
"""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import ipaddress
import socket
import time
from collections.abc import Callable
from urllib.parse import urlsplit

from ..errors import ValidationFailed

_LOCAL_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})
_DEFAULT_PORTS = {"http": 80, "https": 443}
SIGNATURE_TOLERANCE_SECONDS = 300


def resolve_host(host: str, port: int) -> list[str]:
    """Resolve a hostname to its IP addresses (blocking; call via a thread)."""
    infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    return sorted({str(info[4][0]) for info in infos})


async def validate_webhook_url(
    url: str,
    *,
    allow_http_localhost: bool,
    resolver: Callable[[str, int], list[str]] = resolve_host,
) -> None:
    """Reject non-HTTPS, credential-bearing or non-public webhook URLs."""
    try:
        parsed = urlsplit(url)
        port = parsed.port or _DEFAULT_PORTS.get(parsed.scheme)
    except ValueError as exc:
        raise ValidationFailed(f"invalid webhook URL: {exc}") from exc
    if parsed.scheme not in ("http", "https"):
        raise ValidationFailed("webhook URL must use http or https")
    if parsed.username is not None or parsed.password is not None:
        raise ValidationFailed("webhook URL must not contain credentials")
    host = parsed.hostname
    if not host:
        raise ValidationFailed("webhook URL must include a host")
    if parsed.scheme == "http":
        if not (allow_http_localhost and host in _LOCAL_HOSTS):
            raise ValidationFailed(
                "webhook URL must use https (http is allowed only for localhost in development)"
            )
        return
    if allow_http_localhost and host in _LOCAL_HOSTS:
        return
    assert port is not None
    try:
        addresses = await asyncio.to_thread(resolver, host, port)
    except OSError as exc:
        raise ValidationFailed(f"could not resolve webhook host: {exc}") from exc
    if not addresses:
        raise ValidationFailed("webhook host did not resolve to any address")
    for address in addresses:
        try:
            parsed_address = ipaddress.ip_address(address)
        except ValueError as exc:
            raise ValidationFailed(
                f"webhook host resolved to an invalid address: {address}"
            ) from exc
        if not parsed_address.is_global:
            raise ValidationFailed(
                "webhook URL resolves to a private, loopback or link-local address"
            )


def sign_payload(secret: bytes, *, timestamp: int, body: bytes) -> str:
    """``X-VL-Signature: t=<unix>,v1=<hex hmac-sha256(secret, t + "." + body)>``."""
    digest = hmac.new(secret, f"{timestamp}.".encode() + body, hashlib.sha256).hexdigest()
    return f"t={timestamp},v1={digest}"


def verify_signature(
    header: str,
    secret: bytes,
    body: bytes,
    *,
    tolerance: int = SIGNATURE_TOLERANCE_SECONDS,
    now: int | None = None,
) -> bool:
    """Check a signature header, including the replay window. Used by tests and receivers."""
    parts: dict[str, str] = {}
    for piece in header.split(","):
        name, _, value = piece.partition("=")
        if value:
            parts[name.strip()] = value.strip()
    try:
        timestamp = int(parts["t"])
        provided = parts["v1"]
    except KeyError, ValueError:
        return False
    current = int(time.time()) if now is None else now
    if abs(current - timestamp) > tolerance:
        return False
    expected = hmac.new(secret, f"{timestamp}.".encode() + body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, provided)


__all__ = [
    "SIGNATURE_TOLERANCE_SECONDS",
    "resolve_host",
    "sign_payload",
    "validate_webhook_url",
    "verify_signature",
]
