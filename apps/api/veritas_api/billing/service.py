"""Usage metering and plan-limit enforcement (DESIGN §9.10).

Meters are monthly rows per organization and metric. Ingest updates the event and
storage meters inside the ledger transaction, so an acknowledged batch is always
metered and a rolled-back one never is; the idempotency replay path returns before
metering. The hard cap is enforced with a conditional atomic update: when the batch
would exceed the plan limit the update matches no row and the whole ingest
transaction rolls back with ``402 plan_limit_exceeded`` instead of dropping data.
"""

from __future__ import annotations

import math
import uuid
from datetime import datetime
from typing import Any

from ..db import DbConnection, execute, fetchall, fetchone
from ..errors import PlanLimitExceeded
from ..log import get_logger
from .plans import (
    METRIC_LABELS,
    METRIC_LIMITS,
    PLANS,
    SOFT_CAP_RATIO,
    effective_limits,
    plan_for,
)
from .schemas import PlanResponse, PlanSummary, UsageMetric, UsageResponse

log = get_logger("usage")

EVENTS_METRIC = "events_ingested"
EXPLANATIONS_METRIC = "explanations_generated"
STORAGE_METRIC = "storage_bytes"


async def org_plan(conn: DbConnection, org_id: uuid.UUID) -> tuple[str, dict[str, Any]]:
    row = await fetchone(conn, "SELECT plan, settings FROM orgs WHERE id = %s", (org_id,))
    assert row is not None
    return str(row["plan"]), row["settings"] or {}


async def current_period(conn: DbConnection) -> tuple[datetime, datetime]:
    row = await fetchone(
        conn,
        """
        SELECT date_trunc('month', now()) AS start,
               date_trunc('month', now()) + interval '1 month' AS finish
        """,
    )
    assert row is not None
    return row["start"], row["finish"]


async def period_metrics(conn: DbConnection, org_id: uuid.UUID) -> dict[str, int]:
    rows = await fetchall(
        conn,
        """
        SELECT metric, quantity FROM usage_meters
        WHERE org_id = %s AND period_start = date_trunc('month', now())
        """,
        (org_id,),
    )
    return {str(row["metric"]): int(row["quantity"]) for row in rows}


async def seat_count(conn: DbConnection, org_id: uuid.UUID) -> int:
    row = await fetchone(
        conn, "SELECT count(*) AS count FROM org_memberships WHERE org_id = %s", (org_id,)
    )
    assert row is not None
    return int(row["count"])


def _soft_cap(limit: int | None) -> int | None:
    return math.ceil(limit * SOFT_CAP_RATIO) if limit is not None else None


async def record_ingest_usage(conn: DbConnection, org_id: uuid.UUID, events: int) -> str | None:
    """Meter ingested events and enforce the monthly hard cap atomically.

    Raises :class:`PlanLimitExceeded` (402) when the batch would exceed the plan;
    the caller's transaction then rolls back without acknowledging anything.
    Returns a soft-cap warning string when usage crosses the 80% threshold.
    """
    if events <= 0:
        return None
    plan_key, settings = await org_plan(conn, org_id)
    limit = effective_limits(plan_key, settings).events_per_month
    await execute(
        conn,
        """
        INSERT INTO usage_meters (org_id, period_start, metric, quantity)
        VALUES (%s, date_trunc('month', now()), %s, 0)
        ON CONFLICT (org_id, period_start, metric) DO NOTHING
        """,
        (org_id, EVENTS_METRIC),
    )
    updated = await fetchone(
        conn,
        """
        UPDATE usage_meters
        SET quantity = quantity + %s, updated_at = now()
        WHERE org_id = %s AND period_start = date_trunc('month', now()) AND metric = %s
          AND (%s::bigint IS NULL OR quantity + %s <= %s)
        RETURNING quantity
        """,
        (events, org_id, EVENTS_METRIC, limit, events, limit),
    )
    if updated is None:
        raise PlanLimitExceeded(
            f"monthly ledger event limit reached for the {plan_for(plan_key).name} plan; "
            "upgrade the plan or wait for the next period"
        )
    quantity = int(updated["quantity"])
    soft = _soft_cap(limit)
    if soft is not None and quantity >= soft:
        log.warning(
            "usage soft cap reached",
            extra={
                "event": "usage_soft_cap",
                "metric": EVENTS_METRIC,
                "quantity": quantity,
                "limit": limit,
            },
        )
        return f"{EVENTS_METRIC} at {quantity} of {limit} this period"
    return None


async def record_storage_usage(conn: DbConnection, org_id: uuid.UUID, size: int) -> None:
    if size <= 0:
        return
    await execute(
        conn,
        """
        INSERT INTO usage_meters (org_id, period_start, metric, quantity)
        VALUES (%s, date_trunc('month', now()), %s, %s)
        ON CONFLICT (org_id, period_start, metric) DO UPDATE SET
            quantity = usage_meters.quantity + EXCLUDED.quantity,
            updated_at = now()
        """,
        (org_id, STORAGE_METRIC, size),
    )


async def record_explanation_usage(conn: DbConnection, org_id: uuid.UUID) -> None:
    await execute(
        conn,
        """
        INSERT INTO usage_meters (org_id, period_start, metric, quantity)
        VALUES (%s, date_trunc('month', now()), %s, 1)
        ON CONFLICT (org_id, period_start, metric) DO UPDATE SET
            quantity = usage_meters.quantity + 1,
            updated_at = now()
        """,
        (org_id, EXPLANATIONS_METRIC),
    )


async def usage_snapshot(conn: DbConnection, org_id: uuid.UUID) -> UsageResponse:
    plan_key, settings = await org_plan(conn, org_id)
    limits = effective_limits(plan_key, settings)
    period_start, period_end = await current_period(conn)
    meters = await period_metrics(conn, org_id)
    meters["seats"] = await seat_count(conn, org_id)

    metrics: list[UsageMetric] = []
    warnings: list[str] = []
    for metric, label in METRIC_LABELS.items():
        quantity = meters.get(metric, 0)
        limit = getattr(limits, METRIC_LIMITS[metric])
        soft = _soft_cap(limit)
        if limit is None:
            state, percent = "unlimited", None
        else:
            percent = round(quantity * 100 / limit, 1) if limit else 0.0
            state = (
                "exceeded"
                if quantity >= limit
                else "warning"
                if soft is not None and quantity >= soft
                else "ok"
            )
        if state in ("warning", "exceeded"):
            warnings.append(f"{label}: {quantity} of {limit} used this period")
        metrics.append(
            UsageMetric(
                metric=metric,
                label=label,
                quantity=quantity,
                limit=limit,
                soft_cap=soft,
                percent=percent,
                state=state,  # type: ignore[arg-type]
            )
        )
    return UsageResponse(
        org_id=org_id,
        plan=plan_key,
        plan_name=plan_for(plan_key).name,
        period_start=period_start,
        period_end=period_end,
        metrics=metrics,
        warnings=warnings,
    )


async def plan_snapshot(conn: DbConnection, org_id: uuid.UUID) -> PlanResponse:
    plan_key, _settings = await org_plan(conn, org_id)
    return PlanResponse(
        plan=plan_key,
        plan_name=plan_for(plan_key).name,
        soft_cap_ratio=SOFT_CAP_RATIO,
        plans=[
            PlanSummary(
                key=plan.key,
                name=plan.name,
                description=plan.description,
                current=plan.key == plan_key,
                limits=plan.limits.as_dict(),
            )
            for plan in PLANS.values()
        ],
    )


__all__ = [
    "EVENTS_METRIC",
    "EXPLANATIONS_METRIC",
    "STORAGE_METRIC",
    "org_plan",
    "period_metrics",
    "plan_snapshot",
    "record_explanation_usage",
    "record_ingest_usage",
    "record_storage_usage",
    "seat_count",
    "usage_snapshot",
]
