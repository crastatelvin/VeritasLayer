"""Retention resolution, policy management and expiry crypto-shredding.

Retention is resolved at ingest time from project/agent/data-class rules (most
specific wins) with plan defaults and the EU AI Act high-risk floor when the
framework pack is enabled. The hourly expiry pass destroys due event keys and
appends one ``retention.expired`` tombstone per affected stream, skipping events
covered by an active legal hold.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, cast

from ..db import DbConnection, DbRow, advisory_lock, execute, fetchall, fetchone, tenant_connection
from ..errors import NotFound, ValidationFailed
from ..identity.dependencies import Principal
from ..ledger.access import append_access_event, append_inline_event, default_project_id
from ..log import current_request_id
from ..settings import Settings
from ..storage import ObjectStore
from ..timeutil import isoformat_z, utcnow
from .holds import event_hold_contexts, load_active_holds, matching_hold
from .schemas import (
    RetentionAgentView,
    RetentionPolicyCreateRequest,
    RetentionPolicyList,
    RetentionPolicyPreviewRequest,
    RetentionPolicyView,
    RetentionPreview,
    RetentionProjectView,
)

EU_FLOOR_DAYS = 180
_FREE_DAYS = 30
_BUSINESS_DAYS = 365


@dataclass(frozen=True)
class RetentionRule:
    id: uuid.UUID
    project_id: uuid.UUID | None
    agent_id: uuid.UUID | None
    data_class: str
    retention_days: int
    created_at: datetime


@dataclass(frozen=True)
class RetentionContext:
    org_plan: str
    project_id: uuid.UUID
    project_retention_days: int
    default_retention_days: int
    floor_enabled: bool
    project_high_risk: bool
    rules: tuple[RetentionRule, ...]


def plan_default_days(plan: str, project_retention_days: int, default_retention_days: int) -> int:
    """Base retention before explicit rules: Free 30d, Business 365d, Enterprise custom."""
    if plan == "business":
        return max(project_retention_days, _BUSINESS_DAYS)
    if plan == "free":
        return max(project_retention_days, _FREE_DAYS)
    if project_retention_days > 0:
        return project_retention_days
    return default_retention_days


async def eu_pack_enabled(conn: DbConnection) -> bool:
    row = await fetchone(conn, "SELECT 1 AS ok FROM compliance_frameworks WHERE key = 'eu_ai_act'")
    return row is not None


async def load_retention_context(
    conn: DbConnection,
    org_id: uuid.UUID,
    project_id: uuid.UUID,
    project_retention_days: int,
    default_retention_days: int,
) -> RetentionContext:
    org = await fetchone(conn, "SELECT plan FROM orgs WHERE id = %s", (org_id,))
    plan = str(org["plan"]) if org is not None else "free"
    floor_enabled = await eu_pack_enabled(conn)
    high = await fetchone(
        conn,
        """
        SELECT EXISTS (
            SELECT 1 FROM agents
            WHERE org_id = %s AND project_id = %s AND risk_class = 'high'
        ) AS high_risk
        """,
        (org_id, project_id),
    )
    rules_rows = await fetchall(
        conn,
        """
        SELECT id, project_id, agent_id, data_class, retention_days, created_at
        FROM retention_policies
        WHERE org_id = %s
        ORDER BY created_at DESC, id DESC
        """,
        (org_id,),
    )
    rules = tuple(
        RetentionRule(
            id=row["id"],
            project_id=row["project_id"],
            agent_id=row["agent_id"],
            data_class=str(row["data_class"]),
            retention_days=int(row["retention_days"]),
            created_at=row["created_at"],
        )
        for row in rules_rows
    )
    return RetentionContext(
        org_plan=plan,
        project_id=project_id,
        project_retention_days=project_retention_days,
        default_retention_days=default_retention_days,
        floor_enabled=floor_enabled,
        project_high_risk=bool(high and high["high_risk"]),
        rules=rules,
    )


def _rule_score(
    rule: RetentionRule, agent_id: uuid.UUID, data_class: str, project_id: uuid.UUID
) -> tuple[int, int, int] | None:
    if rule.project_id is not None and rule.project_id != project_id:
        return None
    if rule.agent_id is not None and rule.agent_id != agent_id:
        return None
    if rule.data_class not in (data_class, "default"):
        return None
    return (
        1 if rule.agent_id is not None else 0,
        1 if rule.project_id is not None else 0,
        1 if rule.data_class == data_class and data_class != "default" else 0,
    )


def resolve_retention_days(
    context: RetentionContext,
    *,
    agent_id: uuid.UUID,
    agent_risk_class: str,
    data_class: str,
) -> tuple[int, bool]:
    """Return ``(retention_days, floor_applies)`` for one event."""
    best_rule: RetentionRule | None = None
    best_score: tuple[int, int, int] | None = None
    for rule in context.rules:
        score = _rule_score(rule, agent_id, data_class, context.project_id)
        if score is None:
            continue
        if best_score is None or score > best_score:
            best_rule, best_score = rule, score
    if best_rule is not None:
        days = best_rule.retention_days
    else:
        days = plan_default_days(
            context.org_plan,
            context.project_retention_days,
            context.default_retention_days,
        )
    high_risk = context.project_high_risk or agent_risk_class == "high"
    floor_applies = context.floor_enabled and high_risk
    if floor_applies and days < EU_FLOOR_DAYS:
        days = EU_FLOOR_DAYS
    return days, floor_applies


def retention_until_for(received_at: datetime, days: int) -> datetime:
    return received_at + timedelta(days=days)


# --- Policies ---------------------------------------------------------------


def _actor(principal: Principal) -> dict[str, str]:
    if principal.kind == "api_key":
        return {"type": "api_key", "id": str(principal.api_key_id)}
    return {"type": "user", "id": str(principal.user_id)}


def _policy_view(row: DbRow) -> RetentionPolicyView:
    return RetentionPolicyView(
        id=row["id"],
        project_id=row["project_id"],
        agent_id=row["agent_id"],
        data_class=row["data_class"],
        retention_days=int(row["retention_days"]),
        legal_basis=row["legal_basis"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


async def _validate_target(
    conn: DbConnection,
    org_id: uuid.UUID,
    project_id: uuid.UUID | None,
    agent_id: uuid.UUID | None,
) -> tuple[DbRow | None, DbRow | None]:
    project: DbRow | None = None
    agent: DbRow | None = None
    if project_id is not None:
        project = await fetchone(
            conn,
            "SELECT id, retention_days FROM projects WHERE org_id = %s AND id = %s",
            (org_id, project_id),
        )
        if project is None:
            raise NotFound("Project not found")
    if agent_id is not None:
        agent = await fetchone(
            conn,
            """
            SELECT id, project_id, risk_class FROM agents
            WHERE org_id = %s AND id = %s
            """,
            (org_id, agent_id),
        )
        if agent is None or agent["project_id"] != project_id:
            raise ValidationFailed("agent does not belong to the selected project")
    return project, agent


async def _high_risk_for_target(
    conn: DbConnection, org_id: uuid.UUID, project_id: uuid.UUID | None, agent: DbRow | None
) -> bool:
    if agent is not None and agent["risk_class"] == "high":
        return True
    if project_id is None:
        return False
    row = await fetchone(
        conn,
        """
        SELECT EXISTS (
            SELECT 1 FROM agents
            WHERE org_id = %s AND project_id = %s AND risk_class = 'high'
        ) AS high_risk
        """,
        (org_id, project_id),
    )
    return bool(row and row["high_risk"])


async def create_or_update_policy(
    conn: DbConnection,
    settings: Settings,
    principal: Principal,
    payload: RetentionPolicyCreateRequest,
) -> RetentionPolicyView:
    org_id = principal.org_id
    project, agent = await _validate_target(conn, org_id, payload.project_id, payload.agent_id)
    floor_enabled = await eu_pack_enabled(conn)
    high_risk = await _high_risk_for_target(conn, org_id, payload.project_id, agent)
    if floor_enabled and high_risk and payload.retention_days < EU_FLOOR_DAYS:
        raise ValidationFailed(
            f"EU AI Act high-risk retention floor requires at least {EU_FLOOR_DAYS} days"
        )
    existing = await fetchone(
        conn,
        """
        SELECT id FROM retention_policies
        WHERE org_id = %s
          AND project_id IS NOT DISTINCT FROM %s
          AND agent_id IS NOT DISTINCT FROM %s
          AND data_class = %s
        ORDER BY created_at DESC, id DESC
        LIMIT 1
        """,
        (org_id, payload.project_id, payload.agent_id, payload.data_class),
    )
    if existing is not None:
        row = await fetchone(
            conn,
            """
            UPDATE retention_policies
            SET retention_days = %s, legal_basis = %s, updated_at = now()
            WHERE org_id = %s AND id = %s
            RETURNING *
            """,
            (payload.retention_days, payload.legal_basis, org_id, existing["id"]),
        )
    else:
        row = await fetchone(
            conn,
            """
            INSERT INTO retention_policies (
                org_id, project_id, agent_id, data_class, retention_days, legal_basis
            ) VALUES (%s, %s, %s, %s, %s, %s)
            RETURNING *
            """,
            (
                org_id,
                payload.project_id,
                payload.agent_id,
                payload.data_class,
                payload.retention_days,
                payload.legal_basis,
            ),
        )
    assert row is not None
    if (
        payload.project_id is not None
        and payload.agent_id is None
        and payload.data_class == "default"
    ):
        await execute(
            conn,
            "UPDATE projects SET retention_days = %s WHERE org_id = %s AND id = %s",
            (payload.retention_days, org_id, payload.project_id),
        )
    project_for_event = payload.project_id or await default_project_id(conn, org_id)
    actor = _actor(principal)
    await append_inline_event(
        conn,
        org_id=org_id,
        project_id=project_for_event,
        stream_id="governance",
        event_type="retention.policy_updated",
        actor=actor,
        payload_inline={
            "policy_id": str(row["id"]),
            "project_id": str(payload.project_id) if payload.project_id else None,
            "agent_id": str(payload.agent_id) if payload.agent_id else None,
            "data_class": payload.data_class,
            "retention_days": payload.retention_days,
        },
    )
    await append_access_event(
        conn,
        org_id=org_id,
        project_id=project_for_event,
        actor=actor,
        action="retention.policy_updated",
        resource=f"retention_policy:{row['id']}",
        request_id=current_request_id(),
    )
    del settings, project
    return _policy_view(row)


async def list_policies(conn: DbConnection, org_id: uuid.UUID) -> RetentionPolicyList:
    policy_rows = await fetchall(
        conn,
        """
        SELECT * FROM retention_policies
        WHERE org_id = %s
        ORDER BY created_at DESC, id DESC
        """,
        (org_id,),
    )
    floor_enabled = await eu_pack_enabled(conn)
    project_rows = await fetchall(
        conn,
        """
        SELECT p.id, p.name, p.retention_days, o.plan,
               (SELECT count(*) FROM agents a
                WHERE a.org_id = p.org_id AND a.project_id = p.id
                  AND a.risk_class = 'high') AS high_risk_agent_count
        FROM projects p
        JOIN orgs o ON o.id = p.org_id
        WHERE p.org_id = %s
        ORDER BY p.name, p.id
        """,
        (org_id,),
    )
    agent_rows = await fetchall(
        conn,
        """
        SELECT id, project_id, name, version, risk_class
        FROM agents
        WHERE org_id = %s
        ORDER BY project_id, name, version
        """,
        (org_id,),
    )
    projects: list[RetentionProjectView] = []
    for row in project_rows:
        high_risk = int(row["high_risk_agent_count"]) > 0
        projects.append(
            RetentionProjectView(
                id=row["id"],
                name=row["name"],
                plan=str(row["plan"]),
                retention_days=int(row["retention_days"]),
                default_days=plan_default_days(str(row["plan"]), int(row["retention_days"]), 30),
                high_risk=high_risk,
                eu_floor_days=EU_FLOOR_DAYS if floor_enabled and high_risk else None,
                high_risk_agent_count=int(row["high_risk_agent_count"]),
            )
        )
    agents = [
        RetentionAgentView(
            id=row["id"],
            project_id=row["project_id"],
            name=str(row["name"]),
            version=str(row["version"]),
            risk_class=str(row["risk_class"]),
        )
        for row in agent_rows
    ]
    return RetentionPolicyList(
        items=[_policy_view(row) for row in policy_rows],
        projects=projects,
        agents=agents,
    )


async def preview_policy(
    conn: DbConnection, org_id: uuid.UUID, payload: RetentionPolicyPreviewRequest
) -> RetentionPreview:
    project, agent = await _validate_target(conn, org_id, payload.project_id, payload.agent_id)
    floor_enabled = await eu_pack_enabled(conn)
    high_risk = await _high_risk_for_target(conn, org_id, payload.project_id, agent)
    floor_applies = bool(floor_enabled and high_risk)
    warning: str | None = None
    resolved = payload.retention_days
    if floor_applies and payload.retention_days < EU_FLOOR_DAYS:
        resolved = EU_FLOOR_DAYS
        warning = (
            f"Below the EU AI Act high-risk retention floor of {EU_FLOOR_DAYS} days; "
            f"events will be retained for {EU_FLOOR_DAYS} days."
        )
    now = utcnow()
    del project
    return RetentionPreview(
        project_id=payload.project_id,
        agent_id=payload.agent_id,
        data_class=payload.data_class,
        requested_days=payload.retention_days,
        resolved_days=resolved,
        floor_days=EU_FLOOR_DAYS if floor_applies else None,
        floor_applies=floor_applies,
        below_floor=bool(floor_applies and payload.retention_days < EU_FLOOR_DAYS),
        warning=warning,
        effective_from=now,
        requested_retention_until=now + timedelta(days=payload.retention_days),
        retention_until=now + timedelta(days=resolved),
    )


# --- Expiry ------------------------------------------------------------------


async def expire_due_events(
    conn: DbConnection,
    settings: Settings,
    org_id: uuid.UUID,
    object_store: ObjectStore,
    *,
    now: datetime | None = None,
    limit: int = 1000,
) -> dict[str, Any]:
    """Destroy due keys and append tombstones for one org inside the caller's tx."""
    del settings
    at = now or utcnow()
    await advisory_lock(conn, f"lifecycle:{org_id}")
    candidates = await fetchall(
        conn,
        """
        SELECT e.event_id, e.project_id, e.stream_id, e.seq, e.occurred_at,
               e.received_at, e.key_id, e.payload_ref, e.envelope, e.retention_until
        FROM ledger_events e
        JOIN encryption_keys k ON k.id = e.key_id
        WHERE e.org_id = %s
          AND e.retention_until IS NOT NULL
          AND e.retention_until <= %s
          AND k.status = 'active'
          AND e.key_id IS NOT NULL
        ORDER BY e.stream_id, e.seq
        LIMIT %s
        """,
        (org_id, at, limit),
    )
    if not candidates:
        return {"destroyed_keys": 0, "tombstones": 0, "held": 0}
    holds = await load_active_holds(conn, org_id, for_share=True)
    contexts = await event_hold_contexts(conn, org_id, candidates)
    held = 0
    due_by_stream: dict[str, list[DbRow]] = {}
    for event in candidates:
        context = contexts[str(event["event_id"])]
        if matching_hold(holds, context) is not None:
            held += 1
            continue
        due_by_stream.setdefault(str(event["stream_id"]), []).append(event)

    destroyed_keys = 0
    tombstones = 0
    for stream_id, events in due_by_stream.items():
        destroyed: list[DbRow] = []
        for event in events:
            updated = await fetchone(
                conn,
                """
                UPDATE encryption_keys
                SET wrapped_key = NULL, status = 'destroyed',
                    destroyed_at = %s, destroy_reason = 'retention_expired'
                WHERE org_id = %s AND id = %s AND status = 'active'
                RETURNING id
                """,
                (at, org_id, event["key_id"]),
            )
            if updated is not None:
                destroyed.append(event)
        if not destroyed:
            continue
        payload_inline: dict[str, Any] = {
            "kind": "retention_expired",
            "reason": "retention_expired",
            "timestamp": isoformat_z(at),
            "events": [
                {
                    "seq": int(event["seq"]),
                    "event_id": str(event["event_id"]),
                    "key_id": str(event["key_id"]),
                }
                for event in destroyed
            ],
            "event_ids": [str(event["event_id"]) for event in destroyed],
            "key_ids": [str(event["key_id"]) for event in destroyed],
        }
        receipt = await append_inline_event(
            conn,
            org_id=org_id,
            project_id=destroyed[0]["project_id"],
            stream_id=stream_id,
            event_type="retention.expired",
            actor={"type": "system", "id": "retention"},
            payload_inline=payload_inline,
        )
        for event in destroyed:
            await execute(
                conn,
                """
                INSERT INTO key_destroyed_audit (
                    org_id, key_id, event_id, stream_id, seq, reason,
                    destroyed_at, tombstone_event_id
                ) VALUES (%s, %s, %s, %s, %s, 'retention_expired', %s, %s)
                """,
                (
                    org_id,
                    event["key_id"],
                    event["event_id"],
                    event["stream_id"],
                    event["seq"],
                    at,
                    receipt["event_id"],
                ),
            )
        object_store.schedule_lifecycle_delete(
            [str(e["payload_ref"]) for e in destroyed if e["payload_ref"]],
            not_before=at,
            reason="retention_expired",
        )
        tombstones += 1
        destroyed_keys += len(destroyed)
    return {"destroyed_keys": destroyed_keys, "tombstones": tombstones, "held": held}


async def run_retention_expiry(
    settings: Settings,
    object_store: ObjectStore,
    *,
    now: datetime | None = None,
    org_id: uuid.UUID | None = None,
    limit: int = 100,
) -> list[dict[str, Any]]:
    """Worker entry point: expire due events for one or all candidate orgs."""
    at = now or utcnow()
    if org_id is not None:
        org_ids = [org_id]
    else:
        async with tenant_connection(settings) as conn:
            rows = await fetchall(conn, "SELECT org_id FROM vl_retention_orgs(%s)", (limit,))
        org_ids = [cast(uuid.UUID, row["org_id"]) for row in rows]
    results: list[dict[str, Any]] = []
    for candidate_org in org_ids:
        async with tenant_connection(settings, org_id=candidate_org) as conn:
            summary = await expire_due_events(
                conn, settings, candidate_org, object_store, now=at, limit=1000
            )
        results.append({"org_id": str(candidate_org), **summary})
    return results


__all__ = [
    "EU_FLOOR_DAYS",
    "RetentionContext",
    "create_or_update_policy",
    "expire_due_events",
    "list_policies",
    "load_retention_context",
    "plan_default_days",
    "preview_policy",
    "resolve_retention_days",
    "retention_until_for",
    "run_retention_expiry",
]
