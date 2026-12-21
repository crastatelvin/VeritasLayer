"""Export HTTP routes: create, list, inspect and download verifiable bundles."""

from __future__ import annotations

import uuid
from datetime import datetime

from fastapi import APIRouter, Query, Request, Response

from veritas_verify.canonical import format_hash

from ..db import DbRow, tenant_connection
from ..identity.dependencies import ExportDep
from ..pagination import decode_cursor, encode_cursor
from ..services import get_key_provider, get_object_store
from ..settings import Settings
from .schemas import ExportCreateRequest, ExportList, ExportSummary
from .service import create_export, download_export, get_export, list_exports

router = APIRouter(prefix="/v1/exports", tags=["exports"])


def _settings(request: Request) -> Settings:
    settings: Settings = request.app.state.settings
    return settings


def _summary(row: DbRow) -> ExportSummary:
    return ExportSummary(
        id=row["id"],
        kind=row["kind"],
        status=row["status"],
        project_id=row["project_id"],
        params=row["params"],
        manifest_hash=(
            format_hash(row["manifest_hash"]) if row["manifest_hash"] is not None else None
        ),
        error=row["error"],
        requested_by=row["requested_by"],
        created_at=row["created_at"],
        completed_at=row["completed_at"],
        expires_at=row["expires_at"],
    )


@router.post("", status_code=201, response_model=ExportSummary)
async def create(
    payload: ExportCreateRequest, request: Request, principal: ExportDep
) -> ExportSummary:
    settings = _settings(request)
    async with tenant_connection(settings, org_id=principal.org_id) as conn:
        row = await create_export(
            conn,
            settings,
            principal,
            payload,
            get_object_store(request),
            get_key_provider(request),
        )
    return _summary(row)


@router.get("", response_model=ExportList)
async def list_all(
    request: Request,
    principal: ExportDep,
    limit: int = Query(default=50, ge=1, le=200),
    cursor: str | None = None,
) -> ExportList:
    settings = _settings(request)
    decoded = decode_cursor(cursor, 2)
    after = (
        (datetime.fromisoformat(str(decoded[0])), uuid.UUID(str(decoded[1])))
        if decoded is not None
        else None
    )
    async with tenant_connection(settings, org_id=principal.org_id) as conn:
        rows = await list_exports(conn, principal.org_id, limit=limit + 1, after=after)
    items = rows[:limit]
    next_cursor = (
        encode_cursor([items[-1]["created_at"].isoformat(), str(items[-1]["id"])])
        if len(rows) > limit
        else None
    )
    return ExportList(items=[_summary(row) for row in items], next_cursor=next_cursor)


@router.get("/{export_id}", response_model=ExportSummary)
async def get_one(export_id: uuid.UUID, request: Request, principal: ExportDep) -> ExportSummary:
    settings = _settings(request)
    async with tenant_connection(settings, org_id=principal.org_id) as conn:
        row = await get_export(conn, principal.org_id, export_id)
    return _summary(row)


@router.get("/{export_id}/download")
async def download(export_id: uuid.UUID, request: Request, principal: ExportDep) -> Response:
    settings = _settings(request)
    async with tenant_connection(settings, org_id=principal.org_id) as conn:
        row, data = await download_export(conn, principal, export_id, get_object_store(request))
    return Response(
        content=data,
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="veritas-export-{row["id"]}.zip"'},
    )
