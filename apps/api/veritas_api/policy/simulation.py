"""Bounded policy dry-runs against historical decisions.

A simulation evaluates the current active policy set and a candidate set (the
target version replacing the active version of the same policy) over stored
decision contexts. It reports the action distribution, changed decisions and
samples, and never writes ledger events: the dry-run is the safety gate before
activation, not an audited evaluation. Ranges above
``policy_simulation_inline_max`` run as ``policy.simulate`` worker jobs and are
polled through ``GET /v1/policies/{id}/simulations/{simulation_id}``.

Historical contexts are reconstructed from the redacted decision projection:
agent identity/risk, decision type/outcome/attributes, environment and nothing
else. Policies therefore see exactly the non-PII fields they see on the hot
path, and a simulation of the active version reproduces live evaluation.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, cast

from psycopg.types.json import Jsonb

from ..db import DbConnection, DbRow, execute, fetchall, fetchone
from ..log import get_logger
from ..settings import Settings
from .cache import fetch_active_policy_rows
from .engine import (
    AgentContext,
    DecisionContext,
    EvaluationContext,
    PolicyEngine,
)
from .spec import PolicyActionName, PolicySpec, RiskClass

POLICY_SIMULATE = "policy.simulate"

__all__ = [
    "POLICY_SIMULATE",
    "context_from_decision",
    "count_simulation_decisions",
    "create_simulation",
    "finish_simulation",
    "get_simulation",
    "policy_simulation_handler",
    "run_simulation",
]

_log = get_logger("policy.simulation")

_ACTIONS: tuple[PolicyActionName, ...] = ("allow", "deny", "require_approval", "redact")
_RISK_CLASSES = frozenset({"minimal", "limited", "high", "unacceptable", "standard"})


def _distribution() -> dict[str, int]:
    return {action: 0 for action in _ACTIONS}


# ---------------------------------------------------------------------------
# Historical context reconstruction
# ---------------------------------------------------------------------------


def context_from_decision(row: DbRow) -> EvaluationContext:
    """Rebuild the policy context a stored decision would have been evaluated with.

    Only projection fields are used: agent name/version/risk class, decision
    type/outcome/attributes, and the environment name. The decision projection
    stores already-redacted attributes, so no raw PII enters the simulation.
    """
    attributes = row.get("attributes")
    if not isinstance(attributes, dict):
        attributes = {}
    amount = attributes.get("amount_usd")
    if isinstance(amount, bool) or not isinstance(amount, int | float) or amount < 0:
        amount_usd: float | None = None
    else:
        amount_usd = float(amount)
    risk = row.get("agent_risk_class")
    risk_class: RiskClass | None = (
        cast(RiskClass, risk) if isinstance(risk, str) and risk in _RISK_CLASSES else None
    )
    return EvaluationContext(
        agent=AgentContext(
            name=str(row.get("agent_name") or "unknown"),
            version=row.get("agent_version"),
            risk_class=risk_class,
        ),
        decision=DecisionContext(
            type=str(row["decision_type"]),
            outcome=row.get("outcome"),
            amount_usd=amount_usd,
            attributes=attributes,
        ),
        environment=str(row.get("environment_name") or "production"),
    )


def _decision_filters(
    org_id: uuid.UUID,
    *,
    project_id: uuid.UUID | None,
    since: datetime | None,
    until: datetime | None,
) -> tuple[str, tuple[object, ...]]:
    return (
        """
        WHERE d.org_id = %s
          AND (%s::uuid IS NULL OR d.project_id = %s::uuid)
          AND (%s::timestamptz IS NULL OR d.occurred_at >= %s::timestamptz)
          AND (%s::timestamptz IS NULL OR d.occurred_at <= %s::timestamptz)
        """,
        (org_id, project_id, project_id, since, since, until, until),
    )


async def count_simulation_decisions(
    conn: DbConnection,
    org_id: uuid.UUID,
    *,
    project_id: uuid.UUID | None,
    since: datetime | None,
    until: datetime | None,
) -> int:
    where, params = _decision_filters(org_id, project_id=project_id, since=since, until=until)
    row = await fetchone(
        conn,
        f"SELECT count(*) AS n FROM decisions d {where}",  # noqa: S608 - where is static SQL
        params,
    )
    return int(row["n"]) if row is not None else 0


async def _decision_rows(
    conn: DbConnection,
    org_id: uuid.UUID,
    *,
    project_id: uuid.UUID | None,
    since: datetime | None,
    until: datetime | None,
    limit: int,
) -> list[DbRow]:
    where, params = _decision_filters(org_id, project_id=project_id, since=since, until=until)
    return await fetchall(
        conn,
        f"""
        SELECT d.decision_id, d.decision_type, d.outcome, d.attributes, d.occurred_at,
               a.name AS agent_name, a.version AS agent_version,
               a.risk_class AS agent_risk_class,
               e.name AS environment_name
        FROM decisions d
        LEFT JOIN agents a ON a.id = d.agent_id AND a.org_id = d.org_id
        LEFT JOIN environments e ON e.id = d.environment_id AND e.org_id = d.org_id
        {where}
        ORDER BY d.occurred_at, d.id
        LIMIT %s
        """,  # noqa: S608 - where is static SQL
        (*params, limit),
    )


# ---------------------------------------------------------------------------
# Evaluation
# ---------------------------------------------------------------------------


def _compare(
    baseline: PolicyEngine,
    candidate: PolicyEngine,
    context: EvaluationContext,
    decision_id: str | None,
) -> dict[str, Any]:
    before = baseline.evaluate(context)
    after = candidate.evaluate(context)
    return {
        "decision_id": decision_id,
        "before": before.action,
        "after": after.action,
        "before_policies": list(before.matched_policy_ids),
        "after_policies": list(after.matched_policy_ids),
        "after_results": [outcome.to_dict() for outcome in after.results],
        "changed": before.action != after.action,
    }


async def run_simulation(
    conn: DbConnection,
    settings: Settings,
    *,
    org_id: uuid.UUID,
    policy_id: str,
    target: DbRow,
    request: dict[str, Any],
) -> dict[str, Any]:
    """Evaluate the target version against the requested decisions or context."""
    project_id = uuid.UUID(str(request["project_id"])) if request.get("project_id") else None
    since = datetime.fromisoformat(str(request["since"])) if request.get("since") else None
    until = datetime.fromisoformat(str(request["until"])) if request.get("until") else None
    limit = int(request.get("limit") or settings.policy_simulation_max_decisions)
    sample_limit = settings.policy_simulation_sample_limit
    target_spec = PolicySpec.model_validate(target["spec"])

    active_rows = await fetch_active_policy_rows(conn, org_id, project_id)
    baseline_specs = [PolicySpec.model_validate(row["spec"]) for row in active_rows]
    candidate_specs = [target_spec, *(spec for spec in baseline_specs if spec.id != policy_id)]
    baseline = PolicyEngine(baseline_specs)
    candidate = PolicyEngine(candidate_specs)

    distribution = {"baseline": _distribution(), "candidate": _distribution()}
    changed: list[dict[str, Any]] = []
    samples: list[dict[str, Any]] = []
    changed_total = 0
    decisions = 0
    truncated = False

    context_data = request.get("context")
    if context_data is not None:
        comparison = _compare(
            baseline, candidate, EvaluationContext.model_validate(context_data), None
        )
        decisions = 1
        distribution["baseline"][comparison["before"]] += 1
        distribution["candidate"][comparison["after"]] += 1
        if comparison["changed"]:
            changed_total = 1
            changed.append(comparison)
        samples.append(comparison)
    else:
        rows = await _decision_rows(
            conn,
            org_id,
            project_id=project_id,
            since=since,
            until=until,
            limit=limit + 1,
        )
        truncated = len(rows) > limit
        for row in rows[:limit]:
            context = context_from_decision(row)
            comparison = _compare(baseline, candidate, context, str(row["decision_id"]))
            decisions += 1
            distribution["baseline"][comparison["before"]] += 1
            distribution["candidate"][comparison["after"]] += 1
            if comparison["changed"]:
                changed_total += 1
                if len(changed) < sample_limit:
                    changed.append(comparison)
            if len(samples) < sample_limit:
                samples.append(comparison)

    return {
        "policy_id": policy_id,
        "version": int(target["version"]),
        "project_id": str(project_id) if project_id is not None else None,
        "since": since.isoformat() if since is not None else None,
        "until": until.isoformat() if until is not None else None,
        "decisions": decisions,
        "truncated": truncated,
        "action_distribution": distribution,
        "changed": changed_total,
        "changed_decisions": changed,
        "samples": samples,
    }


# ---------------------------------------------------------------------------
# Persistence and worker job
# ---------------------------------------------------------------------------


async def create_simulation(
    conn: DbConnection,
    *,
    org_id: uuid.UUID,
    policy_id: str,
    version: int,
    project_id: uuid.UUID | None,
    request: dict[str, Any],
    created_by: uuid.UUID | None,
    status: str,
) -> DbRow:
    row = await fetchone(
        conn,
        """
        INSERT INTO policy_simulations (
            org_id, policy_id, version, project_id, status, request, created_by
        ) VALUES (%s, %s, %s, %s, %s, %s, %s)
        RETURNING id, org_id, policy_id, version, project_id, status, result, error,
                  created_at, completed_at
        """,
        (org_id, policy_id, version, project_id, status, Jsonb(request), created_by),
    )
    assert row is not None
    return row


async def finish_simulation(
    conn: DbConnection,
    simulation_id: uuid.UUID,
    *,
    result: dict[str, Any] | None,
    error: str | None = None,
) -> DbRow | None:
    return await fetchone(
        conn,
        """
        UPDATE policy_simulations
        SET status = %s, result = %s, error = %s, completed_at = now()
        WHERE id = %s
        RETURNING id, org_id, policy_id, version, project_id, status, result, error,
                  created_at, completed_at
        """,
        (
            "failed" if error is not None else "completed",
            Jsonb(result) if result is not None else None,
            error,
            simulation_id,
        ),
    )


async def get_simulation(
    conn: DbConnection, org_id: uuid.UUID, policy_id: str, simulation_id: uuid.UUID
) -> DbRow | None:
    return await fetchone(
        conn,
        """
        SELECT id, org_id, policy_id, version, project_id, status, result, error,
               created_at, completed_at
        FROM policy_simulations
        WHERE org_id = %s AND policy_id = %s AND id = %s
        """,
        (org_id, policy_id, simulation_id),
    )


async def policy_simulation_handler(payload: dict[str, Any], *, settings: Settings) -> None:
    """Worker entry point for ``policy.simulate`` jobs."""
    from ..db import tenant_connection

    org_id = uuid.UUID(payload["org_id"])
    simulation_id = uuid.UUID(payload["simulation_id"])
    async with tenant_connection(settings, org_id=org_id) as conn:
        row = await fetchone(
            conn,
            """
            SELECT * FROM policy_simulations
            WHERE org_id = %s AND id = %s
            FOR UPDATE
            """,
            (org_id, simulation_id),
        )
        if row is None or row["status"] == "completed":
            return
        await execute(
            conn,
            "UPDATE policy_simulations SET status = 'running' WHERE id = %s",
            (simulation_id,),
        )
        await conn.commit()
        target = await fetchone(
            conn,
            """
            SELECT * FROM policy_versions
            WHERE org_id = %s AND policy_id = %s AND version = %s
            """,
            (org_id, row["policy_id"], row["version"]),
        )
        if target is None:
            await finish_simulation(conn, simulation_id, result=None, error="policy version gone")
            return
        try:
            result = await run_simulation(
                conn,
                settings,
                org_id=org_id,
                policy_id=str(row["policy_id"]),
                target=target,
                request=dict(row["request"]),
            )
        except Exception as exc:
            await conn.rollback()
            await finish_simulation(
                conn, simulation_id, result=None, error=f"{type(exc).__name__}: {exc}"
            )
            _log.warning("policy simulation failed", extra={"event": "policy_simulation_failed"})
            return
        await finish_simulation(conn, simulation_id, result=result)
