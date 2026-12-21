"""Tests for the Python SDK: capture, redaction, spool, retries and concurrency."""

from __future__ import annotations

import asyncio
import gzip
import json
import threading
from pathlib import Path
from typing import Any

import httpx
import pytest

from veritaslayer import AuditTrace, Config, VeritasClient
from veritaslayer.config import ConfigError
from veritaslayer.errors import VeritasNotConfigured, VeritasSpoolFull, VeritasUnavailable
from veritaslayer.spool import Spool
from veritaslayer.transport import backoff_seconds, send_ingest


class Recorder:
    """MockTransport handler that records decoded ingest requests."""

    def __init__(self, responses: list[int] | None = None) -> None:
        self.responses = responses or []
        self.requests: list[httpx.Request] = []
        self.bodies: list[dict[str, Any]] = []
        self.idempotency_keys: list[str] = []
        self.delivered = threading.Event()

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        self.idempotency_keys.append(request.headers["Idempotency-Key"])
        self.bodies.append(json.loads(gzip.decompress(request.content)))
        status = self.responses.pop(0) if self.responses else 201
        if status == 201:
            self.delivered.set()
        return httpx.Response(status, json={"receipts": []}, headers={"Retry-After": "0"})


def _config(tmp_path: Path, recorder: Recorder, **overrides: object) -> Config:
    values: dict[str, object] = {
        "base_url": "http://testserver",
        "api_key": "vl_live_test_key",
        "agent": "test-agent",
        "spool_path": str(tmp_path / "spool.db"),
        "enable_background_flush": False,
        "max_retries": 0,
        "transport": httpx.MockTransport(recorder),
    }
    values.update(overrides)
    return Config(**values)  # type: ignore[arg-type]


def test_sync_decorator_captures_and_delivers(tmp_path: Path) -> None:
    recorder = Recorder()
    client = VeritasClient(_config(tmp_path, recorder))

    @AuditTrace(client, decision_type="refund")
    def refund(order_id: str) -> dict:
        with client.span("retrieval", "orders") as span:
            span.record(output={"order": order_id})
        client.record_decision("refund", outcome="approved", rationale="within policy")
        return {"order": order_id, "refunded": True}

    assert refund("ord-1") == {"order": "ord-1", "refunded": True}
    assert client.flush() == 1
    client.shutdown()

    assert len(recorder.bodies) == 1
    request = recorder.requests[0]
    assert request.headers["Authorization"] == "Bearer vl_live_test_key"
    assert request.headers["Content-Encoding"] == "gzip"
    body = recorder.bodies[0]
    assert body["agent"] == {"name": "test-agent", "version": "1.0.0"}
    assert body["trace"]["status"] == "ok"
    assert len(body["spans"]) == 2
    assert body["spans"][0]["attributes"]["output"] == {"order": "ord-1"}
    assert body["decisions"][0]["outcome"] == "approved"


async def test_async_decorator(tmp_path: Path) -> None:
    recorder = Recorder()
    client = VeritasClient(_config(tmp_path, recorder))

    @AuditTrace(client)
    async def work(value: int) -> int:
        await asyncio.sleep(0)
        return value * 2

    assert await work(21) == 42
    assert await client.async_flush() == 1
    client.shutdown()
    assert recorder.bodies[0]["trace"]["name"].endswith("work")


async def test_nested_decorated_calls_share_one_trace(tmp_path: Path) -> None:
    recorder = Recorder()
    client = VeritasClient(_config(tmp_path, recorder))

    @AuditTrace(client)
    def inner() -> str:
        return "inner"

    @AuditTrace(client)
    def outer() -> str:
        return inner()

    assert outer() == "inner"
    client.flush()
    client.shutdown()

    assert len(recorder.bodies) == 1
    spans = recorder.bodies[0]["spans"]
    assert len(spans) == 2
    outer_span = next(span for span in spans if span["name"].endswith("outer"))
    inner_span = next(span for span in spans if span["name"].endswith("inner"))
    assert inner_span["parent_span_id"] == outer_span["span_id"]


def test_exception_is_reraised_and_recorded(tmp_path: Path) -> None:
    recorder = Recorder()
    client = VeritasClient(_config(tmp_path, recorder))

    @AuditTrace(client)
    def explode() -> None:
        raise ValueError("app error")

    with pytest.raises(ValueError, match="app error"):
        explode()
    client.flush()
    client.shutdown()
    body = recorder.bodies[0]
    assert body["trace"]["status"] == "error"
    assert body["spans"][0]["status"] == "error"


async def test_concurrent_traces_are_isolated(tmp_path: Path) -> None:
    recorder = Recorder()
    client = VeritasClient(_config(tmp_path, recorder))

    @AuditTrace(client)
    async def task(index: int) -> int:
        await asyncio.sleep(0.01)
        with client.span("tool", f"tool-{index}") as span:
            span.record(output=index)
        return index

    results = await asyncio.gather(*(task(index) for index in range(3)))
    assert results == [0, 1, 2]
    await client.async_flush()
    client.shutdown()

    assert len(recorder.bodies) == 3
    trace_ids = {body["trace"]["trace_id"] for body in recorder.bodies}
    assert len(trace_ids) == 3
    for body in recorder.bodies:
        assert len(body["spans"]) == 2  # root span + tool span


def test_api_down_spools_then_redelivers_without_duplicates(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("veritaslayer.transport.backoff_seconds", lambda attempt, **_: 0.0)
    recorder = Recorder(responses=[503])
    client = VeritasClient(_config(tmp_path, recorder))

    @AuditTrace(client)
    def work() -> None:
        return None

    work()
    assert client.flush() == 0
    assert client.pending_count() == 1
    first_key = recorder.idempotency_keys[0]

    # The outage clears: the same spooled batch (same idempotency key) is delivered.
    pending = client._spool.next_pending()
    assert pending is not None
    client._spool.reschedule(pending[0], attempts=1, delay_s=0)
    assert client.flush() == 1
    assert client.pending_count() == 0
    assert recorder.idempotency_keys[1] == first_key
    client.shutdown()


def test_4xx_batch_is_dropped_with_warning(tmp_path: Path) -> None:
    recorder = Recorder(responses=[422])
    client = VeritasClient(_config(tmp_path, recorder))

    @AuditTrace(client)
    def work() -> None:
        return None

    work()
    with pytest.warns(RuntimeWarning, match="dropped a batch"):
        assert client.flush() == 0
    assert client.pending_count() == 0
    client.shutdown()


def test_429_retry_after_is_honoured(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    slept: list[float] = []
    monkeypatch.setattr("veritaslayer.transport._sleep", slept.append)
    recorder = Recorder(responses=[429, 201])
    client = VeritasClient(_config(tmp_path, recorder, max_retries=1))

    @AuditTrace(client)
    def work() -> None:
        return None

    work()
    assert client.flush() == 1
    assert slept == [0.0]  # Retry-After: 0 from the mock response
    client.shutdown()


@pytest.mark.parametrize(
    ("mode", "expected"), [("closed", VeritasUnavailable), ("spool", VeritasSpoolFull)]
)
def test_spool_full_fail_modes(tmp_path: Path, mode: str, expected: type[Exception]) -> None:
    spool = Spool(
        str(tmp_path / f"spool-{mode}.db"),
        max_bytes=1024,
        fail_mode=mode,
        block_timeout_s=0.01,
    )
    spool.add(b"x" * 900)
    with pytest.raises(expected):
        spool.add(b"y" * 900)
    spool.close()


def test_spool_full_open_mode_drops(tmp_path: Path) -> None:
    spool = Spool(str(tmp_path / "spool-open.db"), max_bytes=1024, fail_mode="open")
    assert spool.add(b"x" * 900) is not None
    with pytest.warns(RuntimeWarning, match="dropping batch"):
        assert spool.add(b"y" * 900) is None
    assert spool.count() == 1
    spool.close()


def test_redaction_applies_to_captured_values(tmp_path: Path) -> None:
    recorder = Recorder()
    client = VeritasClient(_config(tmp_path, recorder))

    @AuditTrace(client)
    def leaky() -> dict:
        return {
            "email": "alice@example.com",
            "api_key": "sk-super-secret-1234567890",
            "nested": [{"card": "4111 1111 1111 1111"}],
        }

    leaky()
    client.flush()
    client.shutdown()
    captured = json.dumps(recorder.bodies[0])
    assert "alice@example.com" not in captured
    assert "sk-super-secret-1234567890" not in captured
    assert "4111 1111 1111 1111" not in captured
    assert "[REDACTED:email]" in captured


def test_metadata_capture_drops_content(tmp_path: Path) -> None:
    recorder = Recorder()
    client = VeritasClient(_config(tmp_path, recorder))

    @AuditTrace(client, capture="metadata")
    def work(secret: str) -> str:
        return secret

    work("alice@example.com")
    client.flush()
    client.shutdown()
    attributes = recorder.bodies[0]["spans"][0]["attributes"]
    assert "input" not in attributes
    assert "output" not in attributes


def test_span_and_decision_require_an_active_trace(tmp_path: Path) -> None:
    client = VeritasClient(_config(tmp_path, Recorder()))
    with pytest.raises(VeritasNotConfigured), client.span("tool", "orphan"):
        pass
    with pytest.raises(VeritasNotConfigured):
        client.record_decision("refund")
    client.shutdown()


def test_config_validation_and_env(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="base_url"):
        Config(base_url="not-a-url")
    with pytest.raises(ConfigError, match="fail_mode"):
        Config(fail_mode="yolo")  # type: ignore[arg-type]
    with pytest.raises(ConfigError, match="batch_size"):
        Config(batch_size=0)
    with pytest.raises(ConfigError, match="capture"):
        Config(capture="everything")  # type: ignore[arg-type]

    config = Config.from_env(
        {
            "VERITAS_SDK_BASE_URL": "https://api.example.test",
            "VERITAS_SDK_API_KEY": "vl_live_env",
            "VERITAS_SDK_BATCH_SIZE": "42",
            "VERITAS_SDK_FAIL_MODE": "closed",
        }
    )
    assert config.base_url == "https://api.example.test"
    assert config.api_key == "vl_live_env"
    assert config.batch_size == 42
    assert config.fail_mode == "closed"


def test_missing_api_key_is_rejected(tmp_path: Path) -> None:
    with pytest.raises(VeritasNotConfigured):
        VeritasClient(_config(tmp_path, Recorder(), api_key=""))


def test_background_flush_delivers(tmp_path: Path) -> None:
    recorder = Recorder()
    client = VeritasClient(
        _config(tmp_path, recorder, enable_background_flush=True, flush_interval_s=0.01)
    )
    try:
        with client.trace(name="background"), client.span("tool", "work"):
            pass
        assert recorder.delivered.wait(5)
    finally:
        client.shutdown()


def test_shutdown_flushes_pending(tmp_path: Path) -> None:
    recorder = Recorder()
    client = VeritasClient(_config(tmp_path, recorder))
    with client.trace(name="shutdown"), client.span("tool", "work"):
        pass
    client.shutdown()
    assert len(recorder.bodies) == 1


def test_backoff_is_bounded_and_jittered() -> None:
    values = [backoff_seconds(attempt) for attempt in range(10) for _ in range(5)]
    assert all(0 <= value <= 30 for value in values)
    assert max(backoff_seconds(0) for _ in range(50)) <= 0.5
    assert max(backoff_seconds(3) for _ in range(50)) <= 4.0


def test_readme_quickstart_example_delivers(tmp_path: Path) -> None:
    """The README quickstart shape runs end to end against a mock transport."""
    recorder = Recorder()
    vl = VeritasClient(_config(tmp_path, recorder))

    @AuditTrace(vl, decision_type="claim_denial")
    def triage_claim(claim_id: str) -> dict:
        with vl.span("retrieval", "policy_docs") as span:
            docs = ["pol-17", "pol-42"]
            span.record(output=docs)
        vl.record_decision(
            "claim_denial",
            outcome="deny",
            rationale="Policy 17 section 4.2 excludes pre-existing conditions.",
            evidence=[{"kind": "document", "label": "Policy 17 §4.2", "content": "..."}],
        )
        return {"claim_id": claim_id, "decision": "deny"}

    assert triage_claim("CLM-8841") == {"claim_id": "CLM-8841", "decision": "deny"}
    assert vl.flush() == 1
    vl.shutdown()
    body = recorder.bodies[0]
    assert body["decisions"][0]["decision_type"] == "claim_denial"
    assert body["spans"][0]["name"] == "policy_docs"


def test_transport_retries_5xx_and_network_errors(monkeypatch: pytest.MonkeyPatch) -> None:
    slept: list[float] = []
    monkeypatch.setattr("veritaslayer.transport._sleep", slept.append)
    statuses = [500, 502, 201]

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(statuses.pop(0))

    config = Config(
        base_url="http://testserver",
        api_key="k",
        max_retries=3,
        transport=httpx.MockTransport(handler),
    )
    result = send_ingest(config, b"{}", "idem-1")
    assert result.status == "delivered"
    assert len(slept) == 2

    def network_error(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("down")

    config = Config(
        base_url="http://testserver",
        api_key="k",
        max_retries=1,
        transport=httpx.MockTransport(network_error),
    )
    assert send_ingest(config, b"{}", "idem-2").status == "retry"


def test_transport_exhausted_retries_report_retry(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("veritaslayer.transport._sleep", lambda _s: None)
    config = Config(
        base_url="http://testserver",
        api_key="k",
        max_retries=1,
        transport=httpx.MockTransport(lambda request: httpx.Response(503)),
    )
    result = send_ingest(config, b"{}", "idem-3")
    assert result.status == "retry"
    assert result.retry_after_s > 0


def test_transport_4xx_is_dropped(tmp_path: Path) -> None:
    config = Config(
        base_url="http://testserver",
        api_key="k",
        transport=httpx.MockTransport(lambda request: httpx.Response(400)),
    )
    assert send_ingest(config, b"{}", "idem-4").status == "dropped"


def test_decorator_rejects_generators_and_bad_capture(tmp_path: Path) -> None:
    client = VeritasClient(_config(tmp_path, Recorder()))

    def generator():
        yield 1

    with pytest.raises(TypeError, match="generator"):
        AuditTrace(client)(generator)
    with pytest.raises(ValueError, match="capture"):
        AuditTrace(client, capture="everything")
    client.shutdown()


async def test_async_nested_decorated_calls(tmp_path: Path) -> None:
    recorder = Recorder()
    client = VeritasClient(_config(tmp_path, recorder))

    @AuditTrace(client)
    async def inner() -> int:
        return 1

    @AuditTrace(client)
    async def outer() -> int:
        return await inner() + 1

    assert await outer() == 2
    await client.async_flush()
    client.shutdown()
    assert len(recorder.bodies) == 1
    assert len(recorder.bodies[0]["spans"]) == 2


def test_from_env_numeric_values() -> None:
    config = Config.from_env(
        {
            "VERITAS_SDK_SPOOL_MAX_MB": "7",
            "VERITAS_SDK_TIMEOUT_S": "1.5",
        }
    )
    assert config.spool_max_mb == 7
    assert config.timeout_s == 1.5
