"""Policy governance HTTP routes (``/v1/policies`` and the evaluate hot path)."""

from __future__ import annotations

import uuid
from datetime import datetime

from fastapi import APIRouter, Body, Query, Request, Response

from ..db import fetchone, tenant_connection
from ..errors import NotFound, ValidationFailed
from ..identity.dependencies import (
    PolicyActivateDep,
    PolicyAuthorDep,
    PolicyEvaluateContextDep,
    ReadDep,
    principal_creator_id,
    scoped_project_id,
)
from ..jobs.queue import enqueue
from ..pagination import decode_cursor, encode_cursor
from ..settings import Settings
from . import service, simulation
from .cache import PolicyCache
from .evaluate import evaluate_context
from .schemas import (
    EvaluateRequest,
    EvaluateResponse,
    PolicyActivateRequest,
    PolicyCreateRequest,
    PolicyDetail,
    PolicyList,
    PolicyRetireRequest,
    PolicyRollbackRequest,
    PolicySummary,
    PolicyUpdateRequest,
    PolicyVersionRequest,
    SimulationRequest,
    SimulationView,
)

router = APIRouter(prefix="/v1/policies", tags=["policies"])


def _settings(request: Request) -> Settings:
    settings: Settings = request.app.state.settings
    return settings


def _cache(request: Request) -> PolicyCache:
    cache: PolicyCache = request.app.state.policy_cache
    return cache


def _after(cursor: str | None) -> tuple[datetime, str] | None:
    if cursor is None:
        return None
    decoded = decode_cursor(cursor, 2)
    assert decoded is not None
    try:
        return (datetime.fromisoformat(str(decoded[0])), str(decoded[1]))
    except ValueError as exc:
        raise ValidationFailed("invalid cursor") from exc


@router.post("", status_code=201, response_model=PolicyDetail)
async def create_policy(
    payload: PolicyCreateRequest, request: Request, principal: PolicyAuthorDep
) -> PolicyDetail:
    async with tenant_connection(_settings(request), org_id=principal.org_id) as conn:
        detail = await service.create_policy(conn, principal, payload)
    return PolicyDetail.model_validate(detail)


@router.get("", response_model=PolicyList)
async def list_policies(
    request: Request,
    principal: ReadDep,
    limit: int = Query(default=50, ge=1, le=200),
    cursor: str | None = None,
) -> PolicyList:
    after = _after(cursor)
    async with tenant_connection(_settings(request), org_id=principal.org_id) as conn:
        rows = await service.list_policies(
            conn,
            principal.org_id,
            limit=limit + 1,
            after=after,
            project_scope=principal.project_id,
        )
    items = rows[:limit]
    next_cursor = (
        encode_cursor([items[-1]["created_at"].isoformat(), items[-1]["id"]])
        if len(rows) > limit
        else None
    )
    return PolicyList(
        items=[PolicySummary.model_validate(row) for row in items],
        next_cursor=next_cursor,
    )


@router.post("/evaluate", response_model=EvaluateResponse)
async def evaluate_policies(
    payload: EvaluateRequest, request: Request, auth: PolicyEvaluateContextDep
) -> EvaluateResponse:
    settings = _settings(request)
    principal = auth.principal
    conn = auth.conn
    project_id = scoped_project_id(principal, payload.project_id)
    # An unbound API key may target any project in its org; verify it exists
    # before it reaches the cache or policy_evaluations' project FK.
    if payload.project_id is not None and principal.project_id is None:
        found = await fetchone(
            conn,
            "SELECT 1 AS ok FROM projects WHERE org_id = %s AND id = %s",
            (principal.org_id, project_id),
        )
        if found is None:
            raise NotFound("Project not found")
    result = await evaluate_context(
        settings=settings,
        cache=_cache(request),
        principal=principal,
        context=payload.context,
        project_id=project_id,
        decision_id=payload.decision_id,
        conn=conn,
    )
    return EvaluateResponse.model_validate(result.to_dict())


@router.post("/{policy_id}/simulate", response_model=SimulationView)
async def simulate_policy(
    policy_id: str,
    payload: SimulationRequest,
    request: Request,
    response: Response,
    principal: PolicyAuthorDep,
) -> SimulationView:
    """Dry-run a version against a context or historical decisions (bounded).

    Small ranges run inline (200); larger ones enqueue ``policy.simulate`` and
    return 202 with a queued simulation to poll. Simulations write no ledger
    events.
    """
    settings = _settings(request)
    project_id = scoped_project_id(principal, payload.project_id)
    limit = min(
        payload.limit or settings.policy_simulation_max_decisions,
        settings.policy_simulation_max_decisions,
    )
    request_data = payload.model_dump(mode="json")
    request_data["project_id"] = str(project_id) if project_id is not None else None
    request_data["limit"] = limit
    async with tenant_connection(settings, org_id=principal.org_id) as conn:
        target = await service.get_simulation_target(conn, principal, policy_id, payload.version)
        if payload.context is not None:
            decisions = 1
        else:
            decisions = await simulation.count_simulation_decisions(
                conn,
                principal.org_id,
                project_id=project_id,
                since=payload.since,
                until=payload.until,
            )
        inline = decisions <= settings.policy_simulation_inline_max
        row = await simulation.create_simulation(
            conn,
            org_id=principal.org_id,
            policy_id=policy_id,
            version=int(target["version"]),
            project_id=project_id,
            request=request_data,
            created_by=principal_creator_id(principal),
            status="running" if inline else "queued",
        )
        simulation_id = uuid.UUID(str(row["id"]))
        if inline:
            result = await simulation.run_simulation(
                conn,
                settings,
                org_id=principal.org_id,
                policy_id=policy_id,
                target=target,
                request=request_data,
            )
            finished = await simulation.finish_simulation(conn, simulation_id, result=result)
            assert finished is not None
            row = finished
        else:
            await enqueue(
                conn,
                simulation.POLICY_SIMULATE,
                {"org_id": str(principal.org_id), "simulation_id": str(simulation_id)},
            )
            response.status_code = 202
    return SimulationView.model_validate(row)


@router.get("/{policy_id}/simulations/{simulation_id}", response_model=SimulationView)
async def get_policy_simulation(
    policy_id: str,
    simulation_id: uuid.UUID,
    request: Request,
    principal: ReadDep,
) -> SimulationView:
    settings = _settings(request)
    async with tenant_connection(settings, org_id=principal.org_id) as conn:
        await service.load_visible_policy(
            conn, principal.org_id, policy_id, project_scope=principal.project_id
        )
        row = await simulation.get_simulation(conn, principal.org_id, policy_id, simulation_id)
    if row is None:
        raise NotFound("Simulation not found")
    return SimulationView.model_validate(row)


@router.get("/{policy_id}", response_model=PolicyDetail)
async def get_policy(policy_id: str, request: Request, principal: ReadDep) -> PolicyDetail:
    async with tenant_connection(_settings(request), org_id=principal.org_id) as conn:
        detail = await service.get_policy_detail(
            conn, principal.org_id, policy_id, project_scope=principal.project_id
        )
    return PolicyDetail.model_validate(detail)


@router.patch("/{policy_id}", response_model=PolicyDetail)
async def update_policy(
    policy_id: str,
    payload: PolicyUpdateRequest,
    request: Request,
    principal: PolicyAuthorDep,
) -> PolicyDetail:
    async with tenant_connection(_settings(request), org_id=principal.org_id) as conn:
        detail = await service.update_policy(conn, principal, policy_id, payload)
    return PolicyDetail.model_validate(detail)


@router.post("/{policy_id}/versions", status_code=201, response_model=PolicyDetail)
async def create_version(
    policy_id: str,
    payload: PolicyVersionRequest,
    request: Request,
    principal: PolicyAuthorDep,
) -> PolicyDetail:
    async with tenant_connection(_settings(request), org_id=principal.org_id) as conn:
        detail = await service.create_policy_version(conn, principal, policy_id, payload)
    return PolicyDetail.model_validate(detail)


@router.post("/{policy_id}/activate", response_model=PolicyDetail)
async def activate_version(
    policy_id: str,
    request: Request,
    principal: PolicyActivateDep,
    payload: PolicyActivateRequest | None = Body(default=None),
) -> PolicyDetail:
    version = payload.version if payload is not None else None
    async with tenant_connection(_settings(request), org_id=principal.org_id) as conn:
        detail = await service.activate_policy_version(
            conn, _settings(request), principal, policy_id, version
        )
    _cache(request).invalidate(principal.org_id)
    return PolicyDetail.model_validate(detail)


@router.post("/{policy_id}/retire", response_model=PolicyDetail)
async def retire_version(
    policy_id: str,
    request: Request,
    principal: PolicyActivateDep,
    payload: PolicyRetireRequest | None = Body(default=None),
) -> PolicyDetail:
    version = payload.version if payload is not None else None
    async with tenant_connection(_settings(request), org_id=principal.org_id) as conn:
        detail = await service.retire_policy_version(conn, principal, policy_id, version)
    _cache(request).invalidate(principal.org_id)
    return PolicyDetail.model_validate(detail)


@router.post("/{policy_id}/rollback", response_model=PolicyDetail)
async def rollback_policy(
    policy_id: str,
    payload: PolicyRollbackRequest,
    request: Request,
    principal: PolicyActivateDep,
) -> PolicyDetail:
    async with tenant_connection(_settings(request), org_id=principal.org_id) as conn:
        detail = await service.rollback_policy(
            conn, _settings(request), principal, policy_id, payload.version
        )
    _cache(request).invalidate(principal.org_id)
    return PolicyDetail.model_validate(detail)
