"""Health, readiness, metrics and version endpoints."""

from __future__ import annotations

import hmac
from collections.abc import Awaitable, Callable

import psycopg
from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, Response

from .. import __version__
from ..api_versioning import API_MAJOR, API_SPEC_VERSION, EVENT_SPEC_VERSION
from ..errors import Forbidden, Unauthenticated
from ..metrics import render_metrics
from ..settings import Settings

ReadinessCheck = Callable[[Settings], Awaitable[dict[str, str]]]

router = APIRouter()


async def default_readiness_check(settings: Settings) -> dict[str, str]:
    """Check database reachability and that migrations have been applied."""
    checks: dict[str, str] = {}
    try:
        conn = await psycopg.AsyncConnection.connect(settings.database_url, connect_timeout=2)
    except Exception:
        return {"database": "unavailable"}
    try:
        async with conn.cursor() as cur:
            await cur.execute("SELECT to_regclass('public.schema_migrations') IS NOT NULL")
            row = await cur.fetchone()
            migrated = bool(row and row[0])
        checks["database"] = "ok"
        checks["migrations"] = "ok" if migrated else "pending"
    except Exception:
        checks["database"] = "unavailable"
    finally:
        await conn.close()
    return checks


@router.get("/healthz", tags=["system"])
async def healthz() -> dict[str, str]:
    return {"status": "ok", "service": "veritas-api", "version": __version__}


@router.get("/readyz", tags=["system"])
async def readyz(request: Request) -> JSONResponse:
    settings: Settings = request.app.state.settings
    check: ReadinessCheck = request.app.state.readiness_check
    checks = await check(settings)
    ready = bool(checks) and all(value == "ok" for value in checks.values())
    return JSONResponse(
        content={"status": "ready" if ready else "not_ready", "checks": checks},
        status_code=200 if ready else 503,
    )


@router.get("/metrics", tags=["system"])
async def metrics(request: Request) -> Response:
    """Prometheus exposition; bearer-token protected when configured."""
    settings: Settings = request.app.state.settings
    if settings.metrics_token:
        scheme, _, provided = request.headers.get("authorization", "").partition(" ")
        if scheme.lower() != "bearer" or not hmac.compare_digest(provided, settings.metrics_token):
            raise Unauthenticated("metrics require a bearer token")
    elif settings.is_production:
        raise Forbidden("metrics are disabled without a metrics token in production")
    payload, content_type = render_metrics()
    return Response(content=payload, media_type=content_type)


@router.get("/v1/version", tags=["system"])
async def version(request: Request) -> dict[str, str]:
    settings: Settings = request.app.state.settings
    return {
        "name": "veritaslayer",
        "service": settings.service_name,
        "version": __version__,
        "api_version": API_MAJOR,
        "api_spec_version": API_SPEC_VERSION,
        "environment": settings.env,
        "event_spec_version": EVENT_SPEC_VERSION,
    }
