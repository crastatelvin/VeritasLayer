"""Context-local trace and span propagation (contextvars, thread/task safe)."""

from __future__ import annotations

import threading
import uuid
from contextvars import ContextVar, Token
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any


def utcnow() -> datetime:
    return datetime.now(UTC)


def utc_iso(value: datetime | None = None) -> str:
    moment = value or utcnow()
    return moment.astimezone(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")


@dataclass
class TraceContext:
    """State of one captured trace. Shared by concurrent tasks, guarded by a lock."""

    trace_id: str
    name: str | None
    started_at: datetime
    attributes: dict[str, Any] = field(default_factory=dict)
    ended_at: datetime | None = None
    status: str = "running"
    spans: list[dict[str, Any]] = field(default_factory=list)
    decisions: list[dict[str, Any]] = field(default_factory=list)
    lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    @classmethod
    def start(
        cls, *, name: str | None, trace_id: str | None, attributes: dict[str, Any]
    ) -> TraceContext:
        return cls(
            trace_id=trace_id or uuid.uuid4().hex,
            name=name,
            started_at=utcnow(),
            attributes=dict(attributes),
        )

    def items_count(self) -> int:
        with self.lock:
            return len(self.spans) + len(self.decisions)


_current_trace: ContextVar[TraceContext | None] = ContextVar("vl_current_trace", default=None)
_current_span: ContextVar[str | None] = ContextVar("vl_current_span", default=None)


def get_current_trace() -> TraceContext | None:
    return _current_trace.get()


def get_current_span_id() -> str | None:
    return _current_span.get()


def set_trace(trace: TraceContext | None) -> Token[TraceContext | None]:
    return _current_trace.set(trace)


def reset_trace(token: Token[TraceContext | None]) -> None:
    _current_trace.reset(token)


def set_span(span_id: str | None) -> Token[str | None]:
    return _current_span.set(span_id)


def reset_span(token: Token[str | None]) -> None:
    _current_span.reset(token)
