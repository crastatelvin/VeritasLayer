"""Usage and plan read API (``/v1/usage``, ``/v1/plan``)."""

from __future__ import annotations

from fastapi import APIRouter, Request

from ..db import tenant_connection
from ..identity.dependencies import ReadDep
from ..settings import Settings
from .schemas import PlanResponse, UsageResponse
from .service import plan_snapshot, usage_snapshot

router = APIRouter(prefix="/v1", tags=["billing"])


@router.get("/usage", response_model=UsageResponse)
async def get_usage(request: Request, principal: ReadDep) -> UsageResponse:
    """Current-period meters against the organization's plan limits."""
    settings: Settings = request.app.state.settings
    async with tenant_connection(settings, org_id=principal.org_id) as conn:
        return await usage_snapshot(conn, principal.org_id)


@router.get("/plan", response_model=PlanResponse)
async def get_plan(request: Request, principal: ReadDep) -> PlanResponse:
    """The organization's plan and the internal plan catalog."""
    settings: Settings = request.app.state.settings
    async with tenant_connection(settings, org_id=principal.org_id) as conn:
        return await plan_snapshot(conn, principal.org_id)
