"""Decision read API: list, detail and trace."""

from __future__ import annotations

import uuid
from datetime import datetime

from fastapi import APIRouter, Query, Request

from ..db import pooled_tenant
from ..errors import NotFound
from ..identity.dependencies import ReadDep, scoped_project_id
from ..ledger.schemas import (
    DecisionDetail,
    DecisionEvidenceItem,
    DecisionList,
    DecisionSummary,
    DecisionTrace,
    LedgerEventSummary,
    TraceSpan,
)
from ..pagination import decode_cursor, encode_cursor
from ..settings import Settings
from . import queries

router = APIRouter(prefix="/v1/decisions", tags=["decisions"])


def _settings(request: Request) -> Settings:
    settings: Settings = request.app.state.settings
    return settings


@router.get("", response_model=DecisionList)
async def list_decisions(
    request: Request,
    principal: ReadDep,
    limit: int = Query(default=50, ge=1, le=200),
    cursor: str | None = None,
    project_id: uuid.UUID | None = None,
    agent_id: uuid.UUID | None = None,
    status: str | None = None,
    risk: str | None = None,
    outcome: str | None = None,
    decision_type: str | None = None,
    trace_id: str | None = None,
) -> DecisionList:
    decoded = decode_cursor(cursor, 2)
    after = (
        (datetime.fromisoformat(str(decoded[0])), uuid.UUID(str(decoded[1])))
        if decoded is not None
        else None
    )
    async with pooled_tenant(
        _settings(request), request.app.state.db_pool, org_id=principal.org_id
    ) as conn:
        rows = await queries.list_decisions(
            conn,
            principal.org_id,
            limit=limit + 1,
            after=after,
            project_id=scoped_project_id(principal, project_id),
            agent_id=agent_id,
            status=status,
            risk=risk,
            outcome=outcome,
            decision_type=decision_type,
            trace_id=trace_id,
        )
    items = rows[:limit]
    next_cursor = (
        encode_cursor([items[-1]["occurred_at"].isoformat(), str(items[-1]["id"])])
        if len(rows) > limit
        else None
    )
    return DecisionList(
        items=[DecisionSummary.model_validate(row) for row in items], next_cursor=next_cursor
    )


@router.get("/{decision_id}", response_model=DecisionDetail)
async def get_decision(decision_id: str, request: Request, principal: ReadDep) -> DecisionDetail:
    async with pooled_tenant(
        _settings(request), request.app.state.db_pool, org_id=principal.org_id
    ) as conn:
        row = await queries.get_decision(conn, principal.org_id, decision_id)
        evidence = (
            await queries.get_decision_evidence(conn, principal.org_id, decision_id)
            if row is not None
            else []
        )
    if row is None:
        raise NotFound("Decision not found")
    if principal.project_id is not None and row["project_id"] != principal.project_id:
        raise NotFound("Decision not found")
    data = dict(row)
    subject_hash = data.pop("subject_ref_hash")
    data["subject_ref_hash"] = subject_hash.hex() if subject_hash is not None else None
    return DecisionDetail(
        **data,
        evidence=[
            DecisionEvidenceItem.model_validate(
                {
                    **item,
                    "content_hash": (
                        item["content_hash"].hex() if item["content_hash"] is not None else None
                    ),
                }
            )
            for item in evidence
        ],
    )


@router.get("/{decision_id}/trace", response_model=DecisionTrace)
async def get_decision_trace(
    decision_id: str, request: Request, principal: ReadDep
) -> DecisionTrace:
    async with pooled_tenant(
        _settings(request), request.app.state.db_pool, org_id=principal.org_id
    ) as conn:
        decision = await queries.get_decision(conn, principal.org_id, decision_id)
        if decision is None or (
            principal.project_id is not None and decision["project_id"] != principal.project_id
        ):
            raise NotFound("Decision not found")
        trace_id = decision["trace_id"]
        if not trace_id:
            raise NotFound("This decision has no trace")
        trace = await queries.get_trace(conn, principal.org_id, trace_id)
        spans = await queries.get_spans(conn, principal.org_id, trace_id)
        events = await queries.get_trace_events(conn, principal.org_id, trace_id)
    if trace is None:
        raise NotFound("Trace not found")
    return DecisionTrace(
        **trace,
        spans=[TraceSpan.model_validate(span) for span in spans],
        events=[LedgerEventSummary.model_validate(event) for event in events],
    )
