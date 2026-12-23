"""Usage and plan API models."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel

MetricState = Literal["ok", "warning", "exceeded", "unlimited"]


class UsageMetric(BaseModel):
    metric: str
    label: str
    quantity: int
    limit: int | None
    soft_cap: int | None
    percent: float | None
    state: MetricState


class UsageResponse(BaseModel):
    org_id: uuid.UUID
    plan: str
    plan_name: str
    period_start: datetime
    period_end: datetime
    metrics: list[UsageMetric]
    warnings: list[str]


class PlanSummary(BaseModel):
    key: str
    name: str
    description: str
    current: bool
    limits: dict[str, int | None]


class PlanResponse(BaseModel):
    plan: str
    plan_name: str
    soft_cap_ratio: float
    plans: list[PlanSummary]
