"""Compliance center HTTP routes (``/v1/frameworks``, ``/v1/compliance/*``)."""

from __future__ import annotations

import uuid
from datetime import datetime

from fastapi import APIRouter, Query, Request

from ..db import tenant_connection
from ..identity.dependencies import ComplianceAttestDep, ExportDep, ReadDep
from ..settings import Settings
from . import service
from .schemas import (
    AttestRequest,
    ComplianceReport,
    ControlAssessment,
    ControlList,
    FrameworkList,
    ReportRequest,
)

router = APIRouter(tags=["compliance"])


def _settings(request: Request) -> Settings:
    settings: Settings = request.app.state.settings
    return settings


@router.get("/v1/frameworks", response_model=FrameworkList)
async def list_frameworks(request: Request, principal: ReadDep) -> FrameworkList:
    """List the shipped compliance framework packs and their control counts."""
    async with tenant_connection(_settings(request), org_id=principal.org_id) as conn:
        items = await service.list_frameworks(conn)
    return FrameworkList(items=items)


@router.get("/v1/compliance/controls", response_model=ControlList)
async def list_controls(
    request: Request,
    principal: ReadDep,
    framework: str | None = Query(default=None, max_length=80),
    period_start: datetime | None = Query(default=None),
    period_end: datetime | None = Query(default=None),
) -> ControlList:
    """Assess controls for the period; automation evidence is recomputed and stored."""
    async with tenant_connection(_settings(request), org_id=principal.org_id) as conn:
        return await service.get_controls(
            conn,
            principal.org_id,
            framework_key=framework,
            period_start=period_start,
            period_end=period_end,
        )


@router.post(
    "/v1/compliance/controls/{control_id}/attest",
    response_model=ControlAssessment,
)
async def attest_control(
    control_id: uuid.UUID,
    payload: AttestRequest,
    request: Request,
    principal: ComplianceAttestDep,
) -> ControlAssessment:
    """Sign a manual attestation with narrative, owner and expiry."""
    settings = _settings(request)
    async with tenant_connection(settings, org_id=principal.org_id) as conn:
        return await service.attest_control(conn, settings, principal, control_id, payload)


@router.post("/v1/compliance/reports", response_model=ComplianceReport)
async def generate_report(
    payload: ReportRequest,
    request: Request,
    principal: ExportDep,
) -> ComplianceReport:
    """Generate a framework/period compliance report and record it in the ledger."""
    settings = _settings(request)
    async with tenant_connection(settings, org_id=principal.org_id) as conn:
        return await service.generate_report(conn, settings, principal, payload)
