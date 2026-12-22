"""Incident register HTTP routes (``/v1/incidents``)."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from fastapi import APIRouter, Query, Request, Response

from ..db import tenant_connection
from ..errors import ValidationFailed
from ..identity.dependencies import IncidentWriteDep, ReadDep
from ..pagination import decode_cursor, encode_cursor
from . import service
from .schemas import (
    IncidentCommentRequest,
    IncidentCreateRequest,
    IncidentLinkRequest,
    IncidentList,
    IncidentUpdateRequest,
    IncidentView,
)

router = APIRouter(prefix="/v1/incidents", tags=["incidents"])


def _after(cursor: str | None) -> tuple[datetime, uuid.UUID] | None:
    if cursor is None:
        return None
    decoded = decode_cursor(cursor, 2)
    assert decoded is not None
    try:
        return (datetime.fromisoformat(str(decoded[0])), uuid.UUID(str(decoded[1])))
    except ValueError:
        raise ValidationFailed("invalid cursor") from None


@router.post("", status_code=201, response_model=IncidentView)
async def create_incident(
    payload: IncidentCreateRequest, request: Request, principal: IncidentWriteDep
) -> IncidentView:
    settings = request.app.state.settings
    async with tenant_connection(settings, org_id=principal.org_id) as conn:
        detail = await service.create_incident(conn, principal, payload)
    return IncidentView.model_validate(detail)


@router.get("", response_model=IncidentList)
async def list_incidents(
    request: Request,
    principal: ReadDep,
    status: str | None = Query(default=None),
    severity: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    cursor: str | None = None,
) -> IncidentList:
    settings = request.app.state.settings
    async with tenant_connection(settings, org_id=principal.org_id) as conn:
        rows = await service.list_incidents(
            conn,
            principal.org_id,
            status=status,
            severity=severity,
            limit=limit + 1,
            after=_after(cursor),
        )
    items = rows[:limit]
    next_cursor = (
        encode_cursor([items[-1]["created_at"].isoformat(), str(items[-1]["id"])])
        if len(rows) > limit
        else None
    )
    return IncidentList(
        items=[IncidentView.model_validate(row) for row in items], next_cursor=next_cursor
    )


@router.get("/{incident_id}", response_model=IncidentView)
async def get_incident(
    incident_id: uuid.UUID, request: Request, principal: ReadDep
) -> IncidentView:
    settings = request.app.state.settings
    async with tenant_connection(settings, org_id=principal.org_id) as conn:
        detail = await service.get_incident(conn, principal.org_id, incident_id)
    return IncidentView.model_validate(detail)


@router.patch("/{incident_id}", response_model=IncidentView)
async def update_incident(
    incident_id: uuid.UUID,
    payload: IncidentUpdateRequest,
    request: Request,
    principal: IncidentWriteDep,
) -> IncidentView:
    settings = request.app.state.settings
    async with tenant_connection(settings, org_id=principal.org_id) as conn:
        detail = await service.update_incident(conn, principal, incident_id, payload)
    return IncidentView.model_validate(detail)


@router.post("/{incident_id}/comments", response_model=IncidentView)
async def add_comment(
    incident_id: uuid.UUID,
    payload: IncidentCommentRequest,
    request: Request,
    principal: IncidentWriteDep,
) -> IncidentView:
    settings = request.app.state.settings
    async with tenant_connection(settings, org_id=principal.org_id) as conn:
        detail = await service.add_comment(conn, principal, incident_id, payload)
    return IncidentView.model_validate(detail)


@router.post("/{incident_id}/links", response_model=IncidentView)
async def link_decision(
    incident_id: uuid.UUID,
    payload: IncidentLinkRequest,
    request: Request,
    principal: IncidentWriteDep,
) -> IncidentView:
    settings = request.app.state.settings
    async with tenant_connection(settings, org_id=principal.org_id) as conn:
        detail = await service.link_decision(conn, principal, incident_id, payload)
    return IncidentView.model_validate(detail)


@router.delete("/{incident_id}/links/{decision_id}", status_code=204)
async def unlink_decision(
    incident_id: uuid.UUID,
    decision_id: str,
    request: Request,
    principal: IncidentWriteDep,
) -> Response:
    settings = request.app.state.settings
    async with tenant_connection(settings, org_id=principal.org_id) as conn:
        await service.unlink_decision(conn, principal, incident_id, decision_id)
    return Response(status_code=204)


@router.post("/{incident_id}/export")
async def export_incident_packet(
    incident_id: uuid.UUID, request: Request, principal: IncidentWriteDep
) -> dict[str, Any]:
    """Downloadable JSON report packet; its manifest hash is ledgered."""
    settings = request.app.state.settings
    async with tenant_connection(settings, org_id=principal.org_id) as conn:
        return await service.export_packet(conn, principal, incident_id)
