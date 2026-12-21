"""Structured logging tests."""

from __future__ import annotations

import json
import logging

from veritas_api.log import JsonFormatter, request_id_var, scrub


def test_json_formatter_includes_request_id_and_extras() -> None:
    token = request_id_var.set("req_abc123")
    try:
        record = logging.LogRecord(
            name="veritas.access",
            level=logging.INFO,
            pathname=__file__,
            lineno=1,
            msg="request",
            args=(),
            exc_info=None,
        )
        record.method = "GET"
        record.path = "/healthz"
        record.status = 200
        record.latency_ms = 1.5
        line = JsonFormatter().format(record)
    finally:
        request_id_var.reset(token)
    payload = json.loads(line)
    assert payload["msg"] == "request"
    assert payload["request_id"] == "req_abc123"
    assert payload["method"] == "GET"
    assert payload["status"] == 200
    assert payload["latency_ms"] == 1.5
    assert payload["ts"].endswith("Z")


def test_scrub_flattens_and_truncates() -> None:
    assert "\n" not in scrub("line1\nline2")
    assert len(scrub("x" * 1000)) == 500
