"""Job handlers dispatched by the worker."""

from __future__ import annotations

import uuid
from functools import partial
from typing import Any

from ..approvals.service import (
    APPROVAL_REQUEST,
    APPROVAL_SLA,
    approval_request_handler,
    approval_sla_handler,
)
from ..data_lifecycle.retention import run_retention_expiry
from ..db import fetchall, tenant_connection
from ..explain.service import EXPLAIN_BUILD, explain_build
from ..export.service import EXPORT_BUILD, export_handler
from ..ledger.checkpoints import checkpoint_stream
from ..metrics import CHECKPOINT_AGE_SECONDS, CHECKPOINT_LAG_EVENTS, QUEUE_DEPTH
from ..policy.simulation import POLICY_SIMULATE, policy_simulation_handler
from ..services import build_key_provider, build_object_store
from ..settings import Settings
from ..storage import ObjectStore
from ..timeutil import utcnow
from ..webhooks.service import WEBHOOK_DELIVER, webhook_deliver_handler

CHECKPOINT_SCAN = "checkpoint.scan"
RETENTION_EXPIRE = "retention.expire"
_CANDIDATE_LIMIT = 100
_LAG_SAMPLE_LIMIT = 1000


async def _candidates(
    settings: Settings,
    *,
    max_age_seconds: int,
    min_events: int,
    limit: int = _CANDIDATE_LIMIT,
) -> list[dict[str, Any]]:
    async with tenant_connection(settings) as conn:
        return await fetchall(
            conn,
            "SELECT * FROM vl_checkpoint_candidates(%s, %s, %s)",
            (limit, max_age_seconds, min_events),
        )


async def _refresh_queue_depth(settings: Settings) -> None:
    async with tenant_connection(settings) as conn:
        rows = await fetchall(conn, "SELECT status, count(*) AS count FROM jobs GROUP BY status")
    for row in rows:
        QUEUE_DEPTH.labels(status=row["status"]).set(int(row["count"]))


async def checkpoint_scan(
    payload: dict[str, Any],
    *,
    settings: Settings,
    object_store: ObjectStore,
) -> None:
    """Checkpoint eligible streams and refresh checkpoint lag/age metrics."""
    candidates = await _candidates(
        settings,
        max_age_seconds=settings.checkpoint_interval_seconds,
        min_events=settings.checkpoint_max_events,
    )
    for candidate in candidates:
        await checkpoint_stream(
            settings, candidate["org_id"], candidate["stream_id"], object_store=object_store
        )

    await _refresh_queue_depth(settings)
    pending = await _candidates(settings, max_age_seconds=0, min_events=0, limit=_LAG_SAMPLE_LIMIT)
    CHECKPOINT_LAG_EVENTS.set(sum(row["head_seq"] - row["checkpointed_seq"] for row in pending))
    now = utcnow()
    ages = [
        (now - row["last_checkpoint_at"]).total_seconds()
        for row in pending
        if row["last_checkpoint_at"] is not None
    ]
    CHECKPOINT_AGE_SECONDS.set(max(ages) if ages else 0.0)


async def retention_expire(
    payload: dict[str, Any],
    *,
    settings: Settings,
    object_store: ObjectStore,
) -> None:
    """Expire due events and crypto-shred their per-event keys."""
    org_id = payload.get("org_id")
    await run_retention_expiry(
        settings,
        object_store,
        org_id=uuid.UUID(str(org_id)) if org_id else None,
    )


def default_handlers(settings: Settings) -> dict[str, Any]:
    object_store = build_object_store(settings)
    return {
        CHECKPOINT_SCAN: partial(checkpoint_scan, settings=settings, object_store=object_store),
        RETENTION_EXPIRE: partial(retention_expire, settings=settings, object_store=object_store),
        EXPORT_BUILD: partial(
            export_handler,
            settings=settings,
            object_store=object_store,
            key_provider=build_key_provider(settings),
        ),
        EXPLAIN_BUILD: partial(explain_build, settings=settings),
        POLICY_SIMULATE: partial(policy_simulation_handler, settings=settings),
        APPROVAL_REQUEST: partial(approval_request_handler, settings=settings),
        APPROVAL_SLA: partial(approval_sla_handler, settings=settings),
        WEBHOOK_DELIVER: partial(
            webhook_deliver_handler, settings=settings, key_provider=build_key_provider(settings)
        ),
    }
