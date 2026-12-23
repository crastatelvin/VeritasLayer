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

INGEST_EVENTS_TOTAL = Counter(
    "vl_ingest_events_total",
    "Ledger events ingested, by event type.",
    ["event_type"],
    registry=REGISTRY,
)

INGEST_BATCHES_TOTAL = Counter(
    "vl_ingest_batches_total",
    "Ingest batches by result (committed or replayed).",
    ["result"],
    registry=REGISTRY,
)

QUEUE_DEPTH = Gauge(
    "vl_jobs_queue_depth",
    "Background jobs by status.",
    ["status"],
    registry=REGISTRY,
)

WEBHOOK_DELIVERIES_TOTAL = Counter(
    "vl_webhook_deliveries_total",
    "Webhook delivery attempts by result.",
    ["result"],
    registry=REGISTRY,
)

VERIFICATION_FAILURES_TOTAL = Counter(
    "vl_verification_failures_total",
    "Self-verification failures by scope.",
    ["scope"],
    registry=REGISTRY,
)

LLM_FALLBACK_TOTAL = Counter(
    "vl_llm_fallback_total",
    "LLM provider attempts that fell back to another provider.",
    ["provider"],
    registry=REGISTRY,
)

SSE_CONNECTIONS = Gauge(
    "vl_sse_connections",
    "Open SSE live-tail connections.",
    registry=REGISTRY,
)

POLICY_EVALUATIONS_TOTAL = Counter(
    "vl_policy_evaluations_total",
    "Policy evaluations by aggregated action.",
    ["action"],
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
