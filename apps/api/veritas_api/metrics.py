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

CHECKPOINT_LAG_EVENTS = Gauge(
    "vl_checkpoint_lag_events",
    "Ledger events not yet covered by a signed checkpoint (all streams).",
    registry=REGISTRY,
)

CHECKPOINT_AGE_SECONDS = Gauge(
    "vl_checkpoint_age_seconds",
    "Age of the oldest active stream's latest checkpoint, in seconds.",
    registry=REGISTRY,
)

JOBS_PROCESSED_TOTAL = Counter(
    "vl_jobs_processed_total",
    "Background jobs processed by the worker.",
    ["kind", "result"],
    registry=REGISTRY,
)

POLICY_EVALUATION_DURATION_SECONDS = Histogram(
    "vl_policy_evaluation_duration_seconds",
    "Latency of POST /v1/policies/evaluate (excluding HTTP overhead).",
    buckets=(
        0.001,
        0.0025,
        0.005,
        0.01,
        0.02,
        0.03,
        0.05,
        0.1,
        0.25,
        0.5,
        1.0,
        2.5,
    ),
    registry=REGISTRY,
)

POLICY_EVALUATION_AUDIT_FAILURES_TOTAL = Counter(
    "vl_policy_evaluation_audit_failures_total",
    "Policy evaluations returned without a ledger record (budget exceeded or DB error).",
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
