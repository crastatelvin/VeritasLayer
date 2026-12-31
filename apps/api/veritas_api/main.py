"""VeritasLayer v2 API application factory."""

from __future__ import annotations

import asyncio
import contextlib
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI
from fastapi.middleware.cors import CORSMiddleware

from . import __version__
from .api_versioning import API_SPEC_VERSION
from .approvals.routes import router as approvals_router
from .audit.routes import router as audit_router
from .billing.routes import router as billing_router
from .compliance.catalog import sync_catalog
from .compliance.routes import router as compliance_router
from .data_lifecycle.routes import router as data_lifecycle_router
from .db import create_pool, tenant_connection
from .decisions.routes import router as decisions_router
from .errors import register_error_handlers
from .explain.routes import router as explain_router
from .export.routes import router as exports_router
from .identity.permissions import enforce_route_permission
from .identity.routes import router as identity_router
from .incidents.routes import router as incidents_router
from .ingest.routes import router as ingest_router
from .ledger.routes import router as ledger_router
from .log import configure_logging, get_logger
from .metrics import BUILD_INFO
from .middleware import (
    BodySizeLimitMiddleware,
    RateLimitMiddleware,
    RequestContextMiddleware,
    SecurityHeadersMiddleware,
)
from .notifications.mailer import build_email_sender
from .observability import configure_observability
from .onboarding.routes import router as onboarding_router
from .policy.cache import PolicyCache, run_policy_listener
from .policy.routes import router as policies_router
from .routes.health import ReadinessCheck, default_readiness_check
from .routes.health import router as health_router
from .search.routes import router as search_router
from .settings import Settings, get_settings
from .stream.routes import router as stream_router
from .webhooks.routes import router as webhooks_router

_log = get_logger("main")


@asynccontextmanager
async def _lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Sync the compliance catalog, start the LISTEN task and stop cleanly."""
    settings: Settings = app.state.settings
    cache: PolicyCache = app.state.policy_cache
    pool = app.state.db_pool
    await pool.open(wait=False)
    try:
        async with tenant_connection(settings) as conn:
            await sync_catalog(conn)
    except Exception:  # pragma: no cover - readiness reports an unmigrated database
        _log.warning("compliance_catalog_sync_failed", exc_info=True)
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
    configure_observability(resolved)

    app = FastAPI(
        title="VeritasLayer API",
        version=API_SPEC_VERSION,
        description="Verifiable evidence layer for AI decisions.",
        openapi_url="/openapi.json",
        docs_url="/docs",
        redoc_url=None,
        lifespan=_lifespan,
        dependencies=[Depends(enforce_route_permission)],
    )
    app.state.settings = resolved
    app.state.readiness_check = readiness_check or default_readiness_check
    app.state.policy_cache = PolicyCache()
    app.state.email_sender = build_email_sender(resolved)
    app.state.db_pool = create_pool(resolved)

    register_error_handlers(app)
    app.include_router(health_router)
    app.include_router(identity_router)
    app.include_router(onboarding_router)
    app.include_router(ingest_router)
    app.include_router(ledger_router)
    app.include_router(decisions_router)
    app.include_router(exports_router)
    app.include_router(explain_router)
    app.include_router(audit_router)
    app.include_router(policies_router)
    app.include_router(approvals_router)
    app.include_router(incidents_router)
    app.include_router(compliance_router)
    app.include_router(billing_router)
    app.include_router(data_lifecycle_router)
    app.include_router(search_router)
    app.include_router(stream_router)
    app.include_router(webhooks_router)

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
    app.add_middleware(RateLimitMiddleware, settings=resolved, pool=app.state.db_pool)
    app.add_middleware(RequestContextMiddleware, settings=resolved)
    app.add_middleware(SecurityHeadersMiddleware, settings=resolved)
    return app


app = create_app()
