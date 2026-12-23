"""OTLP/HTTP trace ingest: decode JSON or protobuf and map to ledger events.

Only the traces signal is accepted (``POST /v1/otlp/v1/traces``). The decoder is
self-contained: OTLP/protobuf messages are parsed from the wire format, so the
API has no dependency on the protobuf runtime.

Mapping rules (DESIGN §8.2):

- Spans are grouped by trace id and each trace becomes one ingest batch with a
  ``trace.recorded`` event, one ``span.recorded`` event per child span and
  ``decision.recorded`` events for spans that represent decisions.
- Span kind comes from ``openinference.span.kind``, then
  ``gen_ai.operation.name``, then the OTel span kind.
- Decision inference: an explicit ``vl.decision_type`` attribute wins; LLM spans
  become ``model_inference``; agent spans become ``agent_action``.
- A malformed trace is rejected alone and reported through ``partialSuccess``;
  malformed input never raises a 500.
"""

from __future__ import annotations

import base64
import binascii
import json
import struct
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from veritas_verify.canonical import canonicalize, sha256_bytes

from ..timeutil import isoformat_z
from .schemas import IngestRequest

MAX_SPANS = 1000
MAX_ATTRIBUTE_DEPTH = 8

_OTEL_SPAN_KINDS = {
    0: "internal",
    1: "internal",
    2: "internal",
    3: "internal",
    4: "internal",
    5: "internal",
}

_DECISION_ATTRIBUTE_KEYS = (
    "gen_ai.request.model",
    "gen_ai.response.model",
    "gen_ai.response.finish_reasons",
    "gen_ai.usage.input_tokens",
    "gen_ai.usage.output_tokens",
    "llm.model_name",
    "llm.token_count.prompt",
    "llm.token_count.completion",
    "openinference.span.kind",
)


class OtlpDecodeError(ValueError):
    """The OTLP request itself is malformed (maps to 400/422, never 500)."""


@dataclass(frozen=True)
class OtlpSpan:
    trace_id: str
    span_id: str
    parent_span_id: str | None
    name: str
    kind: int
    start_ns: int
    end_ns: int
    attributes: dict[str, Any]
    status_code: int = 0
    status_message: str | None = None


@dataclass
class OtlpGroup:
    resource: dict[str, Any] = field(default_factory=dict)
    spans: list[OtlpSpan] = field(default_factory=list)
    rejected: int = 0
    errors: list[str] = field(default_factory=list)


# --- Attribute values ---------------------------------------------------------


def _json_any_value(value: Any) -> Any:
    if not isinstance(value, dict):
        return value
    if "stringValue" in value:
        return str(value["stringValue"])
    if "boolValue" in value:
        return bool(value["boolValue"])
    if "intValue" in value:
        return int(value["intValue"])
    if "doubleValue" in value:
        return float(value["doubleValue"])
    if "bytesValue" in value:
        raw = base64.b64decode(str(value["bytesValue"]))
        return raw.hex()
    if "arrayValue" in value:
        return [_json_any_value(item) for item in (value["arrayValue"] or {}).get("values", [])]
    if "kvlistValue" in value:
        return {
            str(item.get("key")): _json_any_value(item.get("value"))
            for item in (value["kvlistValue"] or {}).get("values", [])
            if isinstance(item, dict)
        }
    return None


def _json_attributes(items: Any) -> dict[str, Any]:
    if not isinstance(items, list):
        return {}
    attributes: dict[str, Any] = {}
    for item in items:
        if isinstance(item, dict) and isinstance(item.get("key"), str):
            attributes[item["key"]] = _json_any_value(item.get("value"))
    return attributes


# --- Protobuf wire format -----------------------------------------------------


def _varint(data: bytes, pos: int) -> tuple[int, int]:
    result = 0
    shift = 0
    while True:
        if pos >= len(data):
            raise OtlpDecodeError("truncated protobuf varint")
        byte = data[pos]
        pos += 1
        result |= (byte & 0x7F) << shift
        if not byte & 0x80:
            return result, pos
        shift += 7
        if shift > 63:
            raise OtlpDecodeError("protobuf varint is too long")


def _fields(data: bytes) -> list[tuple[int, int, Any]]:
    fields: list[tuple[int, int, Any]] = []
    pos = 0
    while pos < len(data):
        key, pos = _varint(data, pos)
        number, wire = key >> 3, key & 0x07
        value: Any
        if wire == 0:
            value, pos = _varint(data, pos)
        elif wire == 1:
            if pos + 8 > len(data):
                raise OtlpDecodeError("truncated protobuf fixed64")
            value = data[pos : pos + 8]
            pos += 8
        elif wire == 2:
            length, pos = _varint(data, pos)
            if pos + length > len(data):
                raise OtlpDecodeError("truncated protobuf bytes")
            value = data[pos : pos + length]
            pos += length
        elif wire == 5:
            if pos + 4 > len(data):
                raise OtlpDecodeError("truncated protobuf fixed32")
            value = data[pos : pos + 4]
            pos += 4
        else:
            raise OtlpDecodeError(f"unsupported protobuf wire type {wire}")
        fields.append((number, wire, value))
    return fields


def _proto_any_value(data: bytes) -> Any:
    for number, wire, value in _fields(data):
        if number == 1 and wire == 2:
            return value.decode("utf-8", errors="replace")
        if number == 2 and wire == 0:
            return bool(value)
        if number == 3 and wire == 0:
            return int(value)
        if number == 4 and wire == 1:
            return struct.unpack("<d", value)[0]
        if number == 5 and wire == 2:
            return [_proto_any_value(item) for n, w, item in _fields(value) if n == 1 and w == 2]
        if number == 6 and wire == 2:
            return _proto_kvlist(value)
        if number == 7 and wire == 2:
            return value.hex()
    return None


def _proto_kvlist(data: bytes) -> dict[str, Any]:
    attributes: dict[str, Any] = {}
    for number, wire, value in _fields(data):
        if number != 1 or wire != 2:
            continue
        key = ""
        raw: Any = None
        for field_number, field_wire, field_value in _fields(value):
            if field_number == 1 and field_wire == 2:
                key = field_value.decode("utf-8", errors="replace")
            elif field_number == 2 and field_wire == 2:
                raw = _proto_any_value(field_value)
        if key:
            attributes[key] = raw
    return attributes


def _proto_attributes(data: bytes) -> dict[str, Any]:
    key = ""
    raw: Any = None
    for number, wire, value in _fields(data):
        if number == 1 and wire == 2:
            key = value.decode("utf-8", errors="replace")
        elif number == 2 and wire == 2:
            raw = _proto_any_value(value)
    return {key: raw} if key else {}


# --- Decoding -----------------------------------------------------------------


def _hex_id(value: str, expected_bytes: int) -> str:
    cleaned = value.strip().lower()
    if len(cleaned) == expected_bytes * 2:
        try:
            bytes.fromhex(cleaned)
        except ValueError:
            pass
        else:
            return cleaned
    try:
        raw = base64.b64decode(value, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise OtlpDecodeError("invalid trace/span id encoding") from exc
    if len(raw) != expected_bytes:
        raise OtlpDecodeError("trace/span id has the wrong length")
    return raw.hex()


def _nanos(value: Any) -> int:
    if isinstance(value, bool):
        raise OtlpDecodeError("invalid timestamp")
    if isinstance(value, int):
        return value
    if isinstance(value, str):
        try:
            return int(value)
        except ValueError as exc:
            raise OtlpDecodeError("invalid timestamp") from exc
    raise OtlpDecodeError("invalid timestamp")


def _span_from_json(raw: dict[str, Any]) -> OtlpSpan:
    trace_id = _hex_id(str(raw.get("traceId", "")), 16)
    span_id = _hex_id(str(raw.get("spanId", "")), 8)
    parent = raw.get("parentSpanId")
    return OtlpSpan(
        trace_id=trace_id,
        span_id=span_id,
        parent_span_id=_hex_id(str(parent), 8) if parent else None,
        name=str(raw.get("name") or "span")[:200],
        kind=int(raw.get("kind") or 0),
        start_ns=_nanos(raw.get("startTimeUnixNano")),
        end_ns=_nanos(raw.get("endTimeUnixNano")),
        attributes=_json_attributes(raw.get("attributes")),
        status_code=int((raw.get("status") or {}).get("code") or 0),
        status_message=(raw.get("status") or {}).get("message"),
    )


def decode_json(body: bytes) -> list[OtlpGroup]:
    try:
        payload = json.loads(body)
    except ValueError as exc:
        raise OtlpDecodeError("request body is not valid JSON") from exc
    if not isinstance(payload, dict):
        raise OtlpDecodeError("OTLP JSON must be an object")
    groups: list[OtlpGroup] = []
    for resource_spans in payload.get("resourceSpans") or []:
        if not isinstance(resource_spans, dict):
            raise OtlpDecodeError("resourceSpans entries must be objects")
        group = OtlpGroup(
            resource=_json_attributes((resource_spans.get("resource") or {}).get("attributes"))
        )
        for scope in resource_spans.get("scopeSpans") or []:
            for raw in (scope or {}).get("spans") or []:
                if not isinstance(raw, dict):
                    group.rejected += 1
                    group.errors.append("span entry is not an object")
                    continue
                try:
                    group.spans.append(_span_from_json(raw))
                except OtlpDecodeError as exc:
                    group.rejected += 1
                    group.errors.append(str(exc))
        groups.append(group)
    return groups


def _span_from_proto(data: bytes) -> OtlpSpan:
    trace_id = ""
    span_id = ""
    parent: bytes | None = None
    name = "span"
    kind = 0
    start = 0
    end = 0
    attributes: dict[str, Any] = {}
    status_code = 0
    status_message: str | None = None
    for number, wire, value in _fields(data):
        if number == 1 and wire == 2:
            trace_id = value.hex()
        elif number == 2 and wire == 2:
            span_id = value.hex()
        elif number == 4 and wire == 2 and value:
            parent = value
        elif number == 5 and wire == 2:
            name = value.decode("utf-8", errors="replace")[:200]
        elif number == 6 and wire == 0:
            kind = int(value)
        elif number == 7 and wire == 1:
            start = struct.unpack("<Q", value)[0]
        elif number == 8 and wire == 1:
            end = struct.unpack("<Q", value)[0]
        elif number == 9 and wire == 2:
            attributes.update(_proto_attributes(value))
        elif number == 15 and wire == 2:
            for status_field, status_wire, status_value in _fields(value):
                if status_field == 2 and status_wire == 2:
                    status_message = status_value.decode("utf-8", errors="replace")
                elif status_field == 3 and status_wire == 0:
                    status_code = int(status_value)
    if not trace_id or not span_id:
        raise OtlpDecodeError("span is missing a trace or span id")
    return OtlpSpan(
        trace_id=trace_id,
        span_id=span_id,
        parent_span_id=parent.hex() if parent else None,
        name=name,
        kind=kind,
        start_ns=start,
        end_ns=end,
        attributes=attributes,
        status_code=status_code,
        status_message=status_message,
    )


def _scope_spans_proto(data: bytes) -> tuple[list[OtlpSpan], int, list[str]]:
    spans: list[OtlpSpan] = []
    rejected = 0
    errors: list[str] = []
    for number, wire, value in _fields(data):
        if number == 2 and wire == 2:
            try:
                spans.append(_span_from_proto(value))
            except OtlpDecodeError as exc:
                rejected += 1
                errors.append(str(exc))
    return spans, rejected, errors


def _resource_proto(data: bytes) -> dict[str, Any]:
    attributes: dict[str, Any] = {}
    for number, wire, value in _fields(data):
        if number == 1 and wire == 2:
            attributes.update(_proto_attributes(value))
    return attributes


def _resource_spans_proto(data: bytes) -> OtlpGroup:
    group = OtlpGroup()
    for number, wire, value in _fields(data):
        if number == 1 and wire == 2:
            group.resource = _resource_proto(value)
        elif number == 2 and wire == 2:
            spans, rejected, errors = _scope_spans_proto(value)
            group.spans.extend(spans)
            group.rejected += rejected
            group.errors.extend(errors)
    return group


def decode_protobuf(body: bytes) -> list[OtlpGroup]:
    groups: list[OtlpGroup] = []
    for number, wire, value in _fields(body):
        if number == 1 and wire == 2:
            groups.append(_resource_spans_proto(value))
    return groups


# --- Mapping ------------------------------------------------------------------


def _iso_from_ns(value: int) -> str:
    moment = datetime.fromtimestamp(value / 1_000_000_000, UTC)
    return isoformat_z(moment)


def _span_kind(span: OtlpSpan) -> str:
    openinference = str(span.attributes.get("openinference.span.kind", "")).upper()
    if openinference in {"LLM", "EMBEDDING"}:
        return "llm"
    if openinference in {"TOOL", "FUNCTION"}:
        return "tool"
    if openinference == "RETRIEVER":
        return "retrieval"
    if openinference == "AGENT":
        return "agent"
    if openinference == "CHAIN":
        return "chain"
    operation = str(span.attributes.get("gen_ai.operation.name", ""))
    if operation.startswith(
        ("chat", "text_completion", "generate_content", "embeddings", "invoke_model")
    ):
        return "llm"
    if operation in {"execute_tool", "tool"}:
        return "tool"
    if operation in {"invoke_agent", "create_agent"}:
        return "agent"
    if operation == "retrieve":
        return "retrieval"
    return _OTEL_SPAN_KINDS.get(span.kind, "internal")


def _decision_attributes(span: OtlpSpan) -> dict[str, Any]:
    return {key: span.attributes[key] for key in _DECISION_ATTRIBUTE_KEYS if key in span.attributes}


def _infer_decision(span: OtlpSpan, kind: str) -> dict[str, Any] | None:
    outcome = "error" if span.status_code == 2 else "success"
    explicit = span.attributes.get("vl.decision_type")
    if isinstance(explicit, str) and explicit.strip():
        return {
            "decision_type": explicit.strip()[:120],
            "outcome": outcome,
            "summary": span.name[:4000],
            "attributes": _decision_attributes(span),
            "occurred_at": _iso_from_ns(span.end_ns or span.start_ns),
        }
    if kind == "llm":
        return {
            "decision_type": "model_inference",
            "outcome": outcome,
            "summary": span.name[:4000],
            "attributes": _decision_attributes(span),
            "occurred_at": _iso_from_ns(span.end_ns or span.start_ns),
        }
    if kind == "agent":
        return {
            "decision_type": "agent_action",
            "outcome": outcome,
            "summary": span.name[:4000],
            "attributes": _decision_attributes(span),
            "occurred_at": _iso_from_ns(span.end_ns or span.start_ns),
        }
    return None


def _safe_name(value: Any, fallback: str, limit: int) -> str:
    cleaned = "".join(
        char if (char.isalnum() or char in "._-") else "-" for char in str(value or fallback)
    ).strip("-.")
    return (cleaned or fallback)[:limit]


def to_ingest_request(resource: dict[str, Any], spans: list[OtlpSpan]) -> IngestRequest:
    """Map one trace's OTLP spans to a strict ingest request."""
    ordered = sorted(spans, key=lambda span: (span.start_ns, span.span_id))
    root = next((span for span in ordered if span.parent_span_id is None), ordered[0])
    started = min(span.start_ns for span in ordered)
    ended = max(span.end_ns or span.start_ns for span in ordered)
    status = "error" if any(span.status_code == 2 for span in ordered) else "ok"

    environment = _safe_name(
        resource.get("deployment.environment.name")
        or resource.get("deployment.environment")
        or "production",
        "production",
        64,
    )
    trace: dict[str, Any] = {
        "trace_id": ordered[0].trace_id,
        "name": root.name,
        "status": status,
        "started_at": _iso_from_ns(started),
        "ended_at": _iso_from_ns(max(ended, started)),
        "attributes": {
            "source": "otlp",
            "service.name": resource.get("service.name"),
        },
    }
    mapped_spans: list[dict[str, Any]] = []
    decisions: list[dict[str, Any]] = []
    for span in ordered:
        kind = _span_kind(span)
        if span.span_id != root.span_id:
            mapped_spans.append(
                {
                    "span_id": span.span_id,
                    "parent_span_id": span.parent_span_id,
                    "kind": kind,
                    "name": span.name,
                    "status": "error" if span.status_code == 2 else "ok",
                    "started_at": _iso_from_ns(span.start_ns),
                    "ended_at": _iso_from_ns(span.end_ns or span.start_ns),
                    "attributes": span.attributes,
                }
            )
        decision = _infer_decision(span, kind)
        if decision is not None:
            decisions.append(decision)
    payload: dict[str, Any] = {
        "agent": {
            "name": _safe_name(resource.get("service.name"), "otlp-agent", 120),
            "version": _safe_name(resource.get("service.version"), "0.0.0", 64),
            "framework": _safe_name(resource.get("telemetry.sdk.name") or "otlp", "otlp", 64),
        },
        "environment": environment,
        "trace": trace,
        "decisions": decisions,
    }
    if mapped_spans:
        payload["spans"] = mapped_spans
    return IngestRequest.model_validate(payload)


def idempotency_key(org_id: uuid.UUID, request: IngestRequest) -> str:
    digest = sha256_bytes(
        canonicalize({"org_id": str(org_id), "ingest": request.model_dump(mode="json")})
    )
    return f"otlp:{digest.hex()}"


__all__ = [
    "MAX_SPANS",
    "OtlpDecodeError",
    "OtlpGroup",
    "OtlpSpan",
    "decode_json",
    "decode_protobuf",
    "idempotency_key",
    "to_ingest_request",
]
