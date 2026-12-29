"""Ledger search API (``GET /v1/search``)."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Query, Request

from ..db import pooled_tenant
from ..errors import ValidationFailed
from ..identity.dependencies import ReadDep, scoped_project_id
from ..pagination import decode_cursor, encode_cursor
from ..settings import Settings
from .schemas import SearchResultItem, SearchResultList
from .service import search

router = APIRouter(prefix="/v1/search", tags=["search"])


@router.get("", response_model=SearchResultList)
async def search_ledger(
    request: Request,
    principal: ReadDep,
    q: str = Query(min_length=1, max_length=500),
    project_id: uuid.UUID | None = None,
    kind: Literal["decision", "trace", "agent"] | None = None,
    from_time: datetime | None = None,
    to_time: datetime | None = None,
    limit: int = Query(default=50, ge=1, le=200),
    cursor: str | None = None,
) -> SearchResultList:
    """Search redacted decision/trace/agent text. Payloads are never searchable."""
    for value in (from_time, to_time):
        if value is not None and value.tzinfo is None:
            raise ValidationFailed("timestamps must include a timezone")
    decoded = decode_cursor(cursor, 3)
    after = (
        (datetime.fromisoformat(str(decoded[0])), str(decoded[1]), str(decoded[2]))
        if decoded is not None
        else None
    )
    settings: Settings = request.app.state.settings
    async with pooled_tenant(settings, request.app.state.db_pool, org_id=principal.org_id) as conn:
        rows = await search(
            conn,
            principal.org_id,
            query=q,
            kind=kind,
            project_id=scoped_project_id(principal, project_id),
            from_time=from_time,
            to_time=to_time,
            limit=limit + 1,
            after=after,
        )
    items = rows[:limit]
    next_cursor = (
        encode_cursor([items[-1]["occurred_at"].isoformat(), items[-1]["kind"], items[-1]["id"]])
        if len(rows) > limit
        else None
    )
    return SearchResultList(
        query=q,
        items=[SearchResultItem.model_validate(item) for item in items],
        next_cursor=next_cursor,
    )
