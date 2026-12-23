"""OTLP/HTTP ingest: JSON and protobuf decoding, mapping and partial success."""

from __future__ import annotations

import json
import struct
from typing import Any

import httpx

from .helpers import create_api_key, csrf_headers, register_user

TRACE_HEX = "1" * 32
ROOT_HEX = "a" * 16
LLM_HEX = "b" * 16
TOOL_HEX = "c" * 16


def _attr(key: str, value: Any) -> dict[str, Any]:
    if isinstance(value, bool):
        inner: dict[str, Any] = {"boolValue": value}
    elif isinstance(value, int):
        inner = {"intValue": str(value)}
    elif isinstance(value, float):
        inner = {"doubleValue": value}
    else:
        inner = {"stringValue": str(value)}
    return {"key": key, "value": inner}


def _json_span(
    span_hex: str,
    name: str,
    *,
    parent: str | None = None,
    start_ns: int = 1_700_000_000_000_000_000,
    end_ns: int = 1_700_000_001_000_000_000,
    attributes: list[dict[str, Any]] | None = None,
    status: int = 0,
) -> dict[str, Any]:
    return {
        "traceId": TRACE_HEX,
        "spanId": span_hex,
        "parentSpanId": parent or "",
        "name": name,
        "kind": 1,
        "startTimeUnixNano": str(start_ns),
        "endTimeUnixNano": str(end_ns),
        "attributes": attributes or [],
        "status": {"code": status},
    }


def _json_payload(spans: list[dict[str, Any]], *, service: str = "otlp-test-agent") -> dict:
    return {
        "resourceSpans": [
            {
                "resource": {
                    "attributes": [
                        _attr("service.name", service),
                        _attr("service.version", "1.2.3"),
                        _attr("deployment.environment.name", "staging"),
                    ]
                },
                "scopeSpans": [{"scope": {"name": "test"}, "spans": spans}],
            }
        ]
    }


# --- Hand-encoded OTLP protobuf -------------------------------------------------


def _varint(value: int) -> bytes:
    out = bytearray()
    while True:
        byte = value & 0x7F
        value >>= 7
        if value:
            out.append(byte | 0x80)
        else:
            out.append(byte)
            return bytes(out)


def _tag(field: int, wire: int) -> bytes:
    return _varint((field << 3) | wire)


def _len_field(field: int, payload: bytes) -> bytes:
    return _tag(field, 2) + _varint(len(payload)) + payload


def _varint_field(field: int, value: int) -> bytes:
    return _tag(field, 0) + _varint(value)


def _fixed64_field(field: int, value: int) -> bytes:
    return _tag(field, 1) + struct.pack("<Q", value)


def _any_value_string(value: str) -> bytes:
    return _len_field(1, value.encode())


def _proto_attribute(key: str, value: str) -> bytes:
    return _len_field(1, key.encode()) + _len_field(2, _any_value_string(value))


def _proto_span() -> bytes:
    return b"".join(
        [
            _len_field(1, bytes.fromhex(TRACE_HEX)),
            _len_field(2, bytes.fromhex(LLM_HEX)),
            _len_field(5, b"proto chat span"),
            _varint_field(6, 1),
            _fixed64_field(7, 1_700_000_000_000_000_000),
            _fixed64_field(8, 1_700_000_002_000_000_000),
            _len_field(9, _proto_attribute("gen_ai.operation.name", "chat")),
            _len_field(9, _proto_attribute("gen_ai.request.model", "proto-model")),
        ]
    )


def _proto_request() -> bytes:
    resource = _len_field(1, _proto_attribute("service.name", "proto-agent"))
    scope_spans = _len_field(2, _proto_span())
    resource_spans = _len_field(1, resource) + _len_field(2, scope_spans)
    return _len_field(1, resource_spans)


async def test_otlp_json_maps_spans_and_decisions(
    api_client: httpx.AsyncClient, db_conn: Any
) -> None:
    await register_user(api_client)
    payload = _json_payload(
        [
            _json_span(
                ROOT_HEX,
                "support-agent",
                attributes=[_attr("openinference.span.kind", "AGENT")],
            ),
            _json_span(
                LLM_HEX,
                "chat completion",
                parent=ROOT_HEX,
                attributes=[
                    _attr("gen_ai.operation.name", "chat"),
                    _attr("gen_ai.request.model", "gpt-test"),
                    _attr("customer.email", "alice@example.com"),
                ],
            ),
            _json_span(
                TOOL_HEX,
                "lookup-policy",
                parent=LLM_HEX,
                attributes=[_attr("openinference.span.kind", "TOOL")],
            ),
        ]
    )
    response = await api_client.post(
        "/v1/otlp/v1/traces",
        content=json.dumps(payload),
        headers={"Content-Type": "application/json", **csrf_headers(api_client)},
    )
    assert response.status_code == 200, response.text
    assert response.json() == {}

    decisions = (await api_client.get("/v1/decisions")).json()["items"]
    assert len(decisions) == 2
    by_type = {item["decision_type"]: item for item in decisions}
    assert set(by_type) == {"agent_action", "model_inference"}
    llm = by_type["model_inference"]
    trace = (await api_client.get(f"/v1/decisions/{llm['decision_id']}/trace")).json()
    span_attributes = json.dumps(trace["spans"])
    assert "[REDACTED:email]" in span_attributes
    assert "alice@example.com" not in span_attributes

    with db_conn.cursor() as cur:
        cur.execute(
            "SELECT name FROM environments WHERE org_id = %s AND name = 'staging'",
            (user_org := (await api_client.get("/v1/auth/me")).json()["org"]["id"],),
        )
        assert cur.fetchone() is not None
    assert user_org

    # Identical OTLP retries are idempotent: no duplicated events or decisions.
    replay = await api_client.post(
        "/v1/otlp/v1/traces",
        content=json.dumps(payload),
        headers={"Content-Type": "application/json", **csrf_headers(api_client)},
    )
    assert replay.status_code == 200
    assert len((await api_client.get("/v1/decisions")).json()["items"]) == 2


async def test_otlp_protobuf_decodes(api_client: httpx.AsyncClient) -> None:
    await register_user(api_client)
    response = await api_client.post(
        "/v1/otlp/v1/traces",
        content=_proto_request(),
        headers={
            "Content-Type": "application/x-protobuf",
            **csrf_headers(api_client),
        },
    )
    assert response.status_code == 200, response.text
    assert response.json() == {}
    decisions = (await api_client.get("/v1/decisions")).json()["items"]
    assert len(decisions) == 1
    assert decisions[0]["decision_type"] == "model_inference"
    assert decisions[0]["summary"] == "proto chat span"


async def test_otlp_malformed_rows_partial_success(api_client: httpx.AsyncClient) -> None:
    await register_user(api_client)
    payload = _json_payload(
        [
            _json_span(
                ROOT_HEX, "good-agent", attributes=[_attr("openinference.span.kind", "AGENT")]
            ),
            {
                "traceId": "zz",
                "spanId": "yy",
                "name": "broken",
                "startTimeUnixNano": "1",
                "endTimeUnixNano": "2",
            },
        ]
    )
    response = await api_client.post(
        "/v1/otlp/v1/traces",
        content=json.dumps(payload),
        headers={"Content-Type": "application/json", **csrf_headers(api_client)},
    )
    assert response.status_code == 200, response.text
    partial = response.json()["partialSuccess"]
    assert partial["rejectedSpans"] == "1"
    assert "id" in partial["errorMessage"]
    assert len((await api_client.get("/v1/decisions")).json()["items"]) == 1


async def test_otlp_rejects_bad_requests_without_500(api_client: httpx.AsyncClient) -> None:
    await register_user(api_client)
    bad_proto = await api_client.post(
        "/v1/otlp/v1/traces",
        content=b"\x0a\xff\xff\xff",
        headers={"Content-Type": "application/x-protobuf", **csrf_headers(api_client)},
    )
    assert bad_proto.status_code == 422
    bad_json = await api_client.post(
        "/v1/otlp/v1/traces",
        content=b"{not json",
        headers={"Content-Type": "application/json", **csrf_headers(api_client)},
    )
    assert bad_json.status_code == 422
    unsupported = await api_client.post(
        "/v1/otlp/v1/traces",
        content=b"x",
        headers={"Content-Type": "text/plain", **csrf_headers(api_client)},
    )
    assert unsupported.status_code == 422


async def test_otlp_requires_ingest_permission(
    api_client: httpx.AsyncClient, client_factory: Any
) -> None:
    await register_user(api_client)
    read_key = await create_api_key(api_client, ["read"], name="otlp read")
    reader = client_factory()
    reader.headers["Authorization"] = f"Bearer {read_key['key']}"
    denied = await reader.post(
        "/v1/otlp/v1/traces",
        content=json.dumps(_json_payload([_json_span(ROOT_HEX, "denied")])),
        headers={"Content-Type": "application/json"},
    )
    assert denied.status_code == 403

    ingest_key = await create_api_key(api_client, ["ingest"], name="otlp ingest")
    writer = client_factory()
    writer.headers["Authorization"] = f"Bearer {ingest_key['key']}"
    allowed = await writer.post(
        "/v1/otlp/v1/traces",
        content=json.dumps(
            _json_payload(
                [
                    _json_span(
                        ROOT_HEX,
                        "allowed",
                        attributes=[_attr("openinference.span.kind", "AGENT")],
                    )
                ]
            )
        ),
        headers={"Content-Type": "application/json"},
    )
    assert allowed.status_code == 200, allowed.text
    assert (await api_client.get("/v1/decisions")).json()["items"]
