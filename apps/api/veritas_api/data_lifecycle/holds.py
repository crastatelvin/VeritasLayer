"""Legal holds: creation, release and matching against ledger events.

A hold is a tenant-scoped, project-bound record with an optional scope filter
(agent, subject hash, decision, date range). The shredder loads active holds with
``FOR SHARE`` inside the same transaction that destroys keys, while hold creation
takes the same per-org lifecycle advisory lock, so a hold committed before or
concurrently with shredding always wins.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from psycopg.types.json import Jsonb

from veritas_verify.canonical import format_hash, sha256_bytes

from ..db import DbConnection, DbRow, advisory_lock, fetchall, fetchone
from ..errors import Conflict, NotFound, ValidationFailed
from ..identity.dependencies import Principal, principal_creator_id
from ..ledger.access import append_access_event, append_inline_event
from ..log import current_request_id
from ..settings import Settings
from ..subjects import subject_ref_hash
from ..timeutil import isoformat_z
from .schemas import LegalHoldCreateRequest, LegalHoldView


@dataclass(frozen=True)
class EventHoldContext:
    project_id: uuid.UUID
    occurred_at: datetime
    envelope: dict[str, Any]
    decision_ids: frozenset[str] = frozenset()
    subject_hashes: frozenset[str] = frozenset()


def _actor(principal: Principal) -> dict[str, str]:
    if principal.kind == "api_key":
        return {"type": "api_key", "id": str(principal.api_key_id)}
    return {"type": "user", "id": str(principal.user_id)}


def _parse_ts(value: Any) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        parsed = value
    else:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC)


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


async def load_active_holds(
    conn: DbConnection,
    org_id: uuid.UUID,
    *,
    project_id: uuid.UUID | None = None,
    for_share: bool = False,
) -> list[DbRow]:
    """Return unreleased holds for the org, optionally locked ``FOR SHARE``."""
    if for_share:
        query = """
            SELECT * FROM legal_holds
            WHERE org_id = %s AND released_at IS NULL
              AND (%s::uuid IS NULL OR project_id = %s)
            ORDER BY created_at, id
            FOR SHARE
        """
    else:
        query = """
            SELECT * FROM legal_holds
            WHERE org_id = %s AND released_at IS NULL
              AND (%s::uuid IS NULL OR project_id = %s)
            ORDER BY created_at, id
        """
    return await fetchall(conn, query, (org_id, project_id, project_id))


def match_hold(hold: DbRow, event: EventHoldContext) -> bool:
    """Return True when an active hold's scope covers one event."""
    if hold["project_id"] != event.project_id:
        return False
    scope = hold["scope"] or {}
    agent = scope.get("agent")
    if agent:
        envelope_agent = event.envelope.get("agent")
        name = envelope_agent.get("name") if isinstance(envelope_agent, dict) else None
        if name != agent:
            return False
    decision_id = scope.get("decision_id")
    if decision_id and decision_id not in event.decision_ids:
        return False
    subject = scope.get("subject_ref_hash")
    if subject and str(subject).lower() not in {h.lower() for h in event.subject_hashes}:
        return False
    from_time = _parse_ts(scope.get("from_time"))
    to_time = _parse_ts(scope.get("to_time"))
    occurred = _as_utc(event.occurred_at)
    if from_time is not None and occurred < from_time:
        return False
    return not (to_time is not None and occurred > to_time)


def matching_hold(holds: list[DbRow], event: EventHoldContext) -> DbRow | None:
    for hold in holds:
        if match_hold(hold, event):
            return hold
    return None


async def _hold_context(
    conn: DbConnection, org_id: uuid.UUID, event_ids: list[str], events: list[DbRow]
) -> dict[str, EventHoldContext]:
    decisions_by_event: dict[str, set[str]] = {}
    subjects_by_event: dict[str, set[str]] = {}
    if event_ids:
        rows = await fetchall(
            conn,
            """
            SELECT ledger_event_id, decision_id, subject_ref_hash
            FROM decisions
            WHERE org_id = %s AND ledger_event_id = ANY(%s)
            """,
            (org_id, event_ids),
        )
        for row in rows:
            event_id = str(row["ledger_event_id"])
            decisions_by_event.setdefault(event_id, set()).add(str(row["decision_id"]))
            if row["subject_ref_hash"] is not None:
                subjects_by_event.setdefault(event_id, set()).add(
                    bytes(row["subject_ref_hash"]).hex()
                )
    contexts: dict[str, EventHoldContext] = {}
    for event in events:
        event_id = str(event["event_id"])
        contexts[event_id] = EventHoldContext(
            project_id=event["project_id"],
            occurred_at=event["occurred_at"],
            envelope=event["envelope"] or {},
            decision_ids=frozenset(decisions_by_event.get(event_id, set())),
            subject_hashes=frozenset(subjects_by_event.get(event_id, set())),
        )
    return contexts


async def event_hold_contexts(
    conn: DbConnection, org_id: uuid.UUID, events: list[DbRow]
) -> dict[str, EventHoldContext]:
    """Build hold-matching context (decision ids and subject hashes) per event."""
    return await _hold_context(conn, org_id, [str(e["event_id"]) for e in events], events)


def _view(row: DbRow) -> LegalHoldView:
    return LegalHoldView(
        id=row["id"],
        project_id=row["project_id"],
        project_name=row.get("project_name"),
        scope=dict(row["scope"] or {}),
        reason=str(row["reason"]),
        created_by=row["created_by"],
        created_at=row["created_at"],
        released_by=row["released_by"],
        released_at=row["released_at"],
        active=row["released_at"] is None,
    )


async def create_legal_hold(
    conn: DbConnection,
    settings: Settings,
    principal: Principal,
    payload: LegalHoldCreateRequest,
) -> LegalHoldView:
    org_id = principal.org_id
    await advisory_lock(conn, f"lifecycle:{org_id}")
    project = await fetchone(
        conn,
        "SELECT id, name FROM projects WHERE org_id = %s AND id = %s",
        (org_id, payload.project_id),
    )
    if project is None:
        raise NotFound("Project not found")
    if payload.decision_id is not None:
        decision = await fetchone(
            conn,
            "SELECT 1 AS ok FROM decisions WHERE org_id = %s AND decision_id = %s",
            (org_id, payload.decision_id),
        )
        if decision is None:
            raise ValidationFailed("decision_id does not exist in this organization")
    scope: dict[str, Any] = {}
    if payload.agent is not None:
        scope["agent"] = payload.agent
    if payload.subject_ref is not None:
        scope["subject_ref_hash"] = subject_ref_hash(settings, payload.subject_ref).hex()
    if payload.decision_id is not None:
        scope["decision_id"] = payload.decision_id
    if payload.from_time is not None:
        scope["from_time"] = isoformat_z(payload.from_time)
    if payload.to_time is not None:
        scope["to_time"] = isoformat_z(payload.to_time)
    row = await fetchone(
        conn,
        """
        INSERT INTO legal_holds (org_id, project_id, scope, reason, created_by)
        VALUES (%s, %s, %s, %s, %s)
        RETURNING *
        """,
        (
            org_id,
            payload.project_id,
            Jsonb(scope),
            payload.reason,
            principal_creator_id(principal),
        ),
    )
    assert row is not None
    hold_id = row["id"]
    actor = _actor(principal)
    reason_hash = format_hash(sha256_bytes(payload.reason.encode()))
    governance = await append_inline_event(
        conn,
        org_id=org_id,
        project_id=payload.project_id,
        stream_id="governance",
        event_type="legal_hold.created",
        actor=actor,
        payload_inline={
            "hold_id": str(hold_id),
            "project_id": str(payload.project_id),
            "scope": scope,
            "reason_hash": reason_hash,
        },
    )
    await append_access_event(
        conn,
        org_id=org_id,
        project_id=payload.project_id,
        actor=actor,
        action="legal_hold.created",
        resource=f"legal_hold:{hold_id}",
        request_id=current_request_id(),
    )
    return _view(
        {**row, "project_name": project["name"], "ledger_event_id": governance["event_id"]}
    )


async def list_legal_holds(
    conn: DbConnection,
    org_id: uuid.UUID,
    *,
    project_id: uuid.UUID | None,
    active: bool | None,
) -> list[LegalHoldView]:
    rows = await fetchall(
        conn,
        """
        SELECT h.*, p.name AS project_name
        FROM legal_holds h
        JOIN projects p ON p.id = h.project_id AND p.org_id = h.org_id
        WHERE h.org_id = %s
          AND (%s::uuid IS NULL OR h.project_id = %s)
          AND (
              %s::boolean IS NULL
              OR (%s::boolean = true AND h.released_at IS NULL)
              OR (%s::boolean = false AND h.released_at IS NOT NULL)
          )
        ORDER BY h.created_at DESC, h.id DESC
        """,
        (org_id, project_id, project_id, active, active, active),
    )
    return [_view(row) for row in rows]


async def release_legal_hold(
    conn: DbConnection,
    principal: Principal,
    hold_id: uuid.UUID,
) -> LegalHoldView:
    org_id = principal.org_id
    await advisory_lock(conn, f"lifecycle:{org_id}")
    row = await fetchone(
        conn,
        """
        SELECT h.*, p.name AS project_name
        FROM legal_holds h
        JOIN projects p ON p.id = h.project_id AND p.org_id = h.org_id
        WHERE h.org_id = %s AND h.id = %s
        FOR UPDATE OF h
        """,
        (org_id, hold_id),
    )
    if row is None:
        raise NotFound("Legal hold not found")
    if row["released_at"] is not None:
        raise Conflict("legal hold is already released")
    updated = await fetchone(
        conn,
        """
        UPDATE legal_holds
        SET released_by = %s, released_at = now()
        WHERE org_id = %s AND id = %s
        RETURNING *
        """,
        (principal.user_id, org_id, hold_id),
    )
    assert updated is not None
    actor = _actor(principal)
    await append_inline_event(
        conn,
        org_id=org_id,
        project_id=row["project_id"],
        stream_id="governance",
        event_type="legal_hold.released",
        actor=actor,
        payload_inline={
            "hold_id": str(hold_id),
            "project_id": str(row["project_id"]),
            "scope": row["scope"] or {},
        },
    )
    await append_access_event(
        conn,
        org_id=org_id,
        project_id=row["project_id"],
        actor=actor,
        action="legal_hold.released",
        resource=f"legal_hold:{hold_id}",
        request_id=current_request_id(),
    )
    return _view({**updated, "project_name": row["project_name"]})


__all__ = [
    "EventHoldContext",
    "create_legal_hold",
    "event_hold_contexts",
    "list_legal_holds",
    "load_active_holds",
    "match_hold",
    "matching_hold",
    "release_legal_hold",
]
