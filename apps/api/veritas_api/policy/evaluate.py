"""Hot-path policy evaluation and ledger audit recording.

``POST /v1/policies/evaluate`` runs against the in-process cache of compiled
active policies and never touches the database to compute the result. After
evaluation it attempts to record ``policy.evaluated`` plus a
``policy_evaluations`` projection row in one transaction within the configured
small time budget. If the ledger/DB is unreachable or slow, the evaluation
result is still returned with ``audit_recorded=false`` and a critical metric is
incremented; the SDK can record the evaluation in its decision batch instead.

Per-policy runtime CEL errors are already resolved by the engine using each
policy's ``fail_mode`` (closed denies, open allows) and are reported in the
outcome list; ledger failure never changes the computed action.
"""

from __future__ import annotations

import asyncio
import contextlib
import time
import uuid
from dataclasses import dataclass
from typing import Any

from psycopg.types.json import Jsonb

from veritas_verify.canonical import canonicalize, sha256_bytes
from veritas_verify.events import GENESIS_HASH

from ..approvals.service import APPROVAL_REQUEST
from ..db import DbConnection, advisory_lock, execute, fetchone
from ..errors import NotFound, ProviderUnavailable
from ..identity.dependencies import Principal, principal_creator_id
from ..ids import new_id
from ..jobs.queue import enqueue
from ..ledger.access import build_inline_event
from ..log import get_logger
from ..metrics import (
    POLICY_EVALUATION_AUDIT_FAILURES_TOTAL,
    POLICY_EVALUATION_DURATION_SECONDS,
    POLICY_EVALUATIONS_TOTAL,
)
from ..settings import Settings
from .cache import PolicyCache
from .engine import EvaluationContext
from .spec import PolicyActionName, PolicySpec, RequireApprovalAction

__all__ = ["EvaluationOutcome", "evaluate_context"]

_log = get_logger("policy.evaluate")


@dataclass(frozen=True)
class EvaluationOutcome:
    """The public result of one hot-path evaluation call."""

    evaluation_id: str
    action: PolicyActionName
    results: list[dict[str, Any]]
    audit_recorded: bool
    elapsed_ms: float

    def to_dict(self) -> dict[str, Any]:
        return {
            "evaluation_id": self.evaluation_id,
            "action": self.action,
            "results": self.results,
            "audit_recorded": self.audit_recorded,
            "elapsed_ms": self.elapsed_ms,
        }


def _actor(principal: Principal) -> dict[str, str]:
    if principal.kind == "api_key":
        return {"type": "api_key", "id": str(principal.api_key_id)}
    return {"type": "user", "id": str(principal.user_id)}


async def _record_evaluation(
    conn: DbConnection,
    settings: Settings,
    *,
    org_id: uuid.UUID,
    project_id: uuid.UUID | None,
    decision_id: str | None,
    evaluation_id: str,
    action: PolicyActionName,
    payload_inline: dict[str, Any],
    actor: dict[str, str],
    version_ids: dict[str, uuid.UUID],
    specs: dict[str, PolicySpec],
    requester_id: uuid.UUID | None,
    latency_ms: float,
) -> str:
    """Append the governance event and evaluation projection atomically.

    Runs on the request-scoped tenant connection (already scoped to ``org_id``)
    and bounds the ledger transaction + commit by
    ``settings.policy_eval_ledger_budget_ms``. On timeout or error the
    transaction rolls back and the caller returns the computed action with
    ``audit_recorded=false``.
    """
    budget = max(float(settings.policy_eval_ledger_budget_ms), 0.1) / 1000.0
    try:
        async with asyncio.timeout(budget):
            await advisory_lock(conn, f"{org_id}:governance")
            head = await fetchone(
                conn,
                """
                SELECT h.seq AS head_seq, h.event_hash AS head_hash,
                       p.id AS default_project_id
                FROM (SELECT 1) AS one
                LEFT JOIN LATERAL (
                    SELECT seq, event_hash FROM ledger_events
                    WHERE org_id = %s AND stream_id = 'governance'
                    ORDER BY seq DESC LIMIT 1
                ) h ON true
                LEFT JOIN LATERAL (
                    SELECT id FROM projects
                    WHERE org_id = %s
                    ORDER BY created_at, id LIMIT 1
                ) p ON true
                """,
                (org_id, org_id),
            )
            assert head is not None
            seq = int(head["head_seq"]) + 1 if head["head_seq"] is not None else 1
            prev_hash: bytes = head["head_hash"] if head["head_hash"] is not None else GENESIS_HASH
            ledger_project_id = project_id or head["default_project_id"]
            if ledger_project_id is None:
                raise NotFound("Project not found")
            event_id, now, envelope, event_hash = build_inline_event(
                org_id=org_id,
                project_id=ledger_project_id,
                stream_id="governance",
                event_type="policy.evaluated",
                actor=actor,
                payload_inline=payload_inline,
                seq=seq,
                prev_hash=prev_hash,
            )
            version_id = next(iter(version_ids.values())) if len(version_ids) == 1 else None
            results = payload_inline["results"]
            matched_ids = [item["policy_id"] for item in results if item.get("matched")]
            await execute(
                conn,
                """
                WITH event AS (
                    INSERT INTO ledger_events (
                        org_id, project_id, stream_id, seq, event_id, event_type,
                        occurred_at, received_at, prev_hash, event_hash,
                        plaintext_hash, envelope, actor
                    ) VALUES (%s, %s, 'governance', %s, %s, 'policy.evaluated',
                              %s, %s, %s, %s, %s, %s, %s)
                    RETURNING event_id
                )
                INSERT INTO policy_evaluations (
                    id, org_id, project_id, decision_id, policy_version_id, action,
                    result, latency_ms, ledger_event_id
                )
                SELECT %s, %s, %s, %s, %s, %s, %s, %s, event.event_id
                FROM event
                """,
                (
                    org_id,
                    ledger_project_id,
                    seq,
                    event_id,
                    now,
                    now,
                    prev_hash,
                    event_hash,
                    sha256_bytes(canonicalize(payload_inline)),
                    Jsonb(envelope),
                    Jsonb(actor),
                    evaluation_id,
                    org_id,
                    ledger_project_id,
                    decision_id,
                    version_id,
                    action,
                    Jsonb({"results": results, "matched_policy_ids": matched_ids}),
                    latency_ms,
                ),
            )
            await _enqueue_approvals(
                conn,
                org_id=org_id,
                project_id=ledger_project_id,
                decision_id=decision_id,
                evaluation_id=evaluation_id,
                results=results,
                specs=specs,
                version_ids=version_ids,
                requester_id=requester_id,
                actor=actor,
            )
            await conn.commit()
    except BaseException:
        with contextlib.suppress(Exception):
            async with asyncio.timeout(0.05):
                await conn.rollback()
        raise
    return str(event_id)


async def _enqueue_approvals(
    conn: DbConnection,
    *,
    org_id: uuid.UUID,
    project_id: uuid.UUID,
    decision_id: str | None,
    evaluation_id: str,
    results: list[dict[str, Any]],
    specs: dict[str, PolicySpec],
    version_ids: dict[str, uuid.UUID],
    requester_id: uuid.UUID | None,
    actor: dict[str, str],
) -> None:
    """Queue one approval per matched ``require_approval`` policy for a decision.

    Runs in the same bounded transaction as the ``policy.evaluated`` event, so a
    recorded evaluation and its approval requests are atomic; the worker creates
    the approval rows (and their ledger events) shortly after.
    """
    if decision_id is None:
        return
    for item in results:
        if not item.get("matched") or item.get("action") != "require_approval":
            continue
        spec = specs.get(str(item["policy_id"]))
        if spec is None or not isinstance(spec.then, RequireApprovalAction):
            continue
        action = spec.then
        version_id = version_ids.get(spec.id)
        await enqueue(
            conn,
            APPROVAL_REQUEST,
            {
                "org_id": str(org_id),
                "approval": {
                    "project_id": str(project_id),
                    "decision_id": decision_id,
                    "policy_id": spec.id,
                    "policy_version_id": str(version_id) if version_id is not None else None,
                    "evaluation_id": evaluation_id,
                    "title": spec.name,
                    "summary": f"{action.reason} ({spec.id} v{spec.version})",
                    "required_role": action.approvers.role,
                    "required_approvals": action.approvers.min,
                    "require_separate_requester": action.approvers.not_same_as == "requester",
                    "escalation_role": None,
                    "assignee_id": None,
                    "requester_id": str(requester_id) if requester_id is not None else None,
                    "on_timeout": spec.effective_on_timeout,
                    "sla_minutes": action.sla_minutes,
                    "actor": actor,
                },
            },
        )


async def evaluate_context(
    *,
    settings: Settings,
    cache: PolicyCache,
    principal: Principal,
    context: EvaluationContext,
    project_id: uuid.UUID | None,
    decision_id: str | None,
    conn: DbConnection,
) -> EvaluationOutcome:
    """Evaluate active policies for the tenant/project and attempt audit recording."""
    started = time.perf_counter()
    try:
        active = await cache.get_or_load(settings, principal.org_id, project_id)
    except Exception as exc:
        _log.warning(
            "policy store unavailable during evaluation",
            extra={"event": "policy_store_unavailable"},
        )
        raise ProviderUnavailable("policy evaluation is temporarily unavailable") from exc

    evaluation = active.engine.evaluate(context)
    evaluation_id = new_id("pev")
    results: list[dict[str, Any]] = []
    for outcome in evaluation.results:
        item: dict[str, Any] = {
            "policy_id": outcome.policy_id,
            "version": outcome.version,
            "action": outcome.action,
            "reasons": list(outcome.reasons),
            "matched": outcome.matched,
        }
        if outcome.error is not None:
            item["error"] = outcome.error
        results.append(item)

    pre_audit_elapsed_ms = (time.perf_counter() - started) * 1000.0
    context_hash = sha256_bytes(canonicalize(context.to_cel())).hex()
    payload_inline: dict[str, Any] = {
        "evaluation_id": evaluation_id,
        "action": evaluation.action,
        "results": results,
        "context_hash": f"sha256:{context_hash}",
        "environment": context.environment,
        "latency_ms": round(pre_audit_elapsed_ms, 4),
    }
    if decision_id is not None:
        payload_inline["decision_id"] = decision_id
    if project_id is not None:
        payload_inline["project_id"] = str(project_id)

    audit_recorded = False
    try:
        await _record_evaluation(
            conn,
            settings,
            org_id=principal.org_id,
            project_id=project_id,
            decision_id=decision_id,
            evaluation_id=evaluation_id,
            action=evaluation.action,
            payload_inline=payload_inline,
            actor=_actor(principal),
            version_ids=dict(active.version_ids),
            specs=active.specs,
            requester_id=principal_creator_id(principal),
            latency_ms=pre_audit_elapsed_ms,
        )
        audit_recorded = True
    except Exception as exc:
        POLICY_EVALUATION_AUDIT_FAILURES_TOTAL.inc()
        _log.warning(
            "policy evaluation audit record failed (%s)",
            type(exc).__name__,
            extra={"event": "policy_eval_audit_failed"},
        )

    elapsed_ms = (time.perf_counter() - started) * 1000.0
    POLICY_EVALUATION_DURATION_SECONDS.observe(elapsed_ms / 1000.0)
    POLICY_EVALUATIONS_TOTAL.labels(action=evaluation.action).inc()
    return EvaluationOutcome(
        evaluation_id=evaluation_id,
        action=evaluation.action,
        results=results,
        audit_recorded=audit_recorded,
        elapsed_ms=round(elapsed_ms, 4),
    )
