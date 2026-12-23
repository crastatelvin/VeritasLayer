"""Audit-of-auditors read API (``GET /v1/audit-log``)."""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Query, Request

from veritas_verify.canonical import format_hash

from ..db import DbRow, fetchall, fetchone, tenant_connection
from ..errors import NotFound
from ..identity.dependencies import AuditLogDep, Principal
from ..ledger.access import append_access_event, default_project_id
from ..ledger.schemas import LedgerEventDetail, LedgerEventList, LedgerEventSummary
from ..log import current_request_id
from ..pagination import decode_cursor, encode_cursor
from ..settings import Settings

router = APIRouter(prefix="/v1/audit-log", tags=["audit"])


def _event_detail(row: DbRow) -> dict[str, object]:
    data: dict[str, object] = dict(row)
    for field in ("prev_hash", "event_hash", "plaintext_hash", "ciphertext_hash"):
        if data.get(field) is not None:
            data[field] = format_hash(data[field])  # type: ignore[arg-type]
    return data


def _actor(principal: Principal) -> dict[str, str]:
    if principal.kind == "api_key":
        return {"type": "api_key", "id": str(principal.api_key_id)}
    return {"type": "user", "id": str(principal.user_id)}


@router.get("", response_model=LedgerEventList)
async def audit_log(
    request: Request,
    principal: AuditLogDep,
    limit: int = Query(default=50, ge=1, le=200),
    cursor: str | None = None,
    stream_id: Literal["access", "governance"] | None = None,
    event_type: str | None = None,
) -> LedgerEventList:
    """List access and governance events for the org (viewing is itself audited)."""
    settings: Settings = request.app.state.settings
    decoded = decode_cursor(cursor, 1)
    after = int(decoded[0]) if decoded is not None else None

    async with tenant_connection(settings, org_id=principal.org_id) as conn:
        rows = await fetchall(
            conn,
            """
            SELECT global_seq, event_id, event_type, stream_id, seq, occurred_at,
                   received_at, trace_id, span_id, actor, envelope -> 'decision' AS decision
            FROM ledger_events
            WHERE org_id = %s
              AND stream_id IN ('access', 'governance')
              AND (%s::uuid IS NULL OR project_id = %s)
              AND (%s::text IS NULL OR stream_id = %s)
              AND (%s::text IS NULL OR event_type = %s)
              AND (%s::bigint IS NULL OR global_seq > %s)
            ORDER BY global_seq
            LIMIT %s
            """,
            (
                principal.org_id,
                principal.project_id,
                principal.project_id,
                stream_id,
                stream_id,
                event_type,
                event_type,
                after,
                after,
                limit + 1,
            ),
        )
        items = rows[:limit]
        next_cursor = encode_cursor([items[-1]["global_seq"]]) if len(rows) > limit else None
        await append_access_event(
            conn,
            org_id=principal.org_id,
            project_id=principal.project_id or await default_project_id(conn, principal.org_id),
            actor=_actor(principal),
            action="audit_log.viewed",
            resource="audit-log",
            request_id=current_request_id(),
        )

    return LedgerEventList(
        items=[LedgerEventSummary.model_validate(row) for row in items],
        next_cursor=next_cursor,
    )


@router.get("/{event_id}", response_model=LedgerEventDetail)
async def audit_event(event_id: str, request: Request, principal: AuditLogDep) -> LedgerEventDetail:
    """One access/governance event with its envelope; viewing is itself audited."""
    settings: Settings = request.app.state.settings
    async with tenant_connection(settings, org_id=principal.org_id) as conn:
        row = await fetchone(
            conn,
            """
            SELECT global_seq, event_id, event_type, stream_id, seq, occurred_at,
                   received_at, trace_id, span_id, actor, envelope -> 'decision' AS decision,
                   project_id, prev_hash, event_hash, payload_ref, plaintext_hash,
                   ciphertext_hash, key_id, envelope
            FROM ledger_events
            WHERE org_id = %s AND event_id = %s
              AND stream_id IN ('access', 'governance')
            """,
            (principal.org_id, event_id),
        )
        if row is None or (
            principal.project_id is not None and row["project_id"] != principal.project_id
        ):
            raise NotFound("Audit event not found")
        await append_access_event(
            conn,
            org_id=principal.org_id,
            project_id=row["project_id"],
            actor=_actor(principal),
            action="audit_log.viewed",
            resource=f"audit-log:{event_id}",
            request_id=current_request_id(),
        )
    return LedgerEventDetail.model_validate(_event_detail(row))
