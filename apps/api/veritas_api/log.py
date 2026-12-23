"""Structured JSON logging with request-scoped context."""

from __future__ import annotations

import json
import logging
import re
from contextvars import ContextVar
from datetime import UTC, datetime
from typing import Any

request_id_var: ContextVar[str | None] = ContextVar("vl_request_id", default=None)

_EXTRA_FIELDS = (
    "method",
    "path",
    "route",
    "status",
    "latency_ms",
    "org_id",
    "user_id",
    "key_id",
    "event",
)


def current_request_id() -> str | None:
    return request_id_var.get()


_SECRET_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"(?i)(bearer\s+)[A-Za-z0-9._~+/-]+=*"), r"\1[REDACTED]"),
    (
        re.compile(r"(?i)((?:password|passwd|secret|token|api[_-]?key)\s*[=:]\s*)[^\s,;&]+"),
        r"\1[REDACTED]",
    ),
    (re.compile(r"\bvl_live_[A-Za-z0-9_]+"), "[REDACTED:api_key]"),
    (re.compile(r"\bsk-[A-Za-z0-9_-]{8,}"), "[REDACTED:api_key]"),
    (
        re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}"),
        "[REDACTED:jwt]",
    ),
)


def scrub(value: Any) -> str:
    """Render a value for logs: no newlines, no obvious secrets, bounded size."""
    text = str(value).replace("\n", " ").replace("\r", " ")
    for pattern, replacement in _SECRET_PATTERNS:
        text = pattern.sub(replacement, text)
    return text[:500]


class JsonFormatter(logging.Formatter):
    """Emit one JSON object per log line with request_id and known extras."""

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "ts": datetime.now(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z"),
            "level": record.levelname,
            "logger": record.name,
            "msg": scrub(record.getMessage()),
        }
        request_id = getattr(record, "request_id", None) or request_id_var.get()
        if request_id:
            payload["request_id"] = request_id
        for field in _EXTRA_FIELDS:
            value = getattr(record, field, None)
            if value is not None:
                payload[field] = value
        if record.exc_info:
            payload["exc_info"] = scrub(self.formatException(record.exc_info))
        return json.dumps(payload, default=str, separators=(",", ":"))


def configure_logging(level: str = "INFO") -> None:
    """Install the JSON handler on the ``veritas`` logger tree (idempotent)."""
    logger = logging.getLogger("veritas")
    logger.setLevel(level.upper())
    logger.propagate = False
    for handler in list(logger.handlers):
        if getattr(handler, "_veritas_handler", False):
            logger.removeHandler(handler)
    handler = logging.StreamHandler()
    handler.setFormatter(JsonFormatter())
    handler._veritas_handler = True  # type: ignore[attr-defined]
    logger.addHandler(handler)


def get_logger(name: str) -> logging.Logger:
    return logging.getLogger(f"veritas.{name}")
