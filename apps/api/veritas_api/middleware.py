"""Pure ASGI middleware: request IDs, access logging, metrics, security headers."""

from __future__ import annotations

import re
import time
import uuid
from collections.abc import Iterable
from typing import Any

from starlette.types import ASGIApp, Message, Receive, Scope, Send

from .errors import problem_response
from .log import get_logger, request_id_var
from .metrics import HTTP_REQUEST_DURATION_SECONDS, HTTP_REQUESTS_TOTAL
from .settings import Settings

access_log = get_logger("access")

# \Z (not $) so a trailing newline cannot slip through header/log injection.
_REQUEST_ID_RE = re.compile(r"^[A-Za-z0-9._-]{1,128}\Z")


def _header(scope: Scope, name: bytes) -> str | None:
    headers: Iterable[tuple[bytes, bytes]] = scope.get("headers", [])
    for key, value in headers:
        if key.lower() == name:
            return value.decode("latin-1")
    return None


def _route_label(scope: Scope) -> str:
    route: Any = scope.get("route")
    path = getattr(route, "path", None)
    if isinstance(path, str):
        return path
    raw_path: str = scope.get("path", "")
    return (
        raw_path if raw_path in {"/healthz", "/readyz", "/metrics", "/v1/version"} else "unmatched"
    )


class RequestContextMiddleware:
    """Assigns a request ID, records access logs and HTTP metrics."""

    def __init__(self, app: ASGIApp, settings: Settings) -> None:
        self.app = app
        self.settings = settings
        self.header_name = settings.request_id_header
        self.header_key = settings.request_id_header.lower().encode("latin-1")

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        incoming = _header(scope, self.header_key)
        request_id = (
            incoming if incoming and _REQUEST_ID_RE.match(incoming) else f"req_{uuid.uuid4().hex}"
        )
        scope.setdefault("state", {})["request_id"] = request_id
        token = request_id_var.set(request_id)
        started = time.perf_counter()
        status_code = 500
        response_started = False

        async def send_wrapper(message: Message) -> None:
            nonlocal status_code, response_started
            if message["type"] == "http.response.start":
                response_started = True
                status_code = int(message["status"])
                headers = list(message.get("headers", []))
                headers.append((self.header_key, request_id.encode("latin-1")))
                message["headers"] = headers
            await send(message)

        method = scope.get("method", "GET")
        try:
            await self.app(scope, receive, send_wrapper)
        except Exception:
            if response_started:
                raise
            access_log.exception("unhandled exception", extra={"event": "unhandled_exception"})
            error_response = problem_response(
                status_code=500,
                code="internal_error",
                title="Internal Server Error",
                detail="An unexpected error occurred. Quote request_id when contacting support.",
                request_id=request_id,
            )
            await error_response(scope, receive, send_wrapper)
        finally:
            elapsed = time.perf_counter() - started
            route = _route_label(scope)
            if not response_started:
                status_code = 500
            HTTP_REQUESTS_TOTAL.labels(method=method, route=route, status=str(status_code)).inc()
            HTTP_REQUEST_DURATION_SECONDS.labels(method=method, route=route).observe(elapsed)
            access_log.info(
                "request",
                extra={
                    "method": method,
                    "path": scope.get("path", ""),
                    "route": route,
                    "status": status_code,
                    "latency_ms": round(elapsed * 1000, 2),
                },
            )
            request_id_var.reset(token)


class _BodyTooLarge(Exception):
    """Internal signal: the request body crossed the configured limit."""


class BodySizeLimitMiddleware:
    """Rejects request bodies above ``VERITAS_MAX_REQUEST_BYTES`` before parsing.

    Content-Length is checked up front for regular requests; chunked bodies are
    counted as they stream and aborted with ``413`` once the limit is crossed.
    """

    def __init__(self, app: ASGIApp, settings: Settings) -> None:
        self.app = app
        self.max_bytes = settings.max_request_bytes

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope.get("method") not in {"POST", "PUT", "PATCH"}:
            await self.app(scope, receive, send)
            return

        declared = _header(scope, b"content-length")
        if declared is not None:
            try:
                too_large = int(declared) > self.max_bytes
            except ValueError:
                too_large = False
            if too_large:
                await self._reject(scope, receive, send)
                return

        received = 0
        response_started = False

        async def limited_receive() -> Message:
            nonlocal received
            message = await receive()
            if message["type"] == "http.request":
                received += len(message.get("body", b""))
                if received > self.max_bytes:
                    raise _BodyTooLarge
            return message

        async def guarded_send(message: Message) -> None:
            nonlocal response_started
            if message["type"] == "http.response.start":
                response_started = True
            await send(message)

        try:
            await self.app(scope, limited_receive, guarded_send)
        except _BodyTooLarge:
            if response_started:
                raise
            await self._reject(scope, receive, send)

    async def _reject(self, scope: Scope, receive: Receive, send: Send) -> None:
        response = problem_response(
            status_code=413,
            code="payload_too_large",
            title="Payload Too Large",
            detail=f"Request body exceeds the {self.max_bytes}-byte limit",
        )
        await response(scope, receive, send)


class SecurityHeadersMiddleware:
    """Adds baseline security headers to every HTTP response."""

    def __init__(self, app: ASGIApp, settings: Settings) -> None:
        self.app = app
        self.settings = settings
        self.base_headers: list[tuple[bytes, bytes]] = [
            (b"x-content-type-options", b"nosniff"),
            (b"x-frame-options", b"DENY"),
            (b"referrer-policy", b"no-referrer"),
            (b"permissions-policy", b"camera=(), microphone=(), geolocation=()"),
            (
                b"content-security-policy",
                b"default-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'",
            ),
        ]
        if settings.is_production:
            self.base_headers.append(
                (b"strict-transport-security", b"max-age=63072000; includeSubDomains")
            )

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        async def send_wrapper(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = list(message.get("headers", []))
                existing = {key.lower() for key, _ in headers}
                for key, value in self.base_headers:
                    if key not in existing:
                        headers.append((key, value))
                message["headers"] = headers
            await send(message)

        await self.app(scope, receive, send_wrapper)
