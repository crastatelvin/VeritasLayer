"""``POST /v1/ingest`` (DESIGN §8.2)."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Header, Request, Response

from veritas_verify.canonical import canonicalize, sha256_bytes

from ..db import tenant_connection
from ..errors import Forbidden
from ..identity.dependencies import Principal, PrincipalDep, has_scope
from ..services import get_key_provider, get_object_store
from ..settings import Settings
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

    async with tenant_connection(settings, org_id=principal.org_id) as conn:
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
