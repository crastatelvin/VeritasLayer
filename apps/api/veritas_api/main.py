"""VeritasLayer v2 API application factory."""

from __future__ import annotations

import asyncio
import contextlib
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from . import __version__
from .approvals.routes import router as approvals_router
from .audit.routes import router as audit_router
from .db import create_pool
from .decisions.routes import router as decisions_router
from .errors import register_error_handlers
from .explain.routes import router as explain_router
from .export.routes import router as exports_router
from .identity.routes import router as identity_router
from .incidents.routes import router as incidents_router
from .ingest.routes import router as ingest_router
from .ledger.routes import router as ledger_router
from .log import configure_logging
from .metrics import BUILD_INFO
from .middleware import (
    BodySizeLimitMiddleware,
    RequestContextMiddleware,
    SecurityHeadersMiddleware,
)
from .policy.cache import PolicyCache, run_policy_listener
from .policy.routes import router as policies_router
from .routes.health import ReadinessCheck, default_readiness_check
from .routes.health import router as health_router
from .settings import Settings, get_settings


@asynccontextmanager
async def _lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Start the cache-invalidation LISTEN task and stop it cleanly on shutdown."""
    settings: Settings = app.state.settings
    cache: PolicyCache = app.state.policy_cache
    pool = app.state.db_pool
    await pool.open(wait=False)
    task = asyncio.create_task(run_policy_listener(settings, cache))
    app.state.policy_listener_task = task
    try:
        yield
    finally:
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await task
        with contextlib.suppress(Exception):
            await pool.close()


def create_app(
    settings: Settings | None = None,
    *,
    readiness_check: ReadinessCheck | None = None,
) -> FastAPI:
    """Build the API application. Settings can be injected for tests."""
    resolved = settings or get_settings()
    configure_logging(resolved.log_level)
    BUILD_INFO.labels(service=resolved.service_name, version=__version__).set(1)

    app = FastAPI(
        title="VeritasLayer API",
        version=__version__,
        description="Verifiable evidence layer for AI decisions.",
        openapi_url="/openapi.json",
        docs_url="/docs",
        redoc_url=None,
        lifespan=_lifespan,
    )
    app.state.settings = resolved
    app.state.readiness_check = readiness_check or default_readiness_check
    app.state.policy_cache = PolicyCache()
    app.state.db_pool = create_pool(resolved)

    register_error_handlers(app)
    app.include_router(health_router)
    app.include_router(identity_router)
    app.include_router(ingest_router)
    app.include_router(ledger_router)
    app.include_router(decisions_router)
    app.include_router(exports_router)
    app.include_router(explain_router)
    app.include_router(audit_router)
    app.include_router(policies_router)
    app.include_router(approvals_router)
    app.include_router(incidents_router)

    if resolved.cors_origin_list:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=resolved.cors_origin_list,
            allow_credentials=True,
            allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
            allow_headers=[
                "Authorization",
                "Content-Type",
                "Idempotency-Key",
                "X-VL-CSRF",
                resolved.request_id_header,
            ],
            expose_headers=[resolved.request_id_header],
        )

    # add_middleware inserts at the front of the stack, so the last one added is
    # outermost: SecurityHeaders -> RequestContext -> BodySizeLimit -> CORS ->
    # ExceptionMiddleware -> router.
    app.add_middleware(BodySizeLimitMiddleware, settings=resolved)
    app.add_middleware(RequestContextMiddleware, settings=resolved)
    app.add_middleware(SecurityHeadersMiddleware, settings=resolved)
    return app


app = create_app()
