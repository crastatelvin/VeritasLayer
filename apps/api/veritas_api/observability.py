"""Optional OpenTelemetry tracing and Sentry error reporting (M4.7).

Both integrations are off by default and never required. When configured and the
packages are installed they are initialised; when configured but unavailable a
warning is logged and the API keeps running. Nothing here touches the ledger.
"""

from __future__ import annotations

import importlib.util

from .log import get_logger
from .settings import Settings

_log = get_logger("observability")


def configure_observability(settings: Settings) -> dict[str, str]:
    """Best-effort setup. Returns the status of each configured integration."""
    status: dict[str, str] = {}
    if settings.otel_exporter_otlp_endpoint:
        if importlib.util.find_spec("opentelemetry.sdk") is None:
            status["otel"] = "unavailable"
            _log.warning(
                "OTLP endpoint configured but the OpenTelemetry SDK is not installed",
                extra={"event": "otel_unavailable"},
            )
        else:
            from opentelemetry import trace
            from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter  # type: ignore[import-not-found]
            from opentelemetry.sdk.resources import Resource  # type: ignore[import-not-found]
            from opentelemetry.sdk.trace import TracerProvider  # type: ignore[import-not-found]
            from opentelemetry.sdk.trace.export import BatchSpanProcessor  # type: ignore[import-not-found]

            provider = TracerProvider(
                resource=Resource.create({"service.name": settings.service_name})
            )
            provider.add_span_processor(
                BatchSpanProcessor(OTLPSpanExporter(endpoint=settings.otel_exporter_otlp_endpoint))
            )
            trace.set_tracer_provider(provider)
            status["otel"] = "enabled"
    if settings.sentry_dsn:
        if importlib.util.find_spec("sentry_sdk") is None:
            status["sentry"] = "unavailable"
            _log.warning(
                "Sentry DSN configured but sentry-sdk is not installed",
                extra={"event": "sentry_unavailable"},
            )
        else:
            import sentry_sdk  # type: ignore[import-not-found]

            sentry_sdk.init(
                dsn=settings.sentry_dsn,
                environment=settings.env,
                traces_sample_rate=0.0,
            )
            status["sentry"] = "enabled"
    return status


__all__ = ["configure_observability"]
