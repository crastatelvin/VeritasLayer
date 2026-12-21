"""Tests for the request body size limit middleware."""

from __future__ import annotations

import httpx
import pytest

from veritas_api.middleware import BodySizeLimitMiddleware, RequestContextMiddleware
from veritas_api.settings import Settings


async def _echo_app(scope, receive, send) -> None:  # type: ignore[no-untyped-def]
    while True:
        message = await receive()
        if message["type"] == "http.request" and not message.get("more_body"):
            break
    await send(
        {
            "type": "http.response.start",
            "status": 200,
            "headers": [(b"content-type", b"text/plain")],
        }
    )
    await send({"type": "http.response.body", "body": b"ok"})


@pytest.fixture
def limited_client() -> httpx.AsyncClient:
    settings = Settings(_env_file=None, env="test", max_request_bytes=32)
    app = RequestContextMiddleware(BodySizeLimitMiddleware(_echo_app, settings), settings)
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://testserver")


async def test_body_within_limit_passes(limited_client: httpx.AsyncClient) -> None:
    async with limited_client:
        response = await limited_client.post("/", content=b"x" * 32)
    assert response.status_code == 200


async def test_content_length_over_limit_is_rejected(limited_client: httpx.AsyncClient) -> None:
    async with limited_client:
        response = await limited_client.post("/", content=b"x" * 33)
    assert response.status_code == 413
    problem = response.json()
    assert problem["code"] == "payload_too_large"
    assert problem["request_id"]


async def test_chunked_body_over_limit_is_rejected(limited_client: httpx.AsyncClient) -> None:
    async def chunks():  # type: ignore[no-untyped-def]
        for _ in range(4):
            yield b"x" * 10

    async with limited_client:
        response = await limited_client.post("/", content=chunks())
    assert response.status_code == 413
    assert response.json()["code"] == "payload_too_large"
