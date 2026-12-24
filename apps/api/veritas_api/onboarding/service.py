"""Onboarding persistence: first decision event, covering checkpoint and completion flag."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any, cast

from veritas_verify.canonical import format_hash

from ..db import DbConnection, fetchone
from ..errors import NotFound
from ..ledger import queries as ledger_queries
from ..timeutil import isoformat_z
from .schemas import OnboardingCheckpoint, OnboardingEvent, OnboardingState


async def _org_snapshot(conn: DbConnection, org_id: uuid.UUID) -> dict[str, Any]:
    row = await fetchone(
        conn,
        """
        SELECT o.name AS org_name, o.slug AS org_slug, o.settings,
               p.id AS project_id, p.name AS project_name, p.slug AS project_slug
        FROM orgs o
        LEFT JOIN LATERAL (
            SELECT id, name, slug
            FROM projects
            WHERE org_id = o.id
            ORDER BY created_at, id
            LIMIT 1
        ) p ON true
        WHERE o.id = %s
        """,
        (org_id,),
    )
    if row is None:
        raise NotFound("Organization not found")
    return dict(row)


def _completion(settings: Any) -> tuple[bool, datetime | None]:
    if not isinstance(settings, dict):
        return False, None
    onboarding = settings.get("onboarding")
    if not isinstance(onboarding, dict) or onboarding.get("completed") is not True:
        return False, None
    raw = onboarding.get("completed_at")
    if isinstance(raw, str):
        try:
            parsed = datetime.fromisoformat(raw)
        except ValueError:
            return True, None
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=UTC)
        return True, parsed
    return True, None


async def _first_decision_event(conn: DbConnection, org_id: uuid.UUID) -> OnboardingEvent | None:
    row = await fetchone(
        conn,
        """
        SELECT e.event_id, e.event_type, e.stream_id, e.seq, e.event_hash, e.prev_hash,
               e.occurred_at, d.decision_id, d.decision_type, d.outcome, d.risk, d.summary,
               a.name AS agent_name
        FROM ledger_events e
        LEFT JOIN decisions d
          ON d.org_id = e.org_id AND d.ledger_event_id = e.event_id
        LEFT JOIN agents a
          ON a.org_id = d.org_id AND a.id = d.agent_id
        WHERE e.org_id = %s AND e.event_type = 'decision.recorded'
        ORDER BY e.global_seq
        LIMIT 1
        """,
        (org_id,),
    )
    if row is None:
        return None
    return OnboardingEvent(
        event_id=str(row["event_id"]),
        event_type=str(row["event_type"]),
        stream_id=str(row["stream_id"]),
        seq=int(row["seq"]),
        event_hash=format_hash(cast(bytes, row["event_hash"])),
        prev_hash=format_hash(cast(bytes, row["prev_hash"])),
        occurred_at=cast(datetime, row["occurred_at"]),
        decision_id=row["decision_id"],
        decision_type=row["decision_type"],
        outcome=row["outcome"],
        risk=row["risk"],
        summary=row["summary"],
        agent_name=row["agent_name"],
    )


async def _covering_checkpoint(
    conn: DbConnection, org_id: uuid.UUID, event: OnboardingEvent
) -> OnboardingCheckpoint | None:
    row = await ledger_queries.checkpoint_covering(conn, org_id, event.stream_id, event.seq)
    if row is None:
        return None
    return OnboardingCheckpoint(
        stream_id=str(row["stream_id"]),
        from_seq=int(row["from_seq"]),
        to_seq=int(row["to_seq"]),
        event_count=int(row["event_count"]),
        merkle_root=format_hash(cast(bytes, row["merkle_root"])),
        checkpoint_hash=format_hash(cast(bytes, row["checkpoint_hash"])),
        algorithm=str(row["algorithm"]),
        signing_key_id=cast(uuid.UUID, row["signing_key_id"]),
        created_at=cast(datetime, row["created_at"]),
    )


async def get_onboarding_state(conn: DbConnection, org_id: uuid.UUID) -> OnboardingState:
    org = await _org_snapshot(conn, org_id)
    completed, completed_at = _completion(org["settings"])
    first_event = await _first_decision_event(conn, org_id)
    checkpoint = (
        await _covering_checkpoint(conn, org_id, first_event) if first_event is not None else None
    )
    return OnboardingState(
        completed=completed,
        completed_at=completed_at,
        org_name=str(org["org_name"]),
        org_slug=str(org["org_slug"]),
        project_id=org["project_id"],
        project_name=org["project_name"],
        project_slug=org["project_slug"],
        first_event=first_event,
        checkpoint=checkpoint,
    )


async def mark_onboarding_complete(
    conn: DbConnection, org_id: uuid.UUID
) -> tuple[OnboardingState, bool]:
    """Set the onboarding completion flag once; return the state and whether it changed."""
    org = await fetchone(conn, "SELECT settings FROM orgs WHERE id = %s FOR UPDATE", (org_id,))
    if org is None:
        raise NotFound("Organization not found")
    completed, _ = _completion(org["settings"])
    changed = not completed
    if changed:
        completed_at = isoformat_z(datetime.now(UTC))
        await _update_completion(conn, org_id, completed_at)
    return await get_onboarding_state(conn, org_id), changed


async def _update_completion(conn: DbConnection, org_id: uuid.UUID, completed_at: str) -> None:
    async with conn.cursor() as cur:
        await cur.execute(
            """
            UPDATE orgs
            SET settings = settings || jsonb_build_object(
                'onboarding',
                COALESCE(settings -> 'onboarding', '{}'::jsonb)
                    || jsonb_build_object('completed', true, 'completed_at', %s::text)
            )
            WHERE id = %s
            """,
            (completed_at, org_id),
        )
