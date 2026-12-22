"""Incident register: create, update, timeline, decision links and packet export.

Every mutation updates the incident, appends an ``incident_events`` row and
mirrors a small event into the governance ledger stream. Comments and free-text
descriptions stay in the tenant database; the ledger only records ids, kinds,
hashes and changed-field names. Deadlines are Art. 73 planning aids computed in
UTC from the awareness time and the selected clock.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, cast

from psycopg.types.json import Jsonb

from veritas_verify.canonical import canonicalize, sha256_bytes

from ..db import DbConnection, DbRow, execute, fetchall, fetchone
from ..errors import NotFound
from ..identity.dependencies import Principal, principal_creator_id
from ..ledger.access import append_inline_event, default_project_id
from ..timeutil import isoformat_z, utcnow
from .clocks import as_utc, deadline_for, default_clock_for_severity
from .schemas import (
    IncidentCommentRequest,
    IncidentCreateRequest,
    IncidentLinkRequest,
    IncidentUpdateRequest,
    IncidentView,
)

__all__ = [
    "add_comment",
    "create_incident",
    "export_packet",
    "get_incident",
    "link_decision",
    "list_incidents",
    "unlink_decision",
    "update_incident",
]


def _actor(principal: Principal) -> dict[str, str]:
    if principal.kind == "api_key":
        return {"type": "api_key", "id": str(principal.api_key_id)}
    return {"type": "user", "id": str(principal.user_id)}


async def _event_project(conn: DbConnection, org_id: uuid.UUID, project_id: Any) -> uuid.UUID:
    if project_id is not None:
        return uuid.UUID(str(project_id))
    return await default_project_id(conn, org_id)


async def _record(
    conn: DbConnection,
    *,
    org_id: uuid.UUID,
    incident_id: uuid.UUID,
    kind: str,
    actor: dict[str, str],
    payload: dict[str, Any],
    event_type: str,
    ledger_payload: dict[str, Any],
    project_id: Any,
) -> str:
    """Append a timeline row and its governance ledger event atomically."""
    receipt = await append_inline_event(
        conn,
        org_id=org_id,
        project_id=await _event_project(conn, org_id, project_id),
        stream_id="governance",
        event_type=event_type,
        actor=actor,
        payload_inline={"incident_id": str(incident_id), **ledger_payload},
    )
    await execute(
        conn,
        """
        INSERT INTO incident_events (
            org_id, incident_id, kind, actor_type, actor_id, payload, ledger_event_id
        ) VALUES (%s, %s, %s, %s, %s, %s, %s)
        """,
        (
            org_id,
            incident_id,
            kind,
            actor["type"],
            actor["id"],
            Jsonb(payload),
            str(receipt["event_id"]),
        ),
    )
    return str(receipt["event_id"])


async def _notify(conn: DbConnection, org_id: uuid.UUID) -> None:
    await fetchone(conn, "SELECT pg_notify('incident.changed', %s)", (str(org_id),))


def _view(
    row: DbRow, *, events: list[DbRow] | None = None, links: list[DbRow] | None = None
) -> dict[str, Any]:
    return {**row, "events": events or [], "links": links or []}


async def _load(conn: DbConnection, org_id: uuid.UUID, incident_id: uuid.UUID) -> DbRow:
    row = await fetchone(
        conn, "SELECT * FROM incidents WHERE org_id = %s AND id = %s", (org_id, incident_id)
    )
    if row is None:
        raise NotFound("Incident not found")
    return row


async def create_incident(
    conn: DbConnection, principal: Principal, payload: IncidentCreateRequest
) -> dict[str, Any]:
    org_id = principal.org_id
    project_id = payload.project_id or principal.project_id
    if project_id is not None:
        project = await fetchone(
            conn, "SELECT 1 AS ok FROM projects WHERE org_id = %s AND id = %s", (org_id, project_id)
        )
        if project is None:
            raise NotFound("Project not found")
    clock_kind = payload.clock_kind or default_clock_for_severity(payload.severity)
    awareness = as_utc(payload.awareness_at) if payload.awareness_at is not None else None
    deadline = deadline_for(awareness, clock_kind)
    row = await fetchone(
        conn,
        """
        INSERT INTO incidents (
            org_id, project_id, title, description, severity, reportable,
            clock_kind, awareness_at, deadline_at, owner_id, created_by
        ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
        RETURNING *
        """,
        (
            org_id,
            project_id,
            payload.title.strip(),
            payload.description,
            payload.severity,
            payload.reportable,
            clock_kind,
            awareness,
            deadline,
            payload.owner_id,
            principal_creator_id(principal),
        ),
    )
    assert row is not None
    incident_id = cast(uuid.UUID, row["id"])
    actor = _actor(principal)
    await _record(
        conn,
        org_id=org_id,
        incident_id=incident_id,
        kind="created",
        actor=actor,
        payload={
            "title": row["title"],
            "severity": row["severity"],
            "clock_kind": clock_kind,
            "deadline_at": isoformat_z(deadline) if deadline is not None else None,
        },
        event_type="incident.created",
        ledger_payload={
            "kind": "created",
            "severity": row["severity"],
            "clock_kind": clock_kind,
            "reportable": row["reportable"],
        },
        project_id=project_id,
    )
    await _notify(conn, org_id)
    return await get_incident(conn, org_id, incident_id)


async def list_incidents(
    conn: DbConnection,
    org_id: uuid.UUID,
    *,
    status: str | None,
    severity: str | None,
    limit: int,
    after: tuple[datetime, uuid.UUID] | None,
) -> list[DbRow]:
    cursor_ts, cursor_id = after if after is not None else (None, None)
    return await fetchall(
        conn,
        """
        SELECT * FROM incidents
        WHERE org_id = %s
          AND (%s::text IS NULL OR status = %s)
          AND (%s::text IS NULL OR severity = %s)
          AND (%s::timestamptz IS NULL OR (created_at, id) < (%s, %s))
        ORDER BY created_at DESC, id DESC
        LIMIT %s
        """,
        (org_id, status, status, severity, severity, cursor_ts, cursor_ts, cursor_id, limit),
    )


async def get_incident(
    conn: DbConnection, org_id: uuid.UUID, incident_id: uuid.UUID
) -> dict[str, Any]:
    row = await _load(conn, org_id, incident_id)
    events = await fetchall(
        conn,
        """
        SELECT id, kind, actor_type, actor_id, payload, ledger_event_id, created_at
        FROM incident_events
        WHERE org_id = %s AND incident_id = %s
        ORDER BY seq
        """,
        (org_id, incident_id),
    )
    links = await fetchall(
        conn,
        """
        SELECT id, decision_id, created_by, created_at
        FROM incident_links
        WHERE org_id = %s AND incident_id = %s
        ORDER BY created_at, id
        """,
        (org_id, incident_id),
    )
    return _view(row, events=events, links=links)


async def update_incident(
    conn: DbConnection,
    principal: Principal,
    incident_id: uuid.UUID,
    payload: IncidentUpdateRequest,
) -> dict[str, Any]:
    org_id = principal.org_id
    row = await _load(conn, org_id, incident_id)
    fields = payload.model_fields_set
    updates: dict[str, Any] = {}
    events: list[tuple[str, dict[str, Any], dict[str, Any]]] = []

    if "status" in fields and payload.status is not None and payload.status != row["status"]:
        updates["status"] = payload.status
        events.append(
            (
                "status_changed",
                {"from": row["status"], "to": payload.status},
                {"from": row["status"], "to": payload.status},
            )
        )
    if (
        "severity" in fields
        and payload.severity is not None
        and payload.severity != row["severity"]
    ):
        updates["severity"] = payload.severity
        events.append(
            (
                "severity_changed",
                {"from": row["severity"], "to": payload.severity},
                {"from": row["severity"], "to": payload.severity},
            )
        )
    if "severity" in updates and "clock_kind" not in fields:
        # Severity change recalculates the suggested Art. 73 clock unless the
        # operator submitted an explicit clock in the same request.
        derived = default_clock_for_severity(str(updates["severity"]))
        if derived != row["clock_kind"]:
            updates["clock_kind"] = derived
            deadline = deadline_for(row["awareness_at"], derived)
            updates["deadline_at"] = deadline
            events.append(
                (
                    "clock_changed",
                    {
                        "clock_kind": derived,
                        "awareness_at": isoformat_z(row["awareness_at"])
                        if row["awareness_at"]
                        else None,
                        "deadline_at": isoformat_z(deadline) if deadline else None,
                    },
                    {"clock_kind": derived},
                )
            )
    if (
        "reportable" in fields
        and payload.reportable is not None
        and payload.reportable != row["reportable"]
    ):
        updates["reportable"] = payload.reportable
        events.append(
            (
                "reportable_changed",
                {"from": row["reportable"], "to": payload.reportable},
                {"from": row["reportable"], "to": payload.reportable},
            )
        )
    if "owner_id" in fields and payload.owner_id != row["owner_id"]:
        updates["owner_id"] = payload.owner_id
        events.append(
            (
                "owner_changed",
                {
                    "from": str(row["owner_id"]) if row["owner_id"] else None,
                    "to": str(payload.owner_id) if payload.owner_id else None,
                },
                {},
            )
        )
    clock_changed = False
    if (
        "clock_kind" in fields
        and payload.clock_kind is not None
        and payload.clock_kind != row["clock_kind"]
    ):
        updates["clock_kind"] = payload.clock_kind
        clock_changed = True
    if "awareness_at" in fields:
        awareness = as_utc(payload.awareness_at) if payload.awareness_at is not None else None
        if awareness != row["awareness_at"]:
            updates["awareness_at"] = awareness
            clock_changed = True
    if clock_changed:
        clock_kind = str(updates.get("clock_kind", row["clock_kind"]))
        awareness_value = updates.get("awareness_at", row["awareness_at"])
        deadline = deadline_for(awareness_value, clock_kind)
        updates["deadline_at"] = deadline
        events.append(
            (
                "clock_changed",
                {
                    "clock_kind": clock_kind,
                    "awareness_at": isoformat_z(awareness_value) if awareness_value else None,
                    "deadline_at": isoformat_z(deadline) if deadline else None,
                },
                {"clock_kind": clock_kind},
            )
        )
    for text_field in ("title", "description"):
        if text_field in fields:
            value = getattr(payload, text_field)
            if value != row[text_field]:
                updates[text_field] = value

    if not updates:
        return await get_incident(conn, org_id, incident_id)
    assignments = ", ".join(f"{name} = %s" for name in updates)
    updated = await fetchone(
        conn,
        f"UPDATE incidents SET {assignments}, updated_at = now() WHERE id = %s RETURNING *",  # noqa: S608 - column names are fixed above
        (*updates.values(), incident_id),
    )
    assert updated is not None
    actor = _actor(principal)
    for kind, payload_data, ledger_payload in events:
        await _record(
            conn,
            org_id=org_id,
            incident_id=incident_id,
            kind=kind,
            actor=actor,
            payload=payload_data,
            event_type=f"incident.{kind}",
            ledger_payload=ledger_payload,
            project_id=updated["project_id"],
        )
    if "title" in updates or "description" in updates:
        await _record(
            conn,
            org_id=org_id,
            incident_id=incident_id,
            kind="updated",
            actor=actor,
            payload={"fields": [name for name in ("title", "description") if name in updates]},
            event_type="incident.updated",
            ledger_payload={
                "fields": [name for name in ("title", "description") if name in updates]
            },
            project_id=updated["project_id"],
        )
    await _notify(conn, org_id)
    return await get_incident(conn, org_id, incident_id)


async def add_comment(
    conn: DbConnection,
    principal: Principal,
    incident_id: uuid.UUID,
    payload: IncidentCommentRequest,
) -> dict[str, Any]:
    org_id = principal.org_id
    row = await _load(conn, org_id, incident_id)
    body = payload.body.strip()
    await _record(
        conn,
        org_id=org_id,
        incident_id=incident_id,
        kind="comment",
        actor=_actor(principal),
        payload={"body": body},
        event_type="incident.commented",
        ledger_payload={"body_hash": f"sha256:{sha256_bytes(body.encode()).hex()}"},
        project_id=row["project_id"],
    )
    await _notify(conn, org_id)
    return await get_incident(conn, org_id, incident_id)


async def link_decision(
    conn: DbConnection,
    principal: Principal,
    incident_id: uuid.UUID,
    payload: IncidentLinkRequest,
) -> dict[str, Any]:
    org_id = principal.org_id
    row = await _load(conn, org_id, incident_id)
    decision = await fetchone(
        conn,
        "SELECT 1 AS ok FROM decisions WHERE org_id = %s AND decision_id = %s",
        (org_id, payload.decision_id),
    )
    if decision is None:
        raise NotFound("Decision not found")
    inserted = await fetchone(
        conn,
        """
        INSERT INTO incident_links (org_id, incident_id, decision_id, created_by)
        VALUES (%s, %s, %s, %s)
        ON CONFLICT (org_id, incident_id, decision_id) DO NOTHING
        RETURNING id
        """,
        (org_id, incident_id, payload.decision_id, principal.user_id),
    )
    if inserted is not None:
        await _record(
            conn,
            org_id=org_id,
            incident_id=incident_id,
            kind="decision_linked",
            actor=_actor(principal),
            payload={"decision_id": payload.decision_id},
            event_type="incident.decision_linked",
            ledger_payload={"decision_id": payload.decision_id},
            project_id=row["project_id"],
        )
        await _notify(conn, org_id)
    return await get_incident(conn, org_id, incident_id)


async def unlink_decision(
    conn: DbConnection,
    principal: Principal,
    incident_id: uuid.UUID,
    decision_id: str,
) -> None:
    org_id = principal.org_id
    row = await _load(conn, org_id, incident_id)
    removed = await execute(
        conn,
        "DELETE FROM incident_links WHERE org_id = %s AND incident_id = %s AND decision_id = %s",
        (org_id, incident_id, decision_id),
    )
    if removed == 0:
        raise NotFound("Decision link not found")
    await _record(
        conn,
        org_id=org_id,
        incident_id=incident_id,
        kind="decision_unlinked",
        actor=_actor(principal),
        payload={"decision_id": decision_id},
        event_type="incident.decision_unlinked",
        ledger_payload={"decision_id": decision_id},
        project_id=row["project_id"],
    )
    await _notify(conn, org_id)


async def export_packet(
    conn: DbConnection, principal: Principal, incident_id: uuid.UUID
) -> dict[str, Any]:
    """Build the JSON report packet and ledger its manifest hash."""
    org_id = principal.org_id
    detail = await get_incident(conn, org_id, incident_id)
    decision_ids = [link["decision_id"] for link in detail["links"]]
    decisions = (
        await fetchall(
            conn,
            """
            SELECT decision_id, decision_type, outcome, risk, status, summary,
                   occurred_at, ledger_event_id
            FROM decisions
            WHERE org_id = %s AND decision_id = ANY(%s)
            ORDER BY occurred_at, decision_id
            """,
            (org_id, decision_ids),
        )
        if decision_ids
        else []
    )
    packet: dict[str, Any] = {
        "schema": "veritaslayer.incident_packet.v1",
        "generated_at": isoformat_z(utcnow()),
        "incident": IncidentView.model_validate(detail).model_dump(mode="json"),
        "linked_decisions": [
            {**row, "occurred_at": isoformat_z(row["occurred_at"])} for row in decisions
        ],
    }
    manifest_hash = f"sha256:{sha256_bytes(canonicalize(packet)).hex()}"
    packet["manifest_hash"] = manifest_hash
    await _record(
        conn,
        org_id=org_id,
        incident_id=incident_id,
        kind="exported",
        actor=_actor(principal),
        payload={"manifest_hash": manifest_hash},
        event_type="incident.exported",
        ledger_payload={"manifest_hash": manifest_hash},
        project_id=detail["project_id"],
    )
    await _notify(conn, org_id)
    return packet
