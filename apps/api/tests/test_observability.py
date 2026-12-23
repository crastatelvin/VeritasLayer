"""Observability: metric coverage in dashboards/alerts, /metrics protection, instrumentation."""

from __future__ import annotations

import importlib.util
import json
import re
from pathlib import Path
from typing import Any

import httpx
import pytest
import yaml

from veritas_api.main import create_app
from veritas_api.metrics import REGISTRY
from veritas_api.observability import configure_observability

from .helpers import create_api_key, ingest_body, make_client, make_settings, register_user
from .helpers import ingest as _ingest

ROOT = Path(__file__).resolve().parents[3]
DASHBOARD = ROOT / "ops" / "grafana" / "veritaslayer.json"
ALERTS = ROOT / "ops" / "prometheus" / "veritaslayer-alerts.yml"
_METRIC = re.compile(r"\bvl_[a-zA-Z0-9_]+")


def _known_metrics() -> set[str]:
    names: set[str] = set()
    for family in REGISTRY.collect():
        names.add(family.name)
        for sample in family.samples:
            names.add(sample.name)
    return names


def _referenced(text: str) -> set[str]:
    return set(_METRIC.findall(text))


def _is_known(reference: str, known: set[str]) -> bool:
    if reference in known:
        return True
    base = reference
    for suffix in ("_total", "_bucket", "_sum", "_count"):
        if base.endswith(suffix):
            base = base[: -len(suffix)]
            break
    return base in known or any(name.startswith(f"{base}_") for name in known)


def _walk_exprs(value: Any) -> list[str]:
    found: list[str] = []
    if isinstance(value, dict):
        for key, item in value.items():
            if key == "expr" and isinstance(item, str):
                found.append(item)
            else:
                found.extend(_walk_exprs(item))
    elif isinstance(value, list):
        for item in value:
            found.extend(_walk_exprs(item))
    return found


def test_grafana_dashboard_imports_and_uses_exported_metrics() -> None:
    dashboard = json.loads(DASHBOARD.read_text())
    assert dashboard["uid"] == "veritaslayer-api"
    assert dashboard["title"] == "VeritasLayer API"
    panels = dashboard["panels"]
    assert len(panels) >= 10
    assert len({panel["id"] for panel in panels}) == len(panels)
    assert all(panel["targets"] for panel in panels)

    known = _known_metrics()
    referenced = _referenced(" ".join(_walk_exprs(dashboard)))
    assert referenced, "dashboard has no PromQL expressions"
    unknown = {name for name in referenced if not _is_known(name, known)}
    assert unknown == set(), f"dashboard references unexported metrics: {sorted(unknown)}"


def test_prometheus_alert_rules_are_valid_and_cover_the_slos() -> None:
    config = yaml.safe_load(ALERTS.read_text())
    groups = config["groups"]
    assert groups
    known = _known_metrics()
    alerts: list[str] = []
    for group in groups:
        assert group["name"]
        for rule in group["rules"]:
            assert rule["alert"]
            assert rule["expr"]
            assert rule["labels"]["severity"] in {"critical", "warning", "info"}
            assert rule["annotations"]["summary"]
            alerts.append(rule["alert"])
            unknown = {name for name in _referenced(rule["expr"]) if not _is_known(name, known)}
            assert unknown == set(), f"{rule['alert']} references unknown metrics: {unknown}"
    for required in (
        "VeritasApiHighErrorRate",
        "VeritasCheckpointLag",
        "VeritasVerificationFailure",
        "VeritasJobQueueDepth",
        "VeritasLlmFallbackSpike",
    ):
        assert required in alerts


async def test_metrics_require_a_bearer_token_when_configured() -> None:
    app = create_app(make_settings(metrics_token="s3cret-metrics"))
    async with make_client(app) as client:
        denied = await client.get("/metrics")
        assert denied.status_code == 401
        wrong = await client.get("/metrics", headers={"Authorization": "Bearer nope"})
        assert wrong.status_code == 401
        allowed = await client.get("/metrics", headers={"Authorization": "Bearer s3cret-metrics"})
        assert allowed.status_code == 200
        assert "vl_build_info" in allowed.text


async def test_metrics_are_disabled_in_production_without_a_token(
    api_client: httpx.AsyncClient, api_settings
) -> None:
    api_settings.env = "production"
    try:
        response = await api_client.get("/metrics")
    finally:
        api_settings.env = "test"
    assert response.status_code == 403


async def test_ingest_metrics_are_exported(api_client: httpx.AsyncClient, api_settings) -> None:
    await register_user(api_client)
    key = await create_api_key(api_client, ["ingest"], name="metrics ingest")
    assert (await _ingest(api_client, key["key"], ingest_body("metrics-agent"))).status_code == 201
    response = await api_client.get("/metrics")
    assert response.status_code == 200
    text = response.text
    for metric in (
        "vl_ingest_events_total",
        "vl_ingest_batches_total",
        "vl_jobs_queue_depth",
        "vl_policy_evaluations_total",
    ):
        assert metric in text, metric
    assert 'vl_ingest_batches_total{result="committed"}' in text
    assert 'vl_ingest_events_total{event_type="decision.recorded"}' in text


def test_observability_integrations_are_optional(api_settings) -> None:
    assert configure_observability(api_settings) == {}
    api_settings.otel_exporter_otlp_endpoint = "http://127.0.0.1:4318/v1/traces"
    api_settings.sentry_dsn = "https://example.invalid/1"
    try:
        status = configure_observability(api_settings)
    finally:
        api_settings.otel_exporter_otlp_endpoint = ""
        api_settings.sentry_dsn = ""
    if importlib.util.find_spec("opentelemetry.sdk") is None:
        assert status["otel"] == "unavailable"
    if importlib.util.find_spec("sentry_sdk") is None:
        assert status["sentry"] == "unavailable"


@pytest.mark.parametrize("name", ["vl_http_requests_total", "vl_checkpoint_lag_events"])
def test_core_slo_metrics_exist(name: str) -> None:
    assert _is_known(name, _known_metrics())
