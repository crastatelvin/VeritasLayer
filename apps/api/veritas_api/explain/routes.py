"""Explanation HTTP routes (``/v1/decisions/{id}/explain``, ``/v1/explanations``)."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Request

from ..db import DbRow, tenant_connection
from ..identity.dependencies import ExplainDep, ReadDep
from ..services import get_key_provider, get_object_store
from ..settings import Settings
from .schemas import (
    ExplainRequest,
    ExplanationDetail,
    ExplanationList,
    ExplanationSummary,
)
from .service import generate_explanation, get_explanation, list_explanations

router = APIRouter(tags=["explain"])


def _settings(request: Request) -> Settings:
    settings: Settings = request.app.state.settings
    return settings


def _summary(row: DbRow) -> ExplanationSummary:
    return ExplanationSummary(
        id=row["id"],
        decision_id=row["decision_id"],
        generation_mode=row["generation_mode"],
        provider=row["provider"],
        model=row["model"],
        prompt_version=row["prompt_version"],
        schema_version=row["schema_version"],
        evidence_pack_hash=f"sha256:{row['evidence_pack_hash'].hex()}",
        artifact_hash=f"sha256:{row['artifact_hash'].hex()}",
        status=row["status"],
        created_at=row["created_at"],
    )


def _detail(row: DbRow) -> ExplanationDetail:
    return ExplanationDetail(
        **_summary(row).model_dump(), output=row["output"], verification=row["verification"]
    )


@router.post(
    "/v1/decisions/{decision_id}/explain", status_code=201, response_model=ExplanationDetail
)
async def explain_decision(
    decision_id: str, payload: ExplainRequest, request: Request, principal: ExplainDep
) -> ExplanationDetail:
    settings = _settings(request)
    actor = (
        {"type": "api_key", "id": str(principal.api_key_id)}
        if principal.kind == "api_key"
        else {"type": "user", "id": str(principal.user_id)}
    )
    async with tenant_connection(settings, org_id=principal.org_id) as conn:
        row = await generate_explanation(
            conn,
            settings,
            principal.org_id,
            decision_id,
            actor=actor,
            created_by=principal.user_id,
            object_store=get_object_store(request),
            key_provider=get_key_provider(request),
            force=payload.force,
        )
    return _detail(row)


@router.get("/v1/decisions/{decision_id}/explanations", response_model=ExplanationList)
async def explanations_for_decision(
    decision_id: str, request: Request, principal: ReadDep
) -> ExplanationList:
    async with tenant_connection(_settings(request), org_id=principal.org_id) as conn:
        rows = await list_explanations(conn, principal.org_id, decision_id)
    return ExplanationList(items=[_summary(row) for row in rows])


@router.get("/v1/explanations/{explanation_id}", response_model=ExplanationDetail)
async def explanation_detail(
    explanation_id: uuid.UUID, request: Request, principal: ReadDep
) -> ExplanationDetail:
    from ..errors import NotFound

    async with tenant_connection(_settings(request), org_id=principal.org_id) as conn:
        row = await get_explanation(conn, principal.org_id, explanation_id)
    if row is None:
        raise NotFound("Explanation not found")
    return _detail(row)
