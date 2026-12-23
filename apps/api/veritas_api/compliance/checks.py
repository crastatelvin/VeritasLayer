"""Automated compliance evidence checks over ledger projections.

Each check returns an evidence-observation status (``met``, ``partial`` or
``gap``) with counts, freshness and references. Checks never decide legal
compliance: they report what evidence was observed in the requested period and
make missing evidence explicit as a gap.
"""

from __future__ import annotations

import uuid
from collections import defaultdict
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Literal

from veritas_verify.events import verify_event_chain

from ..db import DbConnection, DbRow, fetchall, fetchone

CheckStatus = Literal["met", "partial", "gap"]


@dataclass(frozen=True)
class CheckResult:
    """One automated evidence observation."""

    status: CheckStatus
    summary: str
    counts: dict[str, int] = field(default_factory=dict)
    references: list[dict[str, str]] = field(default_factory=list)
    observed_at: datetime | None = None


CheckFn = Callable[
    [DbConnection, uuid.UUID, datetime, datetime, datetime],
    Awaitable[CheckResult],
]

_MONTH_DAYS = 180
_EVENT_SCAN_LIMIT = 10_000


def _ref(kind: str, identifier: str, label: str, href: str | None = None) -> dict[str, str]:
    item = {"kind": kind, "id": identifier, "label": label}
    if href is not None:
        item["href"] = href
    return item


async def check_logging_chain(
    conn: DbConnection, org_id: uuid.UUID, start: datetime, end: datetime, now: datetime
) -> CheckResult:
    del now
    agents = await fetchall(
        conn,
        """
        SELECT a.id, a.name, a.version,
               EXISTS (
                   SELECT 1
                   FROM decisions d
                   JOIN environments e ON e.id = d.environment_id
                   WHERE d.org_id = a.org_id
                     AND d.agent_id = a.id
                     AND e.is_production
                     AND d.occurred_at >= %s AND d.occurred_at < %s
               ) AS has_events
        FROM agents a
        WHERE a.org_id = %s AND a.risk_class = 'high'
        ORDER BY a.name, a.version, a.id
        """,
        (start, end, org_id),
    )
    aggregate = await fetchone(
        conn,
        """
        SELECT
            (SELECT count(*) FROM decisions
             WHERE org_id = %s AND occurred_at >= %s AND occurred_at < %s) AS decisions,
            (SELECT count(*) FROM ledger_events
             WHERE org_id = %s AND occurred_at >= %s AND occurred_at < %s) AS ledger_events,
            (SELECT max(occurred_at) FROM decisions
             WHERE org_id = %s AND occurred_at >= %s AND occurred_at < %s) AS fresh_at
        """,
        (org_id, start, end, org_id, start, end, org_id, start, end),
    )
    assert aggregate is not None
    with_events = sum(1 for agent in agents if agent["has_events"])
    counts = {
        "high_risk_agents": len(agents),
        "agents_with_decisions": with_events,
        "decisions": int(aggregate["decisions"]),
        "ledger_events": int(aggregate["ledger_events"]),
    }
    refs = [
        _ref("agent", str(agent["id"]), f"{agent['name']} {agent['version']}")
        for agent in agents[:10]
    ]
    if not agents:
        status: CheckStatus = "gap"
        summary = "No high-risk agents registered; automatic logging cannot be evidenced."
    elif with_events == len(agents):
        status = "met"
        summary = (
            f"All {len(agents)} high-risk agent(s) have production decision events in the period."
        )
    elif with_events > 0:
        status = "partial"
        summary = f"{with_events} of {len(agents)} high-risk agents have production events."
    else:
        status = "gap"
        summary = "High-risk agents are registered but have no production decision events."
    return CheckResult(
        status=status,
        summary=summary,
        counts=counts,
        references=refs,
        observed_at=aggregate["fresh_at"],
    )


async def check_decision_explanations(
    conn: DbConnection, org_id: uuid.UUID, start: datetime, end: datetime, now: datetime
) -> CheckResult:
    del now
    row = await fetchone(
        conn,
        """
        SELECT count(*) AS total,
               count(*) FILTER (
                   WHERE EXISTS (
                       SELECT 1 FROM explanations x
                       WHERE x.org_id = d.org_id AND x.decision_id = d.decision_id
                         AND x.status = 'current'
                   )
               ) AS explained,
               max(d.occurred_at) AS fresh_at
        FROM decisions d
        WHERE d.org_id = %s AND d.risk = 'high'
          AND d.occurred_at >= %s AND d.occurred_at < %s
        """,
        (org_id, start, end),
    )
    assert row is not None
    total = int(row["total"])
    explained = int(row["explained"])
    if total == 0:
        status: CheckStatus = "gap"
        summary = "No high-risk decisions were recorded in the period."
    elif explained == total:
        status = "met"
        summary = f"All {total} high-risk decision(s) have a current explanation."
    elif explained > 0:
        status = "partial"
        summary = f"{explained} of {total} high-risk decisions have a current explanation."
    else:
        status = "gap"
        summary = "High-risk decisions have no current explanation artifacts."
    recent = await fetchall(
        conn,
        """
        SELECT decision_id FROM decisions
        WHERE org_id = %s AND risk = 'high'
          AND occurred_at >= %s AND occurred_at < %s
        ORDER BY occurred_at DESC, id DESC LIMIT 10
        """,
        (org_id, start, end),
    )
    refs = [
        _ref(
            "decision",
            str(item["decision_id"]),
            str(item["decision_id"]),
            f"/decisions/{item['decision_id']}",
        )
        for item in recent
    ]
    return CheckResult(
        status=status,
        summary=summary,
        counts={"high_risk_decisions": total, "explained_decisions": explained},
        references=refs,
        observed_at=row["fresh_at"],
    )


async def check_human_oversight(
    conn: DbConnection, org_id: uuid.UUID, start: datetime, end: datetime, now: datetime
) -> CheckResult:
    del now
    policies = await fetchall(
        conn,
        """
        SELECT p.id, p.name, pv.version
        FROM policy_versions pv
        JOIN policies p ON p.org_id = pv.org_id AND p.id = pv.policy_id
        WHERE pv.org_id = %s AND pv.status = 'active'
          AND pv.spec -> 'then' ->> 'action' = 'require_approval'
        ORDER BY p.name, p.id
        """,
        (org_id,),
    )
    row = await fetchone(
        conn,
        """
        SELECT
            (SELECT count(*) FROM approvals
             WHERE org_id = %s AND created_at >= %s AND created_at < %s) AS requests,
            (SELECT count(*) FROM approval_actions
             WHERE org_id = %s AND action IN ('approved', 'denied', 'expired')
               AND created_at >= %s AND created_at < %s) AS decisions,
            (SELECT max(created_at) FROM approvals
             WHERE org_id = %s AND created_at >= %s AND created_at < %s) AS fresh_at
        """,
        (org_id, start, end, org_id, start, end, org_id, start, end),
    )
    assert row is not None
    requests = int(row["requests"])
    decisions = int(row["decisions"])
    counts = {
        "oversight_policies": len(policies),
        "approval_requests": requests,
        "approval_decisions": decisions,
    }
    refs = [
        _ref("policy", str(p["id"]), str(p["name"]), f"/policies/{p['id']}") for p in policies[:10]
    ]
    approvals = await fetchall(
        conn,
        """
        SELECT id, title FROM approvals
        WHERE org_id = %s AND created_at >= %s AND created_at < %s
        ORDER BY created_at DESC, id DESC LIMIT 10
        """,
        (org_id, start, end),
    )
    refs.extend(
        _ref("approval", str(a["id"]), str(a["title"]), f"/approvals/{a['id']}") for a in approvals
    )
    if not policies and requests == 0:
        status: CheckStatus = "gap"
        summary = "No human-oversight policy or approval request was recorded in the period."
    elif policies and decisions > 0:
        status = "met"
        summary = (
            f"{len(policies)} require_approval policy(ies) active and "
            f"{decisions} human decision(s) recorded."
        )
    elif policies:
        status = "partial"
        summary = "Human-oversight policies are active but no human decision was exercised."
    else:
        status = "partial"
        summary = "Approval requests exist but no active require_approval policy is configured."
    return CheckResult(
        status=status,
        summary=summary,
        counts=counts,
        references=refs[:12],
        observed_at=row["fresh_at"],
    )


async def check_retention_floor(
    conn: DbConnection, org_id: uuid.UUID, start: datetime, end: datetime, now: datetime
) -> CheckResult:
    del start, end, now
    rows = await fetchall(
        conn,
        """
        SELECT p.id, p.name, p.retention_days, p.created_at
        FROM projects p
        WHERE p.org_id = %s
          AND EXISTS (
              SELECT 1 FROM agents a
              WHERE a.org_id = p.org_id AND a.project_id = p.id
                AND a.risk_class = 'high'
          )
        ORDER BY p.name, p.id
        """,
        (org_id,),
    )
    compliant = [row for row in rows if int(row["retention_days"]) >= _MONTH_DAYS]
    counts = {
        "high_risk_projects": len(rows),
        "compliant_projects": len(compliant),
        "minimum_retention_days": min((int(row["retention_days"]) for row in rows), default=0),
    }
    refs = [
        _ref(
            "project",
            str(row["id"]),
            f"{row['name']} ({row['retention_days']} days)",
        )
        for row in rows[:10]
    ]
    fresh = max((row["created_at"] for row in rows), default=None)
    if not rows:
        status: CheckStatus = "gap"
        summary = "No projects with high-risk agents; retention floor cannot be evidenced."
    elif len(compliant) == len(rows):
        status = "met"
        summary = f"All {len(rows)} high-risk project(s) retain evidence for at least 180 days."
    elif compliant:
        status = "partial"
        summary = f"{len(compliant)} of {len(rows)} high-risk projects meet the 180-day floor."
    else:
        status = "gap"
        summary = "No high-risk project meets the 180-day retention floor."
    return CheckResult(
        status=status,
        summary=summary,
        counts=counts,
        references=refs,
        observed_at=fresh,
    )


async def check_post_market_monitoring(
    conn: DbConnection, org_id: uuid.UUID, start: datetime, end: datetime, now: datetime
) -> CheckResult:
    del now
    row = await fetchone(
        conn,
        """
        SELECT
            (SELECT count(*) FROM decisions
             WHERE org_id = %s AND occurred_at >= %s AND occurred_at < %s) AS decisions,
            (SELECT count(*) FROM traces
             WHERE org_id = %s AND started_at >= %s AND started_at < %s) AS traces,
            (SELECT count(*) FROM explanations
             WHERE org_id = %s AND created_at >= %s AND created_at < %s) AS explanations,
            (SELECT count(*) FROM incidents
             WHERE org_id = %s AND created_at >= %s AND created_at < %s) AS incidents,
            (SELECT max(occurred_at) FROM decisions
             WHERE org_id = %s AND occurred_at >= %s AND occurred_at < %s) AS fresh_at
        """,
        (
            org_id,
            start,
            end,
            org_id,
            start,
            end,
            org_id,
            start,
            end,
            org_id,
            start,
            end,
            org_id,
            start,
            end,
        ),
    )
    assert row is not None
    decisions = int(row["decisions"])
    traces = int(row["traces"])
    explanations = int(row["explanations"])
    incidents = int(row["incidents"])
    counts = {
        "decisions": decisions,
        "traces": traces,
        "explanations": explanations,
        "incidents": incidents,
    }
    if decisions == 0:
        status: CheckStatus = "gap"
        summary = "No decision activity was recorded in the period."
    elif traces > 0 and (explanations > 0 or incidents > 0):
        status = "met"
        summary = "Capture and review activity (explanations or incidents) are present."
    else:
        status = "partial"
        summary = "Decision capture is present but review artifacts are missing."
    recent = await fetchall(
        conn,
        """
        SELECT decision_id FROM decisions
        WHERE org_id = %s AND occurred_at >= %s AND occurred_at < %s
        ORDER BY occurred_at DESC, id DESC LIMIT 5
        """,
        (org_id, start, end),
    )
    refs = [
        _ref(
            "decision",
            str(item["decision_id"]),
            str(item["decision_id"]),
            f"/decisions/{item['decision_id']}",
        )
        for item in recent
    ]
    return CheckResult(
        status=status,
        summary=summary,
        counts=counts,
        references=refs,
        observed_at=row["fresh_at"],
    )


async def check_incident_reporting(
    conn: DbConnection, org_id: uuid.UUID, start: datetime, end: datetime, now: datetime
) -> CheckResult:
    rows = await fetchall(
        conn,
        """
        SELECT id, title, status, awareness_at, deadline_at, created_at
        FROM incidents
        WHERE org_id = %s AND reportable
          AND created_at >= %s AND created_at < %s
        ORDER BY created_at DESC, id DESC
        """,
        (org_id, start, end),
    )
    exported = await fetchone(
        conn,
        """
        SELECT count(*) AS count FROM ledger_events
        WHERE org_id = %s AND event_type = 'incident.exported'
          AND occurred_at >= %s AND occurred_at < %s
        """,
        (org_id, start, end),
    )
    assert exported is not None
    with_deadline = sum(1 for row in rows if row["deadline_at"] is not None)
    overdue = sum(
        1
        for row in rows
        if row["deadline_at"] is not None
        and row["deadline_at"] < now
        and row["status"] not in ("reported", "closed")
    )
    missing = len(rows) - with_deadline
    counts = {
        "reportable_incidents": len(rows),
        "with_deadline": with_deadline,
        "missing_deadline": missing,
        "overdue_unresolved": overdue,
        "exported_packets": int(exported["count"]),
    }
    refs = [
        _ref(
            "incident",
            str(row["id"]),
            str(row["title"]),
            f"/incidents/{row['id']}",
        )
        for row in rows[:10]
    ]
    fresh = max((row["created_at"] for row in rows), default=None)
    if not rows:
        status: CheckStatus = "gap"
        summary = "No reportable incidents were registered in the period."
    elif missing == len(rows):
        status = "gap"
        summary = "Reportable incidents are missing awareness times or deadlines."
    elif missing > 0 or overdue > 0:
        status = "partial"
        summary = f"{missing} incident(s) missing a deadline; {overdue} overdue and unresolved."
    else:
        status = "met"
        summary = f"All {len(rows)} reportable incident(s) have deadlines and are not overdue."
    return CheckResult(
        status=status,
        summary=summary,
        counts=counts,
        references=refs,
        observed_at=fresh,
    )


async def check_risk_inventory(
    conn: DbConnection, org_id: uuid.UUID, start: datetime, end: datetime, now: datetime
) -> CheckResult:
    del now
    rows = await fetchall(
        conn,
        """
        SELECT a.id, a.name, a.version,
               EXISTS (
                   SELECT 1 FROM decisions d
                   WHERE d.org_id = a.org_id AND d.agent_id = a.id
                     AND d.occurred_at >= %s AND d.occurred_at < %s
               ) AS has_decisions,
               a.created_at
        FROM agents a
        WHERE a.org_id = %s AND a.risk_class IN ('high', 'unacceptable')
        ORDER BY a.name, a.version, a.id
        """,
        (start, end, org_id),
    )
    with_decisions = sum(1 for row in rows if row["has_decisions"])
    counts = {
        "high_risk_agents": len(rows),
        "agents_with_decisions": with_decisions,
    }
    refs = [_ref("agent", str(row["id"]), f"{row['name']} {row['version']}") for row in rows[:10]]
    fresh = max((row["created_at"] for row in rows), default=None)
    if not rows:
        status: CheckStatus = "gap"
        summary = "No high-risk or unacceptable agents are inventoried."
    elif with_decisions == len(rows):
        status = "met"
        summary = f"All {len(rows)} high-risk agent(s) map to recorded decisions in the period."
    elif with_decisions > 0:
        status = "partial"
        summary = f"{with_decisions} of {len(rows)} high-risk agents map to decisions."
    else:
        status = "gap"
        summary = "High-risk agents are inventoried but none map to decisions in the period."
    return CheckResult(
        status=status,
        summary=summary,
        counts=counts,
        references=refs,
        observed_at=fresh,
    )


async def check_policy_governance(
    conn: DbConnection, org_id: uuid.UUID, start: datetime, end: datetime, now: datetime
) -> CheckResult:
    del now
    active = await fetchall(
        conn,
        """
        SELECT p.id, p.name, pv.version, pv.activated_at
        FROM policy_versions pv
        JOIN policies p ON p.org_id = pv.org_id AND p.id = pv.policy_id
        WHERE pv.org_id = %s AND pv.status = 'active'
        ORDER BY p.name, p.id
        """,
        (org_id,),
    )
    row = await fetchone(
        conn,
        """
        SELECT
            (SELECT count(*) FROM policy_evaluations
             WHERE org_id = %s AND created_at >= %s AND created_at < %s) AS evaluations,
            (SELECT count(*) FROM policy_versions
             WHERE org_id = %s AND activated_at >= %s AND activated_at < %s) AS activated,
            (SELECT max(created_at) FROM policy_evaluations
             WHERE org_id = %s AND created_at >= %s AND created_at < %s) AS fresh_at
        """,
        (org_id, start, end, org_id, start, end, org_id, start, end),
    )
    assert row is not None
    evaluations = int(row["evaluations"])
    counts = {
        "active_policies": len(active),
        "activated_in_period": int(row["activated"]),
        "policy_evaluations": evaluations,
    }
    refs = [
        _ref("policy", str(p["id"]), f"{p['name']} v{p['version']}", f"/policies/{p['id']}")
        for p in active[:10]
    ]
    if not active:
        status: CheckStatus = "gap"
        summary = "No active policy version exists; governance lifecycle cannot be evidenced."
    elif evaluations > 0:
        status = "met"
        summary = (
            f"{len(active)} active policy version(s) and {evaluations} evaluation(s) recorded."
        )
    else:
        status = "partial"
        summary = "Active policy versions exist but no evaluation was recorded in the period."
    return CheckResult(
        status=status,
        summary=summary,
        counts=counts,
        references=refs,
        observed_at=row["fresh_at"],
    )


async def check_monitoring_metrics(
    conn: DbConnection, org_id: uuid.UUID, start: datetime, end: datetime, now: datetime
) -> CheckResult:
    del now
    row = await fetchone(
        conn,
        """
        SELECT
            (SELECT count(*) FROM decisions
             WHERE org_id = %s AND occurred_at >= %s AND occurred_at < %s) AS decisions,
            (SELECT count(*) FROM explanations
             WHERE org_id = %s AND created_at >= %s AND created_at < %s) AS explanations,
            (SELECT count(*) FROM policy_evaluations
             WHERE org_id = %s AND created_at >= %s AND created_at < %s) AS evaluations,
            (SELECT count(*) FROM traces
             WHERE org_id = %s AND status = 'error'
               AND started_at >= %s AND started_at < %s) AS error_traces,
            (SELECT max(occurred_at) FROM decisions
             WHERE org_id = %s AND occurred_at >= %s AND occurred_at < %s) AS fresh_at
        """,
        (
            org_id,
            start,
            end,
            org_id,
            start,
            end,
            org_id,
            start,
            end,
            org_id,
            start,
            end,
            org_id,
            start,
            end,
        ),
    )
    assert row is not None
    decisions = int(row["decisions"])
    explanations = int(row["explanations"])
    evaluations = int(row["evaluations"])
    counts = {
        "decisions": decisions,
        "explanations": explanations,
        "policy_evaluations": evaluations,
        "error_traces": int(row["error_traces"]),
    }
    if decisions == 0:
        status: CheckStatus = "gap"
        summary = "No decision activity was recorded in the period."
    elif explanations > 0 or evaluations > 0:
        status = "met"
        summary = "Decision capture and explanation or policy-evaluation evidence are present."
    else:
        status = "partial"
        summary = "Decision capture is present; no explanation or policy evaluation was recorded."
    return CheckResult(
        status=status,
        summary=summary,
        counts=counts,
        observed_at=row["fresh_at"],
    )


async def check_chain_integrity(
    conn: DbConnection, org_id: uuid.UUID, start: datetime, end: datetime, now: datetime
) -> CheckResult:
    del now
    aggregate = await fetchone(
        conn,
        """
        SELECT count(*) AS events, count(DISTINCT stream_id) AS streams,
               max(occurred_at) AS fresh_at
        FROM ledger_events
        WHERE org_id = %s AND occurred_at >= %s AND occurred_at < %s
        """,
        (org_id, start, end),
    )
    assert aggregate is not None
    events = int(aggregate["events"])
    checkpoints = await fetchone(
        conn,
        """
        SELECT count(*) AS count FROM ledger_checkpoints
        WHERE org_id = %s AND created_at >= %s AND created_at < %s
        """,
        (org_id, start, end),
    )
    assert checkpoints is not None
    rows = await fetchall(
        conn,
        """
        SELECT stream_id, seq, envelope
        FROM ledger_events
        WHERE org_id = %s AND occurred_at >= %s AND occurred_at < %s
        ORDER BY stream_id, seq
        LIMIT %s
        """,
        (org_id, start, end, _EVENT_SCAN_LIMIT + 1),
    )
    truncated = len(rows) > _EVENT_SCAN_LIMIT
    rows = rows[:_EVENT_SCAN_LIMIT]
    grouped: dict[str, list[DbRow]] = defaultdict(list)
    for row in rows:
        grouped[str(row["stream_id"])].append(row)
    errors: list[str] = []
    for stream_id, stream_rows in grouped.items():
        first = stream_rows[0]
        first_seq = int(first["seq"])
        envelopes: list[dict[str, Any]] = [row["envelope"] for row in stream_rows]
        expected_prev = None
        if first_seq > 1:
            prior = await fetchone(
                conn,
                """
                SELECT event_hash FROM ledger_events
                WHERE org_id = %s AND stream_id = %s AND seq = %s
                """,
                (org_id, stream_id, first_seq - 1),
            )
            if prior is None:
                errors.append(f"{stream_id}: missing event before seq {first_seq}")
            else:
                expected_prev = prior["event_hash"]
        errors.extend(
            f"{stream_id}: {error}"
            for error in verify_event_chain(
                envelopes,
                expected_prev_hash=expected_prev,
                expected_start_seq=first_seq,
            )
        )
    counts = {
        "events": events,
        "streams": int(aggregate["streams"]),
        "checkpoints": int(checkpoints["count"]),
        "chain_errors": len(errors),
    }
    refs = [_ref("stream", stream_id, stream_id) for stream_id in sorted(grouped)[:10]]
    if events == 0:
        status: CheckStatus = "gap"
        summary = "No ledger events were recorded in the period."
    elif errors:
        status = "gap"
        summary = f"Ledger chain verification reported {len(errors)} error(s) in the period."
    elif truncated:
        status = "partial"
        summary = (
            f"Chain verified for a bounded sample of {_EVENT_SCAN_LIMIT} events; "
            "reduce the period for full verification."
        )
    else:
        status = "met"
        summary = (
            f"Verified {events} event(s) across {int(aggregate['streams'])} stream(s) "
            "without chain errors."
        )
    return CheckResult(
        status=status,
        summary=summary,
        counts=counts,
        references=refs,
        observed_at=aggregate["fresh_at"],
    )


async def check_access_audit(
    conn: DbConnection, org_id: uuid.UUID, start: datetime, end: datetime, now: datetime
) -> CheckResult:
    del now
    row = await fetchone(
        conn,
        """
        SELECT count(*) AS events,
               count(DISTINCT envelope -> 'payload_inline' ->> 'action') AS actions,
               max(occurred_at) AS fresh_at
        FROM ledger_events
        WHERE org_id = %s AND stream_id = 'access' AND event_type = 'access.logged'
          AND occurred_at >= %s AND occurred_at < %s
        """,
        (org_id, start, end),
    )
    assert row is not None
    events = int(row["events"])
    if events > 0:
        status: CheckStatus = "met"
        summary = (
            f"{events} access event(s) across {int(row['actions'])} action(s) recorded "
            "in the access stream."
        )
    else:
        status = "gap"
        summary = "No access.logged events were recorded in the period."
    recent = await fetchall(
        conn,
        """
        SELECT event_id, stream_id, seq, occurred_at FROM ledger_events
        WHERE org_id = %s AND stream_id = 'access' AND event_type = 'access.logged'
          AND occurred_at >= %s AND occurred_at < %s
        ORDER BY occurred_at DESC, seq DESC LIMIT 5
        """,
        (org_id, start, end),
    )
    refs = [
        _ref("event", str(item["event_id"]), f"access event {item['event_id']}") for item in recent
    ]
    return CheckResult(
        status=status,
        summary=summary,
        counts={"access_events": events, "distinct_actions": int(row["actions"])},
        references=refs,
        observed_at=row["fresh_at"],
    )


async def check_checkpoint_coverage(
    conn: DbConnection, org_id: uuid.UUID, start: datetime, end: datetime, now: datetime
) -> CheckResult:
    del now
    rows = await fetchall(
        conn,
        """
        WITH heads AS (
            SELECT stream_id, max(seq) AS head_seq, count(*) AS event_count
            FROM ledger_events
            WHERE org_id = %s AND occurred_at >= %s AND occurred_at < %s
            GROUP BY stream_id
        )
        SELECT h.stream_id, h.head_seq, h.event_count,
               COALESCE((
                   SELECT max(cp.to_seq) FROM ledger_checkpoints cp
                   WHERE cp.org_id = %s AND cp.stream_id = h.stream_id
               ), 0) AS checkpointed_seq
        FROM heads h
        ORDER BY h.stream_id
        """,
        (org_id, start, end, org_id),
    )
    checkpoints = await fetchone(
        conn,
        """
        SELECT count(*) AS count, max(created_at) AS fresh_at FROM ledger_checkpoints
        WHERE org_id = %s AND created_at >= %s AND created_at < %s
        """,
        (org_id, start, end),
    )
    assert checkpoints is not None
    covered = sum(1 for row in rows if int(row["checkpointed_seq"]) >= int(row["head_seq"]))
    counts = {
        "streams": len(rows),
        "covered_streams": covered,
        "checkpoints": int(checkpoints["count"]),
    }
    refs = [
        _ref(
            "stream",
            str(row["stream_id"]),
            f"{row['stream_id']} (head {row['head_seq']}, checkpoint {row['checkpointed_seq']})",
        )
        for row in rows[:10]
    ]
    if not rows:
        status: CheckStatus = "gap"
        summary = "No ledger streams had events in the period."
    elif covered == len(rows):
        status = "met"
        summary = f"All {len(rows)} stream(s) with period events are covered by a checkpoint."
    elif covered > 0:
        status = "partial"
        summary = f"{covered} of {len(rows)} streams with period events are checkpointed."
    else:
        status = "gap"
        summary = "No stream with period events is covered by a checkpoint."
    fresh = checkpoints["fresh_at"]
    return CheckResult(
        status=status,
        summary=summary,
        counts=counts,
        references=refs,
        observed_at=fresh,
    )


CHECKS: dict[str, CheckFn] = {
    "logging_chain": check_logging_chain,
    "decision_explanations": check_decision_explanations,
    "human_oversight": check_human_oversight,
    "retention_floor": check_retention_floor,
    "post_market_monitoring": check_post_market_monitoring,
    "incident_reporting": check_incident_reporting,
    "risk_inventory": check_risk_inventory,
    "policy_governance": check_policy_governance,
    "monitoring_metrics": check_monitoring_metrics,
    "chain_integrity": check_chain_integrity,
    "access_audit": check_access_audit,
    "checkpoint_coverage": check_checkpoint_coverage,
}

AUTOMATION_KEYS = frozenset(CHECKS)
