"""``POST /v1/ingest`` (DESIGN §8.2)."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Header, Request, Response

from veritas_verify.canonical import canonicalize, sha256_bytes

from ..db import pooled_tenant
from ..errors import Forbidden, PayloadTooLarge, ValidationFailed
from ..identity.dependencies import Principal, PrincipalDep, has_scope
from ..services import get_key_provider, get_object_store
from ..settings import Settings
from .otlp import (
    MAX_SPANS,
    OtlpDecodeError,
    OtlpSpan,
    decode_json,
    decode_protobuf,
    idempotency_key,
    to_ingest_request,
)
from .schemas import IngestRequest, IngestResponse
from .service import ingest_batch

router = APIRouter(tags=["ingest"])

IdempotencyKey = Annotated[
    str,
    Header(
        alias="Idempotency-Key",
        min_length=1,
        max_length=255,
        pattern=r"^[!-~]+$",
        description="Unique per logical request; replays return the original receipts.",
    ),
]


def _require_ingest(principal: Principal) -> None:
    if principal.kind == "session":
        if principal.role not in ("owner", "admin", "developer"):
            raise Forbidden("your role cannot ingest events")
        return
    if not has_scope(principal, "ingest"):
        raise Forbidden("API key lacks the 'ingest' scope")


@router.post("/v1/ingest", status_code=201, response_model=IngestResponse)
async def ingest(
    payload: IngestRequest,
    request: Request,
    response: Response,
    principal: PrincipalDep,
    idempotency_key: IdempotencyKey,
) -> IngestResponse:
    """Record a trace/span/decision batch atomically in the verifiable ledger."""
    _require_ingest(principal)
    settings: Settings = request.app.state.settings
    # Hash the canonical (validated) body, not raw bytes, so equivalent requests replay.
    request_hash = sha256_bytes(canonicalize(payload.model_dump(mode="json")))

    async with pooled_tenant(settings, request.app.state.db_pool, org_id=principal.org_id) as conn:
        result, replayed, usage_warning = await ingest_batch(
            conn,
            settings,
            principal,
            payload,
            idempotency_key=idempotency_key,
            request_hash=request_hash,
            object_store=get_object_store(request),
            key_provider=get_key_provider(request),
        )
    if replayed:
        response.headers["Idempotent-Replayed"] = "true"
    if usage_warning is not None:
        response.headers["X-VL-Usage-Warning"] = usage_warning
    return result


_OTLP_JSON = "application/json"
_OTLP_PROTOBUF = frozenset({"application/x-protobuf", "application/protobuf"})


@router.post("/v1/otlp/v1/traces")
async def otlp_traces(request: Request, principal: PrincipalDep) -> dict[str, Any]:
    """OTLP/HTTP traces (JSON or protobuf). Malformed traces are partially rejected."""
    _require_ingest(principal)
    settings: Settings = request.app.state.settings
    content_type = request.headers.get("content-type", "").split(";")[0].strip().lower()
    body = await request.body()
    try:
        if content_type == _OTLP_JSON:
            groups = decode_json(body)
        elif content_type in _OTLP_PROTOBUF:
            groups = decode_protobuf(body)
        else:
            raise ValidationFailed(
                "Content-Type must be application/json or application/x-protobuf"
            )
    except OtlpDecodeError as exc:
        raise ValidationFailed(f"invalid OTLP request: {exc}") from exc

    resources: dict[str, dict[str, Any]] = {}
    by_trace: dict[str, list[OtlpSpan]] = {}
    total = 0
    rejected = 0
    errors: list[str] = []
    for group in groups:
        rejected += group.rejected
        errors.extend(group.errors[:3])
        for span in group.spans:
            total += 1
            if total > MAX_SPANS:
                break
            resources.setdefault(span.trace_id, group.resource)
            by_trace.setdefault(span.trace_id, []).append(span)
        if total > MAX_SPANS:
            break
    overflow = max(0, total - MAX_SPANS)

    rejected += overflow
    if overflow:
        errors.append(f"more than {MAX_SPANS} spans in one request; the excess was rejected")
    object_store = get_object_store(request)
    key_provider = get_key_provider(request)

    async with pooled_tenant(settings, request.app.state.db_pool, org_id=principal.org_id) as conn:
        for trace_id, spans in by_trace.items():
            try:
                mapped = to_ingest_request(resources.get(trace_id, {}), spans)
            except ValueError as exc:
                rejected += len(spans)
                errors.append(f"trace {trace_id}: {exc}")
                continue
            request_hash = sha256_bytes(canonicalize(mapped.model_dump(mode="json")))
            try:
                async with conn.transaction():
                    await ingest_batch(
                        conn,
                        settings,
                        principal,
                        mapped,
                        idempotency_key=idempotency_key(principal.org_id, mapped),
                        request_hash=request_hash,
                        object_store=object_store,
                        key_provider=key_provider,
                    )
            except (ValidationFailed, PayloadTooLarge) as exc:
                rejected += len(spans)
                errors.append(f"trace {trace_id}: {exc}")
    if rejected == 0:
        return {}
    return {
        "partialSuccess": {
            "rejectedSpans": str(rejected),
            "errorMessage": "; ".join(errors[:5])[:1000],
        }
    }
