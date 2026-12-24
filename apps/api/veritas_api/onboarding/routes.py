"""Onboarding wizard API: state discovery and completion."""

from __future__ import annotations

from fastapi import APIRouter, Request

from ..db import tenant_connection
from ..identity.dependencies import Principal, PrincipalDep
from ..ledger.access import append_access_event, default_project_id
from ..log import current_request_id
from ..settings import Settings
from .schemas import OnboardingState
from .service import get_onboarding_state, mark_onboarding_complete

router = APIRouter(prefix="/v1/onboarding", tags=["onboarding"])


def _settings(request: Request) -> Settings:
    settings: Settings = request.app.state.settings
    return settings


def _actor(principal: Principal) -> dict[str, str]:
    if principal.kind == "api_key":
        return {"type": "api_key", "id": str(principal.api_key_id)}
    return {"type": "user", "id": str(principal.user_id)}


@router.get("", response_model=OnboardingState)
async def onboarding_state(request: Request, principal: PrincipalDep) -> OnboardingState:
    """Current onboarding state: first decision event, covering checkpoint and completion."""
    async with tenant_connection(_settings(request), org_id=principal.org_id) as conn:
        return await get_onboarding_state(conn, principal.org_id)


@router.post("/complete", response_model=OnboardingState)
async def onboarding_complete(request: Request, principal: PrincipalDep) -> OnboardingState:
    """Mark workspace setup complete (idempotent); the first completion is audited."""
    async with tenant_connection(_settings(request), org_id=principal.org_id) as conn:
        state, changed = await mark_onboarding_complete(conn, principal.org_id)
        if changed:
            await append_access_event(
                conn,
                org_id=principal.org_id,
                project_id=principal.project_id or await default_project_id(conn, principal.org_id),
                actor=_actor(principal),
                action="onboarding.completed",
                resource=f"org:{principal.org_id}",
                request_id=current_request_id(),
            )
        return state
