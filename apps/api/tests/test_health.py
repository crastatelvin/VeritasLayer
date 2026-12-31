"""Health, readiness, version and metrics endpoint tests."""

from __future__ import annotations

from veritas_api.main import create_app
from veritas_api.settings import Settings

from .helpers import make_client, make_settings


async def test_healthz_returns_ok_and_security_headers() -> None:
    app = create_app(make_settings())
    async with make_client(app) as client:
        response = await client.get("/healthz")

    assert response.status_code == 200
    assert response.json() == {
        "status": "ok",
        "service": "veritas-api",
        "version": "2.0.0",
    }
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["x-frame-options"] == "DENY"
    assert response.headers["referrer-policy"] == "no-referrer"
    assert "default-src 'self'" in response.headers["content-security-policy"]
    assert "frame-ancestors 'none'" in response.headers["content-security-policy"]
    assert response.headers["x-request-id"].startswith("req_")
    assert "strict-transport-security" not in response.headers


async def test_request_id_is_propagated_when_valid() -> None:
    app = create_app(make_settings())
    async with make_client(app) as client:
        response = await client.get("/healthz", headers={"X-Request-ID": "req_client.123"})
    assert response.headers["x-request-id"] == "req_client.123"


async def test_invalid_request_id_is_replaced() -> None:
    app = create_app(make_settings())
    async with make_client(app) as client:
        response = await client.get("/healthz", headers={"X-Request-ID": "bad id!!;drop"})
    assert response.headers["x-request-id"] != "bad id!!;drop"
    assert response.headers["x-request-id"].startswith("req_")


async def test_readyz_ok_with_healthy_checks() -> None:
    async def healthy(settings: Settings) -> dict[str, str]:
        return {"database": "ok", "migrations": "ok"}

    app = create_app(make_settings(), readiness_check=healthy)
    async with make_client(app) as client:
        response = await client.get("/readyz")
    assert response.status_code == 200
    assert response.json() == {
        "status": "ready",
        "checks": {"database": "ok", "migrations": "ok"},
    }


async def test_readyz_not_ready_when_check_fails() -> None:
    async def unhealthy(settings: Settings) -> dict[str, str]:
        return {"database": "unavailable"}

    app = create_app(make_settings(), readiness_check=unhealthy)
    async with make_client(app) as client:
        response = await client.get("/readyz")
    assert response.status_code == 503
    assert response.json() == {
        "status": "not_ready",
        "checks": {"database": "unavailable"},
    }


async def test_readyz_default_check_reports_unreachable_database() -> None:
    settings = make_settings(database_url="postgresql://127.0.0.1:1/veritas_test")
    app = create_app(settings)
    async with make_client(app) as client:
        response = await client.get("/readyz")
    assert response.status_code == 503
    assert response.json()["checks"]["database"] == "unavailable"


async def test_version_endpoint() -> None:
    app = create_app(make_settings())
    async with make_client(app) as client:
        response = await client.get("/v1/version")
    assert response.status_code == 200
    body = response.json()
    assert body["name"] == "veritaslayer"
    assert body["version"] == "2.0.0"
    assert body["api_version"] == "v1"
    assert body["api_spec_version"] == "1.0.0"
    assert body["environment"] == "test"
    assert body["event_spec_version"] == "vl:event:v1"


async def test_metrics_exposes_http_and_build_metrics() -> None:
    app = create_app(make_settings())
    async with make_client(app) as client:
        await client.get("/healthz")
        response = await client.get("/metrics")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/plain")
    text = response.text
    assert "vl_http_requests_total" in text
    assert "vl_build_info" in text
    assert 'route="/healthz"' in text


async def test_cors_allows_configured_origin_only() -> None:
    app = create_app(make_settings(cors_origins="http://127.0.0.1:5173"))
    async with make_client(app) as client:
        allowed = await client.get("/healthz", headers={"Origin": "http://127.0.0.1:5173"})
        denied = await client.get("/healthz", headers={"Origin": "https://evil.example"})
    assert allowed.headers.get("access-control-allow-origin") == "http://127.0.0.1:5173"
    assert "access-control-allow-origin" not in denied.headers


async def test_production_adds_hsts() -> None:
    settings = make_settings(
        env="production",
        session_secret="s" * 40,
        api_key_pepper="p" * 40,
        cookie_secure=True,
        allow_local_keys=True,
        cors_origins="https://app.veritaslayer.dev",
    )
    app = create_app(settings)
    async with make_client(app) as client:
        response = await client.get("/healthz")
    assert "strict-transport-security" in response.headers
