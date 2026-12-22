"""Approval queue: request, decide, cancel, escalate and expire.

An approval is a human-oversight record. It can be created from a
``require_approval`` policy result (by the worker), by API or manually.
Approvers decide with a written reason; each vote is appended to
``approval_actions`` with an Ed25519 attestation over a canonical record, and
``approval.requested`` / ``approval.decided`` / ``approval.escalated`` events
are mirrored into the governance ledger stream.

Separation of duties is enforced here: the requester cannot decide their own
approval, the required role (or Owner/Admin) is required, a person can approve
an approval only once, and a final approval cannot be decided twice. SLA timers
are durable delayed jobs: escalation at half of the SLA adds the escalation
role, expiry applies ``on_timeout`` (default deny) as the system actor.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, cast

from psycopg.types.json import Jsonb

from veritas_verify.canonical import canonicalize, format_hash, sha256_bytes

from ..db import DbConnection, DbRow, execute, fetchall, fetchone
from ..errors import Conflict, Forbidden, NotFound
from ..identity.dependencies import Principal, principal_creator_id
from ..jobs.queue import enqueue
from ..ledger.access import append_inline_event, default_project_id
from ..ledger.checkpoints import org_signer
from ..log import get_logger
from ..settings import Settings
from ..timeutil import isoformat_z, utcnow
from .schemas import ApprovalCreateRequest, ApprovalDecideRequest

APPROVAL_REQUEST = "approval.request"
APPROVAL_SLA = "approval.sla"
APPROVAL_CHANNEL = "approval.changed"
ATTESTATION_DOMAIN = b"vl:approval:v1\n"
_ESCALATION_FRACTION = 0.5

_log = get_logger("approvals")


def attestation_message(payload: dict[str, Any]) -> bytes:
    """Domain-separated JCS bytes covered by an approval attestation signature."""
    return ATTESTATION_DOMAIN + canonicalize(payload)


def _actor(principal: Principal) -> dict[str, str]:
    if principal.kind == "api_key":
        return {"type": "api_key", "id": str(principal.api_key_id)}
    return {"type": "user", "id": str(principal.user_id)}


async def _attest(
    conn: DbConnection,
    settings: Settings,
    org_id: uuid.UUID,
    payload: dict[str, Any],
) -> tuple[str, uuid.UUID, dict[str, Any]]:
    """Sign a canonical decision record and return (signature hex, key id, payload)."""
    signer = await org_signer(conn, settings, org_id)
    signed = {**payload, "signing_key_id": signer.key_id, "algorithm": signer.algorithm}
    signature = signer.sign(attestation_message(signed))
    return signature.hex(), uuid.UUID(signer.key_id), signed


async def _notify_changed(conn: DbConnection, org_id: uuid.UUID) -> None:
    await fetchone(conn, "SELECT pg_notify(%s, %s)", (APPROVAL_CHANNEL, str(org_id)))


async def _set_decision_status(
    conn: DbConnection, org_id: uuid.UUID, decision_id: str | None, status: str
) -> None:
    if decision_id is None:
        return
    await execute(
        conn,
        "UPDATE decisions SET status = %s WHERE org_id = %s AND decision_id = %s",
        (status, org_id, decision_id),
    )


async def _append_action(
    conn: DbConnection,
    *,
    org_id: uuid.UUID,
    approval_id: uuid.UUID,
    action: str,
    actor_type: str,
    actor_id: str | None,
    reason: str | None = None,
    reason_hash: bytes | None = None,
    attestation: str | None = None,
    attestation_key_id: uuid.UUID | None = None,
    attestation_payload: dict[str, Any] | None = None,
    ledger_event_id: str | None = None,
) -> None:
    await execute(
        conn,
        """
        INSERT INTO approval_actions (
            org_id, approval_id, action, actor_type, actor_id, reason, reason_hash,
            attestation, attestation_key_id, attestation_payload, ledger_event_id
        ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
        """,
        (
            org_id,
            approval_id,
            action,
            actor_type,
            actor_id,
            reason,
            reason_hash,
            attestation,
            attestation_key_id,
            Jsonb(attestation_payload) if attestation_payload is not None else None,
            ledger_event_id,
        ),
    )


async def _detail(conn: DbConnection, org_id: uuid.UUID, approval_id: uuid.UUID) -> dict[str, Any]:
    row = await fetchone(
        conn, "SELECT * FROM approvals WHERE org_id = %s AND id = %s", (org_id, approval_id)
    )
    if row is None:
        raise NotFound("Approval not found")
    actions = await fetchall(
        conn,
        """
        SELECT id, action, actor_type, actor_id, reason, attestation,
               attestation_key_id, created_at
        FROM approval_actions
        WHERE org_id = %s AND approval_id = %s
        ORDER BY created_at, id
        """,
        (org_id, approval_id),
    )
    return {**row, "actions": actions}


async def request_approval(
    conn: DbConnection,
    *,
    org_id: uuid.UUID,
    project_id: uuid.UUID,
    title: str,
    required_role: str,
    actor: dict[str, str],
    decision_id: str | None = None,
    summary: str | None = None,
    policy_id: str | None = None,
    policy_version_id: uuid.UUID | None = None,
    evaluation_id: str | None = None,
    required_approvals: int = 1,
    require_separate_requester: bool = True,
    escalation_role: str | None = None,
    assignee_id: uuid.UUID | None = None,
    requester_id: uuid.UUID | None = None,
    on_timeout: str = "deny",
    sla_minutes: int = 60,
) -> DbRow:
    """Create a pending approval (idempotent per evaluation+policy) and its timers."""
    row = await fetchone(
        conn,
        """
        INSERT INTO approvals (
            org_id, project_id, decision_id, policy_id, policy_version_id, evaluation_id,
            title, summary, required_role, escalation_role, assignee_id, requester_id,
            require_separate_requester, on_timeout, required_approvals,
            due_at, escalation_at
        ) VALUES (
            %s, %s, %s, %s, %s, %s,
            %s, %s, %s, %s, %s, %s,
            %s, %s, %s,
            now() + make_interval(mins => %s),
            CASE WHEN %s::text IS NULL THEN NULL
                 ELSE now() + make_interval(secs => %s) END
        )
        ON CONFLICT (org_id, evaluation_id, policy_id) DO NOTHING
        RETURNING *
        """,
        (
            org_id,
            project_id,
            decision_id,
            policy_id,
            policy_version_id,
            evaluation_id,
            title,
            summary,
            required_role,
            escalation_role,
            assignee_id,
            requester_id,
            require_separate_requester,
            on_timeout,
            required_approvals,
            sla_minutes,
            escalation_role,
            sla_minutes * 60 * _ESCALATION_FRACTION,
        ),
    )
    if row is None:  # idempotent replay for the same evaluation + policy
        existing = await fetchone(
            conn,
            "SELECT * FROM approvals WHERE org_id = %s AND evaluation_id = %s AND policy_id = %s",
            (org_id, evaluation_id, policy_id),
        )
        assert existing is not None
        return existing

    approval_id = cast(uuid.UUID, row["id"])
    receipt = await append_inline_event(
        conn,
        org_id=org_id,
        project_id=project_id,
        stream_id="governance",
        event_type="approval.requested",
        actor=actor,
        payload_inline={
            "approval_id": str(approval_id),
            "policy_id": policy_id,
            "decision_id": decision_id,
            "required_role": required_role,
            "required_approvals": required_approvals,
            "due_at": isoformat_z(row["due_at"]),
        },
    )
    await _append_action(
        conn,
        org_id=org_id,
        approval_id=approval_id,
        action="requested",
        actor_type=actor["type"],
        actor_id=actor["id"],
        ledger_event_id=str(receipt["event_id"]),
    )
    await _set_decision_status(conn, org_id, decision_id, "pending_review")
    await enqueue(
        conn,
        APPROVAL_SLA,
        {"org_id": str(org_id), "approval_id": str(approval_id), "kind": "expire"},
        run_at=cast(datetime, row["due_at"]),
    )
    if row["escalation_at"] is not None:
        await enqueue(
            conn,
            APPROVAL_SLA,
            {"org_id": str(org_id), "approval_id": str(approval_id), "kind": "escalate"},
            run_at=cast(datetime, row["escalation_at"]),
        )
    await _notify_changed(conn, org_id)
    return row


async def create_approval(
    conn: DbConnection, principal: Principal, payload: ApprovalCreateRequest
) -> dict[str, Any]:
    """Manual/API approval request for an existing decision or free-standing review."""
    org_id = principal.org_id
    project_id = principal.project_id
    if payload.project_id is not None:
        project_id = payload.project_id
    if payload.decision_id is not None:
        decision = await fetchone(
            conn,
            "SELECT project_id FROM decisions WHERE org_id = %s AND decision_id = %s",
            (org_id, payload.decision_id),
        )
        if decision is None:
            raise NotFound("Decision not found")
        if project_id is not None and decision["project_id"] != project_id:
            raise NotFound("Decision not found")
        project_id = cast(uuid.UUID, decision["project_id"])
    if project_id is None:
        project_id = await default_project_id(conn, org_id)
    else:
        project = await fetchone(
            conn,
            "SELECT 1 AS ok FROM projects WHERE org_id = %s AND id = %s",
            (org_id, project_id),
        )
        if project is None:
            raise NotFound("Project not found")

    row = await request_approval(
        conn,
        org_id=org_id,
        project_id=project_id,
        title=payload.title,
        required_role=payload.required_role,
        actor=_actor(principal),
        decision_id=payload.decision_id,
        summary=payload.summary,
        required_approvals=payload.required_approvals,
        require_separate_requester=payload.require_separate_requester,
        escalation_role=payload.escalation_role,
        assignee_id=payload.assignee_id,
        requester_id=principal_creator_id(principal),
        on_timeout=payload.on_timeout,
        sla_minutes=payload.sla_minutes,
    )
    return await _detail(conn, org_id, cast(uuid.UUID, row["id"]))


async def list_approvals(
    conn: DbConnection,
    org_id: uuid.UUID,
    *,
    status: str | None,
    decision_id: str | None,
    limit: int,
    after: tuple[datetime, uuid.UUID] | None,
) -> list[DbRow]:
    cursor_ts, cursor_id = after if after is not None else (None, None)
    return await fetchall(
        conn,
        """
        SELECT * FROM approvals
        WHERE org_id = %s
          AND (%s::text IS NULL OR status = %s)
          AND (%s::text IS NULL OR decision_id = %s)
          AND (%s::timestamptz IS NULL OR (created_at, id) < (%s, %s))
        ORDER BY created_at DESC, id DESC
        LIMIT %s
        """,
        (
            org_id,
            status,
            status,
            decision_id,
            decision_id,
            cursor_ts,
            cursor_ts,
            cursor_id,
            limit,
        ),
    )


async def get_approval(
    conn: DbConnection, org_id: uuid.UUID, approval_id: uuid.UUID
) -> dict[str, Any]:
    return await _detail(conn, org_id, approval_id)


async def decide_approval(
    conn: DbConnection,
    settings: Settings,
    principal: Principal,
    approval_id: uuid.UUID,
    payload: ApprovalDecideRequest,
) -> dict[str, Any]:
    """Record one approver vote; the last required approval finalizes the request."""
    org_id = principal.org_id
    user_id = principal.user_id
    if user_id is None:  # pragma: no cover - session principals always have a user
        raise Forbidden("approval decisions require a signed-in user")
    row = await fetchone(
        conn,
        "SELECT * FROM approvals WHERE org_id = %s AND id = %s FOR UPDATE",
        (org_id, approval_id),
    )
    if row is None:
        raise NotFound("Approval not found")
    if row["status"] != "pending":
        raise Conflict(f"approval is already {row['status']}")
    if (
        row["require_separate_requester"]
        and row["requester_id"] is not None
        and user_id == row["requester_id"]
    ):
        raise Forbidden("separation of duties: the requester cannot decide this approval")
    if principal.role not in ("owner", "admin") and principal.role != row["required_role"]:
        raise Forbidden(f"approval requires the {row['required_role']!r} role")
    if (
        row["assignee_id"] is not None
        and user_id != row["assignee_id"]
        and principal.role not in ("owner", "admin")
    ):
        raise Forbidden("this approval is assigned to another approver")

    if payload.decision == "approve":
        already = await fetchone(
            conn,
            """
            SELECT 1 AS ok FROM approval_actions
            WHERE approval_id = %s AND actor_id = %s AND action = 'approved'
            """,
            (approval_id, str(user_id)),
        )
        if already is not None:
            raise Conflict("you have already approved this approval")

    count = int(row["approval_count"])
    if payload.decision == "approve":
        count += 1
        final = count >= int(row["required_approvals"])
        status = "approved" if final else "pending"
    else:
        final = True
        status = "denied"
    decided_at = utcnow()
    updated = await fetchone(
        conn,
        """
        UPDATE approvals SET
            approval_count = %s,
            status = %s,
            decided_at = CASE WHEN %s THEN %s ELSE decided_at END,
            decided_by = CASE WHEN %s THEN %s ELSE decided_by END,
            updated_at = now()
        WHERE id = %s
        RETURNING *
        """,
        (count, status, final, decided_at, final, user_id, approval_id),
    )
    assert updated is not None

    reason_hash = sha256_bytes(payload.reason.encode())
    action = "approved" if payload.decision == "approve" else "denied"
    attestation_payload: dict[str, Any] = {
        "approval_id": str(approval_id),
        "org_id": str(org_id),
        "decision_id": row["decision_id"],
        "policy_id": row["policy_id"],
        "action": action,
        "actor": f"user:{user_id}",
        "reason_hash": format_hash(reason_hash),
        "approval_count": count,
        "required_approvals": int(row["required_approvals"]),
        "final_status": status,
        "decided_at": isoformat_z(decided_at),
    }
    attestation, key_id, signed = await _attest(conn, settings, org_id, attestation_payload)
    receipt = await append_inline_event(
        conn,
        org_id=org_id,
        project_id=cast(uuid.UUID, row["project_id"]),
        stream_id="governance",
        event_type="approval.decided",
        actor={"type": "user", "id": str(user_id)},
        payload_inline={
            "approval_id": str(approval_id),
            "decision": action,
            "approval_count": count,
            "required_approvals": int(row["required_approvals"]),
            "final_status": status,
            "reason_hash": format_hash(reason_hash),
            "attestation_key_id": str(key_id),
        },
    )
    await _append_action(
        conn,
        org_id=org_id,
        approval_id=approval_id,
        action=action,
        actor_type="user",
        actor_id=str(user_id),
        reason=payload.reason,
        reason_hash=reason_hash,
        attestation=attestation,
        attestation_key_id=key_id,
        attestation_payload=signed,
        ledger_event_id=str(receipt["event_id"]),
    )
    if final:
        await _set_decision_status(
            conn,
            org_id,
            row["decision_id"],
            "approved" if status == "approved" else "denied",
        )
    await _notify_changed(conn, org_id)
    return await _detail(conn, org_id, approval_id)


async def cancel_approval(
    conn: DbConnection,
    principal: Principal,
    approval_id: uuid.UUID,
    reason: str,
) -> dict[str, Any]:
    """Cancel a pending approval (requester or Owner/Admin only)."""
    org_id = principal.org_id
    row = await fetchone(
        conn,
        "SELECT * FROM approvals WHERE org_id = %s AND id = %s FOR UPDATE",
        (org_id, approval_id),
    )
    if row is None:
        raise NotFound("Approval not found")
    if row["status"] != "pending":
        raise Conflict(f"approval is already {row['status']}")
    if principal.role not in ("owner", "admin") and principal.user_id != row["requester_id"]:
        raise Forbidden("only the requester or an Owner/Admin can cancel this approval")
    await execute(
        conn,
        """
        UPDATE approvals
        SET status = 'cancelled', decided_at = now(), updated_at = now()
        WHERE id = %s
        """,
        (approval_id,),
    )
    receipt = await append_inline_event(
        conn,
        org_id=org_id,
        project_id=cast(uuid.UUID, row["project_id"]),
        stream_id="governance",
        event_type="approval.cancelled",
        actor=_actor(principal),
        payload_inline={
            "approval_id": str(approval_id),
            "reason_hash": format_hash(sha256_bytes(reason.encode())),
        },
    )
    await _append_action(
        conn,
        org_id=org_id,
        approval_id=approval_id,
        action="cancelled",
        actor_type="user",
        actor_id=str(principal.user_id),
        reason=reason,
        reason_hash=sha256_bytes(reason.encode()),
        ledger_event_id=str(receipt["event_id"]),
    )
    await _set_decision_status(conn, org_id, row["decision_id"], "recorded")
    await _notify_changed(conn, org_id)
    return await _detail(conn, org_id, approval_id)


async def escalate_approval(conn: DbConnection, org_id: uuid.UUID, approval_id: uuid.UUID) -> None:
    """SLA escalation: widen the approver pool to the escalation role."""
    row = await fetchone(
        conn,
        "SELECT * FROM approvals WHERE org_id = %s AND id = %s FOR UPDATE",
        (org_id, approval_id),
    )
    if row is None or row["status"] != "pending" or row["escalated_at"] is not None:
        return
    previous_role = str(row["required_role"])
    escalated_role = str(row["escalation_role"] or previous_role)
    await execute(
        conn,
        """
        UPDATE approvals
        SET required_role = %s, escalated_at = now(), updated_at = now()
        WHERE id = %s
        """,
        (escalated_role, approval_id),
    )
    receipt = await append_inline_event(
        conn,
        org_id=org_id,
        project_id=cast(uuid.UUID, row["project_id"]),
        stream_id="governance",
        event_type="approval.escalated",
        actor={"type": "system", "id": "vl-worker"},
        payload_inline={
            "approval_id": str(approval_id),
            "previous_role": previous_role,
            "required_role": escalated_role,
        },
    )
    await _append_action(
        conn,
        org_id=org_id,
        approval_id=approval_id,
        action="escalated",
        actor_type="system",
        actor_id="vl-worker",
        reason="sla_escalation",
        ledger_event_id=str(receipt["event_id"]),
    )
    await _notify_changed(conn, org_id)


async def expire_approval(
    conn: DbConnection, settings: Settings, org_id: uuid.UUID, approval_id: uuid.UUID
) -> None:
    """SLA expiry: apply ``on_timeout`` as the system actor and attest it."""
    row = await fetchone(
        conn,
        "SELECT * FROM approvals WHERE org_id = %s AND id = %s FOR UPDATE",
        (org_id, approval_id),
    )
    if row is None or row["status"] != "pending":
        return
    timeout_allow = row["on_timeout"] == "allow"
    final_status = "approved" if timeout_allow else "denied"
    decided_at = utcnow()
    await execute(
        conn,
        """
        UPDATE approvals
        SET status = 'expired', decided_at = %s, updated_at = now()
        WHERE id = %s
        """,
        (decided_at, approval_id),
    )
    reason = "sla_timeout"
    reason_hash = sha256_bytes(reason.encode())
    attestation_payload: dict[str, Any] = {
        "approval_id": str(approval_id),
        "org_id": str(org_id),
        "decision_id": row["decision_id"],
        "policy_id": row["policy_id"],
        "action": "expired",
        "actor": "system:vl-worker",
        "reason_hash": format_hash(reason_hash),
        "approval_count": int(row["approval_count"]),
        "required_approvals": int(row["required_approvals"]),
        "final_status": final_status,
        "decided_at": isoformat_z(decided_at),
    }
    attestation, key_id, signed = await _attest(conn, settings, org_id, attestation_payload)
    receipt = await append_inline_event(
        conn,
        org_id=org_id,
        project_id=cast(uuid.UUID, row["project_id"]),
        stream_id="governance",
        event_type="approval.decided",
        actor={"type": "system", "id": "vl-worker"},
        payload_inline={
            "approval_id": str(approval_id),
            "decision": "expired",
            "timeout_action": str(row["on_timeout"]),
            "final_status": final_status,
            "reason_hash": format_hash(reason_hash),
            "attestation_key_id": str(key_id),
        },
    )
    await _append_action(
        conn,
        org_id=org_id,
        approval_id=approval_id,
        action="expired",
        actor_type="system",
        actor_id="vl-worker",
        reason=reason,
        reason_hash=reason_hash,
        attestation=attestation,
        attestation_key_id=key_id,
        attestation_payload=signed,
        ledger_event_id=str(receipt["event_id"]),
    )
    await _set_decision_status(conn, org_id, row["decision_id"], final_status)
    await _notify_changed(conn, org_id)


# ---------------------------------------------------------------------------
# Worker handlers
# ---------------------------------------------------------------------------


async def approval_request_handler(payload: dict[str, Any], *, settings: Settings) -> None:
    """Create an approval requested by a ``require_approval`` policy result."""
    from ..db import tenant_connection

    org_id = uuid.UUID(payload["org_id"])
    data = dict(payload["approval"])
    async with tenant_connection(settings, org_id=org_id) as conn:
        await request_approval(
            conn,
            org_id=org_id,
            project_id=uuid.UUID(data["project_id"]),
            title=str(data["title"]),
            required_role=str(data["required_role"]),
            actor=dict(data["actor"]),
            decision_id=data.get("decision_id"),
            summary=data.get("summary"),
            policy_id=data.get("policy_id"),
            policy_version_id=(
                uuid.UUID(data["policy_version_id"])
                if data.get("policy_version_id") is not None
                else None
            ),
            evaluation_id=data.get("evaluation_id"),
            required_approvals=int(data.get("required_approvals", 1)),
            require_separate_requester=bool(data.get("require_separate_requester", True)),
            escalation_role=data.get("escalation_role"),
            assignee_id=(
                uuid.UUID(data["assignee_id"]) if data.get("assignee_id") is not None else None
            ),
            requester_id=(
                uuid.UUID(data["requester_id"]) if data.get("requester_id") is not None else None
            ),
            on_timeout=str(data.get("on_timeout", "deny")),
            sla_minutes=int(data.get("sla_minutes", 60)),
        )


async def approval_sla_handler(payload: dict[str, Any], *, settings: Settings) -> None:
    """Run an escalation or expiry timer for one approval."""
    from ..db import tenant_connection

    org_id = uuid.UUID(payload["org_id"])
    approval_id = uuid.UUID(payload["approval_id"])
    kind = str(payload.get("kind", "expire"))
    async with tenant_connection(settings, org_id=org_id) as conn:
        if kind == "escalate":
            await escalate_approval(conn, org_id, approval_id)
        else:
            await expire_approval(conn, settings, org_id, approval_id)
