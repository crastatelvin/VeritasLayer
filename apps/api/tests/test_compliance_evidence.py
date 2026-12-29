"""Compliance evidence collection script: canonical hash check and packet shape."""

from __future__ import annotations

import importlib.util
import json
from datetime import UTC, datetime
from pathlib import Path
from types import ModuleType
from typing import Any

import httpx
import pytest

from .helpers import csrf_headers, register_user

ROOT = Path(__file__).resolve().parents[3]


def _load_script() -> ModuleType:
    spec = importlib.util.spec_from_file_location(
        "vl_collect_compliance_evidence", ROOT / "scripts" / "collect_compliance_evidence.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def evidence_script() -> ModuleType:
    return _load_script()


def _sample_report(module: ModuleType) -> dict[str, Any]:
    report: dict[str, Any] = {
        "id": "rpt_test",
        "framework": {"key": "soc2_subset", "name": "SOC 2 (selected criteria)"},
        "period_start": "2026-12-01T00:00:00Z",
        "period_end": "2026-12-31T00:00:00Z",
        "generated_at": "2026-12-29T12:00:00Z",
        "generated_by": {"type": "user", "id": "usr_1"},
        "summary": {"met": 0, "partial": 0, "gap": 1, "total": 1, "attested": 0},
        "controls": [{"ref": "CC6.1", "note": "caf\u00e9 \u2713"}],
        "gaps": [],
        "attestations": [],
        "report_hash": "",
        "ledger_event_id": "evt_1",
        "disclaimer": "not a legal compliance determination",
    }
    report["report_hash"] = module.compute_report_hash(report)
    return report


def test_default_period_ends_next_midnight(evidence_script: ModuleType) -> None:
    now = datetime(2026, 12, 29, 15, 30, tzinfo=UTC)
    assert evidence_script.default_period(now, days=30) == (
        "2026-11-30T00:00:00Z",
        "2026-12-30T00:00:00Z",
    )


def test_report_hash_round_trip_and_tamper_detection(evidence_script: ModuleType) -> None:
    report = _sample_report(evidence_script)
    assert evidence_script.verify_report_hash(report) is True
    report["summary"]["gap"] = 0
    assert evidence_script.verify_report_hash(report) is False
    report["report_hash"] = "not-a-hash"
    assert evidence_script.verify_report_hash(report) is False


def test_build_evidence_posts_report_and_verifies_hash(evidence_script: ModuleType) -> None:
    report = _sample_report(evidence_script)
    seen: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "POST"
        assert request.url.path == "/v1/compliance/reports"
        seen.append(json.loads(request.content))
        return httpx.Response(200, json=report)

    now = datetime(2026, 12, 29, 13, 0, tzinfo=UTC)
    with httpx.Client(base_url="http://api.test", transport=httpx.MockTransport(handler)) as client:
        evidence = evidence_script.build_evidence(
            client,
            framework="soc2_subset",
            period_start="2026-12-01T00:00:00Z",
            period_end="2026-12-31T00:00:00Z",
            base_url="http://api.test",
            now=now,
        )
    assert seen == [
        {
            "framework": "soc2_subset",
            "period_start": "2026-12-01T00:00:00Z",
            "period_end": "2026-12-31T00:00:00Z",
        }
    ]
    assert evidence["kind"] == "veritaslayer.compliance_evidence.v1"
    assert evidence["collected_at"] == "2026-12-29T13:00:00Z"
    assert evidence["report_hash_verified"] is True
    assert evidence["report"]["report_hash"] == report["report_hash"]
    assert evidence["export_sha256"].startswith("sha256:")


def test_tampered_api_report_is_rejected(evidence_script: ModuleType) -> None:
    report = _sample_report(evidence_script)
    report["summary"]["met"] = 99

    def handler(request: httpx.Request) -> httpx.Response:
        del request
        return httpx.Response(200, json=report)

    with (
        httpx.Client(base_url="http://api.test", transport=httpx.MockTransport(handler)) as client,
        pytest.raises(ValueError, match="hash verification failed"),
    ):
        evidence_script.collect_report(
            client,
            framework="soc2_subset",
            period_start="2026-12-01T00:00:00Z",
            period_end="2026-12-31T00:00:00Z",
        )


async def test_script_hash_matches_real_api_report(
    api_client: httpx.AsyncClient, evidence_script: ModuleType
) -> None:
    await register_user(api_client)
    response = await api_client.post(
        "/v1/compliance/reports",
        json={
            "framework": "soc2_subset",
            "period_start": "2026-01-01T00:00:00Z",
            "period_end": "2026-02-01T00:00:00Z",
        },
        headers=csrf_headers(api_client),
    )
    assert response.status_code == 200, response.text
    report = response.json()
    assert evidence_script.verify_report_hash(report) is True
    assert report["framework"]["key"] == "soc2_subset"
