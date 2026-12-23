"""Approval queue HTTP routes (``/v1/approvals``)."""

from __future__ import annotations

import uuid
from datetime import datetime

from fastapi import APIRouter, Query, Request

from ..identity.dependencies import (
    ApprovalRequestDep,
    HumanDep,
    ReadDep,
)
from ..identity.service import notify_approval_requested
from ..pagination import decode_cursor, encode_cursor
from ..settings import Settings
from . import service
from .schemas import (
    ApprovalCancelRequest,
    ApprovalCreateRequest,
    ApprovalDecideRequest,
    ApprovalList,
    ApprovalView,
)

router = APIRouter(prefix="/v1/approvals", tags=["approvals"])


def _settings(request: Request) -> Settings:
    settings: Settings = request.app.state.settings
    return settings


def _after(cursor: str | None) -> tuple[datetime, uuid.UUID] | None:
    if cursor is None:
        return None
    decoded = decode_cursor(cursor, 2)
    assert decoded is not None
    try:
        return (datetime.fromisoformat(str(decoded[0])), uuid.UUID(str(decoded[1])))
    except ValueError:
        from ..errors import ValidationFailed

        raise ValidationFailed("invalid cursor") from None


@router.post("", status_code=201, response_model=ApprovalView)
async def create_approval(
    payload: ApprovalCreateRequest, request: Request, principal: ApprovalRequestDep
) -> ApprovalView:
    from ..db import tenant_connection

    async with tenant_connection(_settings(request), org_id=principal.org_id) as conn:
        detail = await service.create_approval(conn, principal, payload)
        await notify_approval_requested(
            conn,
            _settings(request),
            request.app.state.email_sender,
            org_id=principal.org_id,
            approval_id=detail["id"],
            title=detail["title"],
            required_role=detail["required_role"],
        )
    return ApprovalView.model_validate(detail)


@router.get("", response_model=ApprovalList)
async def list_approvals(
    request: Request,
    principal: ReadDep,
    status: str | None = Query(default=None),
    decision_id: str | None = Query(default=None, max_length=128),
    limit: int = Query(default=50, ge=1, le=200),
    cursor: str | None = None,
) -> ApprovalList:
    from ..db import tenant_connection

    after = _after(cursor)
    async with tenant_connection(_settings(request), org_id=principal.org_id) as conn:
        rows = await service.list_approvals(
            conn,
            principal.org_id,
            status=status,
            decision_id=decision_id,
            limit=limit + 1,
            after=after,
        )
    items = rows[:limit]
    next_cursor = (
        encode_cursor([items[-1]["created_at"].isoformat(), str(items[-1]["id"])])
        if len(rows) > limit
        else None
    )
    return ApprovalList(
        items=[ApprovalView.model_validate(row) for row in items],
        next_cursor=next_cursor,
    )


@router.get("/{approval_id}", response_model=ApprovalView)
async def get_approval(
    approval_id: uuid.UUID, request: Request, principal: ReadDep
) -> ApprovalView:
    from ..db import tenant_connection

    async with tenant_connection(_settings(request), org_id=principal.org_id) as conn:
        detail = await service.get_approval(conn, principal.org_id, approval_id)
    return ApprovalView.model_validate(detail)


@router.post("/{approval_id}/decide", response_model=ApprovalView)
async def decide(
    approval_id: uuid.UUID,
    payload: ApprovalDecideRequest,
    request: Request,
    principal: HumanDep,
) -> ApprovalView:
    from ..db import tenant_connection

    settings = _settings(request)
    async with tenant_connection(settings, org_id=principal.org_id) as conn:
        detail = await service.decide_approval(conn, settings, principal, approval_id, payload)
    return ApprovalView.model_validate(detail)


@router.post("/{approval_id}/cancel", response_model=ApprovalView)
async def cancel(
    approval_id: uuid.UUID,
    payload: ApprovalCancelRequest,
    request: Request,
    principal: HumanDep,
) -> ApprovalView:
    from ..db import tenant_connection

    async with tenant_connection(_settings(request), org_id=principal.org_id) as conn:
        detail = await service.cancel_approval(conn, principal, approval_id, payload.reason)
    return ApprovalView.model_validate(detail)
