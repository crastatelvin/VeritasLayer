"""SQL for decision read APIs. Every query is org-scoped and runs under forced RLS."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from ..db import DbConnection, DbRow, fetchall, fetchone


async def list_decisions(
    conn: DbConnection,
    org_id: uuid.UUID,
    *,
    limit: int,
    after: tuple[datetime, uuid.UUID] | None,
    project_id: uuid.UUID | None,
    agent_id: uuid.UUID | None,
    status: str | None,
    risk: str | None,
    outcome: str | None,
    decision_type: str | None,
    trace_id: str | None,
) -> list[DbRow]:
    # Build only the predicates that were actually supplied. A generic
    # prepared plan for "(%s IS NULL OR col = %s)" cannot turn the filter into
    # an index condition, so it scans the whole tenant hot window before
    # ordering (measured ~250 ms on 100k rows). Static column names plus bound
    # parameters keep this parameterized and let the composite indexes serve
    # the keyset order directly.
    clauses = ["org_id = %s"]
    params: list[Any] = [org_id]
    for column, value in (
        ("project_id", project_id),
        ("agent_id", agent_id),
        ("status", status),
        ("risk", risk),
        ("outcome", outcome),
        ("decision_type", decision_type),
        ("trace_id", trace_id),
    ):
        if value is not None:
            clauses.append(f"{column} = %s")
            params.append(value)
    if after is not None:
        clauses.append("(occurred_at, id) < (%s, %s)")
        params.extend(after)
    params.append(limit)
    where = " AND ".join(clauses)
    return await fetchall(
        conn,
        f"""
        SELECT id, decision_id, decision_type, outcome, risk, status, summary, project_id,
               agent_id, trace_id, ledger_event_id, occurred_at, created_at
        FROM decisions
        WHERE {where}
        ORDER BY occurred_at DESC, id DESC
        LIMIT %s
        """,  # noqa: S608 - clauses use static column names and %s parameters
        tuple(params),
    )


async def get_decision(conn: DbConnection, org_id: uuid.UUID, decision_id: str) -> DbRow | None:
    return await fetchone(
        conn,
        """
        SELECT id, decision_id, decision_type, outcome, risk, status, summary, project_id,
               agent_id, trace_id, ledger_event_id, occurred_at, created_at,
               subject_ref_hash, attributes
        FROM decisions
        WHERE org_id = %s AND decision_id = %s
        """,
        (org_id, decision_id),
    )


async def get_decision_evidence(
    conn: DbConnection, org_id: uuid.UUID, decision_id: str
) -> list[DbRow]:
    return await fetchall(
        conn,
        """
        SELECT kind, label, content_ref, content_hash, source_event_id, created_at
        FROM decision_evidence
        WHERE org_id = %s AND decision_id = %s
        ORDER BY created_at, id
        """,
        (org_id, decision_id),
    )


async def get_trace(conn: DbConnection, org_id: uuid.UUID, trace_id: str) -> DbRow | None:
    return await fetchone(
        conn,
        """
        SELECT trace_id, name, status, started_at, ended_at, attributes
        FROM traces
        WHERE org_id = %s AND trace_id = %s
        """,
        (org_id, trace_id),
    )


async def get_spans(conn: DbConnection, org_id: uuid.UUID, trace_id: str) -> list[DbRow]:
    return await fetchall(
        conn,
        """
        SELECT span_id, parent_span_id, kind, name, status, started_at, ended_at, attributes
        FROM spans
        WHERE org_id = %s AND trace_id = %s
        ORDER BY started_at, span_id
        """,
        (org_id, trace_id),
    )


async def get_trace_events(conn: DbConnection, org_id: uuid.UUID, trace_id: str) -> list[DbRow]:
    return await fetchall(
        conn,
        """
        SELECT global_seq, event_id, event_type, stream_id, seq, occurred_at, received_at,
               trace_id, span_id, actor, envelope -> 'decision' AS decision
        FROM ledger_events
        WHERE org_id = %s AND trace_id = %s
        ORDER BY global_seq
        """,
        (org_id, trace_id),
    )
