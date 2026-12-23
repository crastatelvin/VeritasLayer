"""SSE live tail route (``GET /v1/stream``)."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Header, Query, Request
from fastapi.responses import StreamingResponse

from ..identity.dependencies import ReadDep, scoped_project_id
from ..settings import Settings
from .service import event_stream

router = APIRouter(prefix="/v1/stream", tags=["stream"])


@router.get("")
async def live_tail(
    request: Request,
    principal: ReadDep,
    project_id: uuid.UUID | None = None,
    after: int = Query(default=0, ge=0),
    last_event_id: str | None = Header(default=None, alias="Last-Event-ID"),
) -> StreamingResponse:
    """SSE stream of redacted ledger events; reconnect with ``Last-Event-ID``."""
    settings: Settings = request.app.state.settings
    cursor = after
    if last_event_id is not None and last_event_id.strip().isdigit():
        cursor = max(cursor, int(last_event_id.strip()))
    return StreamingResponse(
        event_stream(
            settings,
            org_id=principal.org_id,
            project_id=scoped_project_id(principal, project_id),
            after=cursor,
        ),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )
