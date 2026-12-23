"""RFC 9457 error handling tests."""

from __future__ import annotations

from fastapi import FastAPI
from pydantic import BaseModel, ConfigDict

from veritas_api.errors import Conflict, RateLimited, VeritasError
from veritas_api.identity import permissions
from veritas_api.main import create_app

from .helpers import make_client, make_settings


class _Payload(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str


_TEST_ROUTES = frozenset(
    {
        ("GET", "/_test/conflict"),
        ("GET", "/_test/rate-limited"),
        ("GET", "/_test/custom"),
        ("POST", "/_test/echo"),
        ("GET", "/_test/boom"),
    }
)
# Test-only routes bypass the production RBAC registry; they exist to exercise errors.
permissions.PUBLIC_ROUTES = permissions.PUBLIC_ROUTES | _TEST_ROUTES


def _app_with_test_routes() -> FastAPI:
    app = create_app(make_settings())

    @app.get("/_test/conflict")
    async def conflict() -> None:
        raise Conflict("stream already exists")

    @app.get("/_test/rate-limited")
    async def rate_limited() -> None:
        raise RateLimited(retry_after=30)

    @app.get("/_test/custom")
    async def custom() -> None:
        raise VeritasError("custom failure")

    @app.post("/_test/echo")
    async def echo(payload: _Payload) -> dict[str, str]:
        return {"name": payload.name}

    @app.get("/_test/boom")
    async def boom() -> None:
        raise RuntimeError("secret internal detail")

    return app


async def test_unknown_route_returns_problem_json() -> None:
    app = create_app(make_settings())
    async with make_client(app) as client:
        response = await client.get("/v1/does-not-exist")
    assert response.status_code == 404
    assert response.headers["content-type"].startswith("application/problem+json")
    body = response.json()
    assert body["status"] == 404
    assert body["code"] == "not_found"
    assert body["title"] == "Not Found"
    assert body["type"] == "https://veritaslayer.dev/errors/not_found"
    assert body["request_id"] == response.headers["x-request-id"]
    assert "detail" in body


async def test_method_not_allowed_returns_problem_json() -> None:
    app = create_app(make_settings())
    async with make_client(app) as client:
        response = await client.post("/healthz")
    assert response.status_code == 405
    assert response.headers["content-type"].startswith("application/problem+json")
    assert response.json()["code"] == "method_not_allowed"


async def test_domain_errors_map_to_status_and_headers() -> None:
    app = _app_with_test_routes()
    async with make_client(app) as client:
        conflict = await client.get("/_test/conflict")
        limited = await client.get("/_test/rate-limited")
    assert conflict.status_code == 409
    assert conflict.json()["code"] == "conflict"
    assert conflict.json()["detail"] == "stream already exists"
    assert limited.status_code == 429
    assert limited.json()["code"] == "rate_limited"
    assert limited.headers["retry-after"] == "30"


async def test_validation_error_returns_errors_list() -> None:
    app = _app_with_test_routes()
    async with make_client(app) as client:
        response = await client.post("/_test/echo", json={"name": "ok", "extra": 1})
    assert response.status_code == 422
    body = response.json()
    assert body["code"] == "validation_failed"
    assert body["errors"]
    assert body["errors"][0]["location"].startswith("body")


async def test_unexpected_error_hides_internals_and_returns_request_id() -> None:
    app = _app_with_test_routes()
    async with make_client(app, raise_app_exceptions=False) as client:
        response = await client.get("/_test/boom")
    assert response.status_code == 500
    body = response.json()
    assert body["code"] == "internal_error"
    assert "secret internal detail" not in body["detail"]
    assert body["request_id"] == response.headers["x-request-id"]
