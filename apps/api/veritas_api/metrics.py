"""Prometheus metrics registry for the API."""

from __future__ import annotations

from prometheus_client import (
    CONTENT_TYPE_LATEST,
    CollectorRegistry,
    Counter,
    Gauge,
    Histogram,
    generate_latest,
)

REGISTRY = CollectorRegistry(auto_describe=True)

HTTP_REQUESTS_TOTAL = Counter(
    "vl_http_requests_total",
    "Total HTTP requests handled by the API.",
    ["method", "route", "status"],
    registry=REGISTRY,
)

HTTP_REQUEST_DURATION_SECONDS = Histogram(
    "vl_http_request_duration_seconds",
    "HTTP request latency in seconds.",
    ["method", "route"],
    registry=REGISTRY,
)

BUILD_INFO = Gauge(
    "vl_build_info",
    "Build information; always 1.",
    ["service", "version"],
    registry=REGISTRY,
)


def render_metrics() -> tuple[bytes, str]:
    return generate_latest(REGISTRY), CONTENT_TYPE_LATEST
