"""Internal plan definitions and limits (DESIGN §9.10).

No payment provider is wired in this milestone: plans are an internal catalog on
``orgs.plan`` with optional per-org overrides in ``orgs.settings.usage_overrides``
for sales-assisted or test configurations. ``None`` means unlimited.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

DEFAULT_PLAN = "free"
SOFT_CAP_RATIO = 0.8

_LIMIT_FIELDS = (
    "events_per_month",
    "explanations_per_month",
    "storage_bytes",
    "seats",
)


@dataclass(frozen=True)
class PlanLimits:
    events_per_month: int | None = None
    explanations_per_month: int | None = None
    storage_bytes: int | None = None
    seats: int | None = None

    def as_dict(self) -> dict[str, int | None]:
        return {field: getattr(self, field) for field in _LIMIT_FIELDS}


@dataclass(frozen=True)
class Plan:
    key: str
    name: str
    description: str
    limits: PlanLimits


PLANS: dict[str, Plan] = {
    "free": Plan(
        key="free",
        name="Free",
        description="Community defaults for evaluation and small deployments.",
        limits=PlanLimits(
            events_per_month=10_000,
            explanations_per_month=500,
            storage_bytes=1 * 1024**3,
            seats=3,
        ),
    ),
    "business": Plan(
        key="business",
        name="Business",
        description="Production governance for a single organization.",
        limits=PlanLimits(
            events_per_month=1_000_000,
            explanations_per_month=50_000,
            storage_bytes=500 * 1024**3,
            seats=50,
        ),
    ),
    "enterprise": Plan(
        key="enterprise",
        name="Enterprise",
        description="Contracted limits, SSO, custom compliance packs and support.",
        limits=PlanLimits(),
    ),
}

METRIC_LIMITS: dict[str, str] = {
    "events_ingested": "events_per_month",
    "explanations_generated": "explanations_per_month",
    "storage_bytes": "storage_bytes",
    "seats": "seats",
}

METRIC_LABELS: dict[str, str] = {
    "events_ingested": "Ledger events ingested",
    "explanations_generated": "Explanations generated",
    "storage_bytes": "Stored ciphertext bytes",
    "seats": "Seats (organization members)",
}


def plan_for(key: str | None) -> Plan:
    return PLANS.get(key or DEFAULT_PLAN, PLANS[DEFAULT_PLAN])


def _valid_limit(value: Any) -> int | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        return None
    return value


def effective_limits(plan_key: str | None, org_settings: dict[str, Any] | None) -> PlanLimits:
    """Apply per-org overrides from ``orgs.settings.usage_overrides`` over the plan."""
    base = plan_for(plan_key).limits
    overrides = (org_settings or {}).get("usage_overrides")
    if not isinstance(overrides, dict):
        return base
    values: dict[str, int | None] = {}
    for field in _LIMIT_FIELDS:
        if field in overrides:
            values[field] = _valid_limit(overrides[field])
        else:
            values[field] = getattr(base, field)
    return PlanLimits(**values)


__all__ = [
    "DEFAULT_PLAN",
    "METRIC_LABELS",
    "METRIC_LIMITS",
    "PLANS",
    "SOFT_CAP_RATIO",
    "Plan",
    "PlanLimits",
    "effective_limits",
    "plan_for",
]
