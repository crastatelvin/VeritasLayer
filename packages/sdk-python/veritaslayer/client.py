"""VeritasClient: trace/span/decision capture with a durable spooled sender.

Events are captured in contextvars, redacted locally, and written to the durable
spool at trace end. A background thread (optional) delivers them with retries;
``flush()`` delivers synchronously. SDK failures follow ``fail_mode`` and never
change a decorated function's return value or exception.
"""

from __future__ import annotations

import asyncio
import json
import logging
import threading
import time
import uuid
import warnings
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any

from .config import Config
from .context import (
    TraceContext,
    get_current_span_id,
    get_current_trace,
    reset_span,
    reset_trace,
    set_span,
    set_trace,
    utc_iso,
    utcnow,
)
from .errors import VeritasNotConfigured
from .redaction import RedactionConfig, RedactionError, redact_json
from .spool import Spool
from .transport import send_ingest

log = logging.getLogger("veritaslayer")

_UNSET = object()
_ITEM_LIMIT = 1000


@dataclass
class SpanHandle:
    """Mutable handle for a captured span; content is redacted on record."""

    _record: dict[str, Any]
    _redact: Any = field(repr=False)

    def record(
        self,
        *,
        input: Any = _UNSET,
        output: Any = _UNSET,
        attributes: dict[str, Any] | None = None,
    ) -> None:
        if input is not _UNSET:
            self._record["attributes"]["input"] = self._redact(input)
        if output is not _UNSET:
            self._record["attributes"]["output"] = self._redact(output)
        if attributes:
            self._record["attributes"].update(self._redact(attributes))


class VeritasClient:
    def __init__(self, config: Config) -> None:
        if not config.api_key:
            raise VeritasNotConfigured("api_key is required to send events")
        self.config = config
        self._redaction = RedactionConfig(preset=config.redaction_preset)
        self._spool = Spool(
            config.spool_path,
            max_bytes=config.spool_max_mb * 1024 * 1024,
            fail_mode=config.fail_mode,
            block_timeout_s=config.spool_block_timeout_s,
        )
        self._stop = threading.Event()
        self._wake = threading.Event()
        self._thread: threading.Thread | None = None
        if config.enable_background_flush:
            self._thread = threading.Thread(
                target=self._run, name="veritaslayer-flush", daemon=True
            )
            self._thread.start()

    # --- capture -----------------------------------------------------------

    def _redact(self, value: Any) -> Any:
        try:
            return redact_json(value, self._redaction).value
        except RedactionError:
            return "[REDACTED:unredactable]"

    @contextmanager
    def trace(
        self,
        *,
        name: str | None = None,
        trace_id: str | None = None,
        attributes: dict[str, Any] | None = None,
    ) -> Iterator[TraceContext]:
        """Start a trace; the buffered events are spooled when the block exits."""
        trace = TraceContext.start(
            name=name, trace_id=trace_id, attributes=self._redact(attributes or {})
        )
        trace_token = set_trace(trace)
        span_token = set_span(None)
        try:
            yield trace
        except BaseException:
            trace.status = "error"
            raise
        finally:
            trace.ended_at = utcnow()
            if trace.status == "running":
                trace.status = "ok"
            reset_span(span_token)
            reset_trace(trace_token)
            self._finalize_trace(trace)

    @contextmanager
    def span(
        self,
        kind: str = "internal",
        name: str | None = None,
        attributes: dict[str, Any] | None = None,
    ) -> Iterator[SpanHandle]:
        """Record a span nested under the current one; requires an active trace."""
        trace = get_current_trace()
        if trace is None:
            raise VeritasNotConfigured("span() requires an active trace")
        record: dict[str, Any] = {
            "span_id": uuid.uuid4().hex[:16],
            "parent_span_id": get_current_span_id(),
            "kind": kind,
            "name": name,
            "status": "running",
            "started_at": utc_iso(),
            "ended_at": None,
            "attributes": self._redact(attributes or {}),
        }
        handle = SpanHandle(_record=record, _redact=self._redact)
        span_token = set_span(record["span_id"])
        try:
            yield handle
        except BaseException:
            record["status"] = "error"
            trace.status = "error"
            raise
        else:
            record["status"] = "ok"
        finally:
            record["ended_at"] = utc_iso()
            reset_span(span_token)
            with trace.lock:
                trace.spans.append(record)

    def record_decision(
        self,
        decision_type: str,
        outcome: str | None = None,
        *,
        rationale: str | None = None,
        evidence: list[dict[str, Any]] | None = None,
        subject_ref: str | None = None,
        risk: str = "medium",
        attributes: dict[str, Any] | None = None,
        decision_id: str | None = None,
    ) -> dict[str, Any]:
        """Attach a decision to the active trace (redacted before buffering)."""
        trace = get_current_trace()
        if trace is None:
            raise VeritasNotConfigured("record_decision() requires an active trace")
        decision: dict[str, Any] = {
            "decision_type": decision_type,
            "outcome": outcome,
            "risk": risk,
            "attributes": self._redact(attributes or {}),
        }
        if decision_id is not None:
            decision["decision_id"] = decision_id
        if rationale is not None:
            decision["rationale"] = self._redact(rationale)
        if subject_ref is not None:
            decision["subject_ref"] = subject_ref
        if evidence:
            decision["evidence"] = [
                {
                    "kind": str(item.get("kind", "document")),
                    "label": self._redact(str(item.get("label", ""))),
                    "content": self._redact(item.get("content")),
                    **(
                        {"source_uri": item["source_uri"]}
                        if item.get("source_uri") is not None
                        else {}
                    ),
                }
                for item in evidence
            ]
        with trace.lock:
            trace.decisions.append(decision)
        return decision

    # --- delivery ----------------------------------------------------------

    def _finalize_trace(self, trace: TraceContext) -> None:
        with trace.lock:
            spans = list(trace.spans)
            decisions = list(trace.decisions)
            trace_doc = {
                "trace_id": trace.trace_id,
                "name": trace.name,
                "status": trace.status,
                "started_at": utc_iso(trace.started_at),
                "ended_at": utc_iso(trace.ended_at) if trace.ended_at else None,
                "attributes": trace.attributes,
            }
        if not spans and not decisions:
            return
        limit = min(self.config.batch_size, _ITEM_LIMIT)
        items: list[tuple[str, dict[str, Any]]] = [("span", span) for span in spans] + [
            ("decision", decision) for decision in decisions
        ]
        for start in range(0, len(items), limit):
            chunk = items[start : start + limit]
            payload: dict[str, Any] = {
                "agent": {"name": self.config.agent, "version": self.config.agent_version},
                "environment": self.config.environment,
                "trace": trace_doc,
                "spans": [item for kind, item in chunk if kind == "span"],
                "decisions": [item for kind, item in chunk if kind == "decision"],
            }
            self._enqueue(payload)

    def _enqueue(self, payload: dict[str, Any]) -> None:
        data = json.dumps(payload, separators=(",", ":"), default=str).encode()
        try:
            batch_id = self._spool.add(data)
        except Exception as exc:
            # Fail modes decide: spool raises after blocking, closed raises, open drops.
            warnings.warn(
                f"VeritasLayer could not spool the batch: {exc}", RuntimeWarning, stacklevel=3
            )
            raise
        if batch_id is not None:
            self._wake.set()

    def flush(self, timeout_s: float | None = None) -> int:
        """Deliver pending batches. Returns how many were acknowledged."""
        deadline = None if timeout_s is None else time.monotonic() + timeout_s
        delivered = 0
        while True:
            pending = self._spool.next_pending()
            if pending is None:
                return delivered
            batch_id, payload, attempts = pending
            result = send_ingest(self.config, payload, batch_id)
            if result.status == "delivered":
                self._spool.remove(batch_id)
                delivered += 1
                continue
            if result.status == "dropped":
                warnings.warn(
                    f"VeritasLayer dropped a batch rejected by the API (HTTP {result.http_status})",
                    RuntimeWarning,
                    stacklevel=2,
                )
                self._spool.remove(batch_id)
                continue
            self._spool.reschedule(batch_id, attempts=attempts + 1, delay_s=result.retry_after_s)
            if deadline is not None and time.monotonic() >= deadline:
                return delivered
            # Retry the next batch on the next flush/tick rather than spinning here.
            return delivered

    async def async_flush(self, timeout_s: float | None = None) -> int:
        return await asyncio.to_thread(self.flush, timeout_s)

    def pending_count(self) -> int:
        return self._spool.count()

    def instrument(self, frameworks: tuple[str, ...] | None = None) -> dict[str, Any]:
        """Opt-in auto-instrumentation for OpenAI and LangChain/LangGraph."""
        from .instrumentation import instrument

        return instrument(self, frameworks)

    def _run(self) -> None:
        while not self._stop.is_set():
            self._wake.wait(self.config.flush_interval_s)
            self._wake.clear()
            if self._stop.is_set():
                break
            try:
                self.flush(timeout_s=self.config.timeout_s)
            except Exception:  # pragma: no cover - background safety net
                log.exception("background flush failed")

    def shutdown(self, timeout_s: float | None = None) -> None:
        """Stop the background thread, attempt a final flush and close the spool."""
        self._stop.set()
        self._wake.set()
        if self._thread is not None:
            self._thread.join(timeout=timeout_s or self.config.timeout_s)
        try:
            self.flush(timeout_s=timeout_s)
        except Exception:  # pragma: no cover - shutdown is best effort
            log.exception("final flush failed")
        self._spool.close()

    def __enter__(self) -> VeritasClient:
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.shutdown()
