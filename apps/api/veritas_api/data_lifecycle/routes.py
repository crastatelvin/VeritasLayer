"""Data lifecycle HTTP routes (``/v1/retention-policies``, ``/v1/legal-holds``, ``/v1/dsar``)."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Query, Request, Response

from ..db import DbConnection, tenant_connection
from ..identity.dependencies import (
    DsarExecuteDep,
    LifecycleAdminDep,
    LifecycleWriteDep,
    Principal,
    ReadDep,
)
from ..ledger.access import append_access_event, default_project_id
from ..log import current_request_id
from ..services import get_key_provider, get_object_store
from ..settings import Settings
from . import dsar, holds, retention
from .schemas import (
    DsarApproveRequest,
    DsarCreateRequest,
    DsarList,
    DsarRejectRequest,
    DsarView,
    LegalHoldCreateRequest,
    LegalHoldList,
    LegalHoldView,
    RetentionPolicyCreateRequest,
    RetentionPolicyList,
    RetentionPolicyPreviewRequest,
    RetentionPolicyView,
    RetentionPreview,
)

router = APIRouter(tags=["data-lifecycle"])


def _settings(request: Request) -> Settings:
    settings: Settings = request.app.state.settings
    return settings


def _actor(principal: Principal) -> dict[str, str]:
    if principal.kind == "api_key":
        return {"type": "api_key", "id": str(principal.api_key_id)}
    return {"type": "user", "id": str(principal.user_id)}


async def _log_access(conn: DbConnection, principal: Principal, action: str, resource: str) -> None:
    project_id = principal.project_id or await default_project_id(conn, principal.org_id)
    await append_access_event(
        conn,
        org_id=principal.org_id,
        project_id=project_id,
        actor=_actor(principal),
        action=action,
        resource=resource,
        request_id=current_request_id(),
    )


# --- Retention ----------------------------------------------------------------


@router.get("/v1/retention-policies", response_model=RetentionPolicyList)
async def list_retention_policies(request: Request, principal: ReadDep) -> RetentionPolicyList:
    settings = _settings(request)
    async with tenant_connection(settings, org_id=principal.org_id) as conn:
        result = await retention.list_policies(conn, principal.org_id)
        await _log_access(conn, principal, "retention.policies_viewed", "retention_policies")
    return result


@router.post("/v1/retention-policies", status_code=201, response_model=RetentionPolicyView)
async def upsert_retention_policy(
    payload: RetentionPolicyCreateRequest,
    request: Request,
    principal: LifecycleWriteDep,
) -> RetentionPolicyView:
    settings = _settings(request)
    async with tenant_connection(settings, org_id=principal.org_id) as conn:
        return await retention.create_or_update_policy(conn, settings, principal, payload)


@router.post("/v1/retention-policies/preview", response_model=RetentionPreview)
async def preview_retention_policy(
    payload: RetentionPolicyPreviewRequest,
    request: Request,
    principal: ReadDep,
) -> RetentionPreview:
    settings = _settings(request)
    async with tenant_connection(settings, org_id=principal.org_id) as conn:
        preview = await retention.preview_policy(conn, principal.org_id, payload)
        await _log_access(conn, principal, "retention.previewed", "retention_policies")
    return preview


# --- Legal holds --------------------------------------------------------------


@router.get("/v1/legal-holds", response_model=LegalHoldList)
async def list_legal_holds(
    request: Request,
    principal: ReadDep,
    project_id: uuid.UUID | None = Query(default=None),
    active: bool | None = Query(default=None),
) -> LegalHoldList:
    settings = _settings(request)
    async with tenant_connection(settings, org_id=principal.org_id) as conn:
        items = await holds.list_legal_holds(
            conn, principal.org_id, project_id=project_id, active=active
        )
        await _log_access(conn, principal, "legal_hold.listed", "legal_holds")
    return LegalHoldList(items=items)


@router.post("/v1/legal-holds", status_code=201, response_model=LegalHoldView)
async def create_legal_hold(
    payload: LegalHoldCreateRequest,
    request: Request,
    principal: LifecycleWriteDep,
) -> LegalHoldView:
    settings = _settings(request)
    async with tenant_connection(settings, org_id=principal.org_id) as conn:
        return await holds.create_legal_hold(conn, settings, principal, payload)


@router.post("/v1/legal-holds/{hold_id}/release", response_model=LegalHoldView)
async def release_legal_hold(
    hold_id: uuid.UUID,
    request: Request,
    principal: LifecycleAdminDep,
) -> LegalHoldView:
    settings = _settings(request)
    async with tenant_connection(settings, org_id=principal.org_id) as conn:
        return await holds.release_legal_hold(conn, principal, hold_id)


# --- DSAR ---------------------------------------------------------------------


@router.get("/v1/dsar", response_model=DsarList)
async def list_dsar(request: Request, principal: ReadDep) -> DsarList:
    settings = _settings(request)
    key_provider = get_key_provider(request)
    async with tenant_connection(settings, org_id=principal.org_id) as conn:
        items = await dsar.list_dsars(conn, key_provider, principal.org_id)
        await _log_access(conn, principal, "dsar.listed", "dsar_requests")
    return DsarList(items=items)


@router.post("/v1/dsar", status_code=201, response_model=DsarView)
async def create_dsar(
    payload: DsarCreateRequest,
    request: Request,
    principal: LifecycleWriteDep,
) -> DsarView:
    settings = _settings(request)
    key_provider = get_key_provider(request)
    async with tenant_connection(settings, org_id=principal.org_id) as conn:
        return await dsar.create_dsar(conn, settings, key_provider, principal, payload)


@router.get("/v1/dsar/{dsar_id}", response_model=DsarView)
async def get_dsar(dsar_id: uuid.UUID, request: Request, principal: ReadDep) -> DsarView:
    settings = _settings(request)
    key_provider = get_key_provider(request)
    async with tenant_connection(settings, org_id=principal.org_id) as conn:
        view = await dsar.get_dsar(conn, key_provider, principal.org_id, dsar_id)
        await _log_access(conn, principal, "dsar.viewed", f"dsar:{dsar_id}")
    return view


@router.post("/v1/dsar/{dsar_id}/approve", response_model=DsarView)
async def approve_dsar(
    dsar_id: uuid.UUID,
    request: Request,
    principal: LifecycleAdminDep,
    payload: DsarApproveRequest | None = None,
) -> DsarView:
    settings = _settings(request)
    key_provider = get_key_provider(request)
    async with tenant_connection(settings, org_id=principal.org_id) as conn:
        return await dsar.approve_dsar(conn, settings, key_provider, principal, dsar_id, payload)


@router.post("/v1/dsar/{dsar_id}/reject", response_model=DsarView)
async def reject_dsar(
    dsar_id: uuid.UUID,
    payload: DsarRejectRequest,
    request: Request,
    principal: LifecycleAdminDep,
) -> DsarView:
    settings = _settings(request)
    key_provider = get_key_provider(request)
    async with tenant_connection(settings, org_id=principal.org_id) as conn:
        return await dsar.reject_dsar(conn, settings, key_provider, principal, dsar_id, payload)


@router.post("/v1/dsar/{dsar_id}/execute", response_model=DsarView)
async def execute_dsar(
    dsar_id: uuid.UUID,
    request: Request,
    principal: DsarExecuteDep,
) -> DsarView:
    settings = _settings(request)
    key_provider = get_key_provider(request)
    object_store = get_object_store(request)
    async with tenant_connection(settings, org_id=principal.org_id) as conn:
        return await dsar.execute_dsar(
            conn, settings, key_provider, object_store, principal, dsar_id
        )


@router.get("/v1/dsar/{dsar_id}/bundle")
async def download_dsar_bundle(
    dsar_id: uuid.UUID,
    request: Request,
    principal: DsarExecuteDep,
) -> Response:
    settings = _settings(request)
    key_provider = get_key_provider(request)
    object_store = get_object_store(request)
    async with tenant_connection(settings, org_id=principal.org_id) as conn:
        row, data = await dsar.download_bundle(conn, key_provider, object_store, principal, dsar_id)
    return Response(
        content=data,
        media_type="application/zip",
        headers={
            "Content-Disposition": (
                f'attachment; filename="veritas-dsar-{row.id}-access-bundle.zip"'
            )
        },
    )
