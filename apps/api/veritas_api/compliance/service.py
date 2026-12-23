"""Compliance center service: catalog queries, evidence assessment and attestations.

Automated checks report observed evidence for a period (``met``/``partial``/
``gap``) and never decide legal compliance. Manual attestations are human acts
by Owner/Admin/Auditor sessions, signed with the organization Ed25519 key, and
expire back to the underlying automation result (or ``gap`` when a control has
no automation). Every attestation and report generation is mirrored into the
governance ledger stream and the access stream.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any, cast

from psycopg.types.json import Jsonb

from veritas_verify.canonical import canonicalize, format_hash, sha256_bytes

from ..db import DbConnection, DbRow, execute, fetchall, fetchone
from ..errors import NotFound, ValidationFailed
from ..identity.dependencies import Principal
from ..ledger.access import append_access_event, append_inline_event, default_project_id
from ..ledger.checkpoints import org_signer
from ..log import current_request_id
from ..settings import Settings
from ..timeutil import isoformat_z, utcnow
from .checks import CHECKS, CheckResult
from .schemas import (
    AttestationView,
    AttestRequest,
    AutomationEvidence,
    ComplianceReport,
    ComplianceStatus,
    ControlAssessment,
    ControlList,
    EvidenceReference,
    FrameworkSummary,
    ReportGap,
    ReportRequest,
    StatusSummary,
)

ATTESTATION_DOMAIN = b"vl:compliance-attestation:v1\n"
DEFAULT_PERIOD_DAYS = 30
MAX_PERIOD_DAYS = 366
REPORT_DISCLAIMER = (
    "Evidence observation only — this report lists observed automation results and "
    "signed human attestations for the selected period. It is not a legal compliance "
    "determination or certification."
)


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def _to_dt(value: datetime | str | None) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return _as_utc(value)
    return _as_utc(datetime.fromisoformat(value.replace("Z", "+00:00")))


def default_period(now: datetime) -> tuple[datetime, datetime]:
    """Stable 30-day UTC window ending at the next midnight, so repeated calls agree."""
    midnight = _as_utc(now).replace(hour=0, minute=0, second=0, microsecond=0)
    end = midnight + timedelta(days=1)
    return end - timedelta(days=DEFAULT_PERIOD_DAYS), end


def resolve_period(
    start: datetime | None, end: datetime | None, now: datetime
) -> tuple[datetime, datetime]:
    if start is None and end is None:
        return default_period(now)
    if start is None or end is None:
        raise ValidationFailed("period_start and period_end must be provided together")
    resolved_start = _as_utc(start)
    resolved_end = _as_utc(end)
    if resolved_end <= resolved_start:
        raise ValidationFailed("period_end must be after period_start")
    if resolved_end - resolved_start > timedelta(days=MAX_PERIOD_DAYS):
        raise ValidationFailed(f"period cannot exceed {MAX_PERIOD_DAYS} days")
    return resolved_start, resolved_end


def _actor(principal: Principal) -> dict[str, str]:
    if principal.kind == "api_key":
        return {"type": "api_key", "id": str(principal.api_key_id)}
    return {"type": "user", "id": str(principal.user_id)}


def _framework_summary(row: DbRow) -> FrameworkSummary:
    return FrameworkSummary(
        id=row["id"],
        key=row["key"],
        name=row["name"],
        version=row["version"],
        authority=row["authority"],
        source_url=row["source_url"],
        description=row["description"],
        sort_order=int(row["sort_order"]),
        control_count=int(row["control_count"]),
    )


async def list_frameworks(conn: DbConnection) -> list[FrameworkSummary]:
    rows = await fetchall(
        conn,
        """
        SELECT f.id, f.key, f.name, f.version, f.authority, f.source_url, f.description,
               f.sort_order, count(c.id) AS control_count
        FROM compliance_frameworks f
        LEFT JOIN compliance_controls c ON c.framework_id = f.id
        GROUP BY f.id
        ORDER BY f.sort_order, f.key
        """,
    )
    return [_framework_summary(row) for row in rows]


async def _load_framework(conn: DbConnection, key: str) -> DbRow | None:
    return await fetchone(
        conn,
        """
        SELECT f.id, f.key, f.name, f.version, f.authority, f.source_url, f.description,
               f.sort_order, count(c.id) AS control_count
        FROM compliance_frameworks f
        LEFT JOIN compliance_controls c ON c.framework_id = f.id
        WHERE f.key = %s
        GROUP BY f.id
        """,
        (key,),
    )


async def _load_controls(conn: DbConnection, framework_key: str | None) -> list[DbRow]:
    return await fetchall(
        conn,
        """
        SELECT c.id, c.ref, c.title, c.description, c.automation_key,
               c.evidence_expectations, c.sort_order,
               f.key AS framework_key, f.name AS framework_name
        FROM compliance_controls c
        JOIN compliance_frameworks f ON f.id = c.framework_id
        WHERE (%s::text IS NULL OR f.key = %s)
        ORDER BY f.sort_order, f.key, c.sort_order, c.ref
        """,
        (framework_key, framework_key),
    )


async def _load_control(conn: DbConnection, control_id: uuid.UUID) -> DbRow | None:
    return await fetchone(
        conn,
        """
        SELECT c.id, c.ref, c.title, c.description, c.automation_key,
               c.evidence_expectations, c.sort_order,
               f.key AS framework_key, f.name AS framework_name
        FROM compliance_controls c
        JOIN compliance_frameworks f ON f.id = c.framework_id
        WHERE c.id = %s
        """,
        (control_id,),
    )


async def _latest_attestations(conn: DbConnection, org_id: uuid.UUID) -> dict[uuid.UUID, DbRow]:
    rows = await fetchall(
        conn,
        """
        SELECT DISTINCT ON (control_id)
               control_id, attestation, owner_id, expires_at, attested_by, attested_at
        FROM control_evidence
        WHERE org_id = %s AND attestation IS NOT NULL
        ORDER BY control_id, attested_at DESC NULLS LAST, updated_at DESC
        """,
        (org_id,),
    )
    return {cast(uuid.UUID, row["control_id"]): row for row in rows}


async def _user_names(conn: DbConnection, user_ids: set[uuid.UUID]) -> dict[uuid.UUID, str]:
    if not user_ids:
        return {}
    rows = await fetchall(conn, "SELECT id, name FROM users WHERE id = ANY(%s)", (list(user_ids),))
    return {cast(uuid.UUID, row["id"]): str(row["name"]) for row in rows}


def _attestation_view(
    row: DbRow, names: dict[uuid.UUID, str], now: datetime
) -> AttestationView | None:
    att = row["attestation"]
    if not isinstance(att, dict):
        return None
    expires_at = _to_dt(row["expires_at"] or att.get("expires_at"))
    attested_at = _to_dt(row["attested_at"] or att.get("attested_at"))
    owner_id = row["owner_id"] or att.get("owner_id")
    attested_by = row["attested_by"] or att.get("attested_by")
    if expires_at is None or attested_at is None or owner_id is None or attested_by is None:
        return None
    owner_uuid = owner_id if isinstance(owner_id, uuid.UUID) else uuid.UUID(str(owner_id))
    attested_uuid = (
        attested_by if isinstance(attested_by, uuid.UUID) else uuid.UUID(str(attested_by))
    )
    return AttestationView(
        status=cast(Any, att["status"]),
        narrative=str(att["narrative"]),
        narrative_hash=str(att["narrative_hash"]),
        owner_id=owner_uuid,
        owner_name=names.get(owner_uuid),
        attested_by=attested_uuid,
        attested_by_name=names.get(attested_uuid),
        attested_at=attested_at,
        expires_at=expires_at,
        expired=expires_at <= now,
        signature=str(att["signature"]),
        signing_key_id=str(att["signing_key_id"]),
        algorithm=str(att["algorithm"]),
        signed_payload=cast(dict[str, Any], att["signed_payload"]),
        ledger_event_id=cast(str | None, att.get("ledger_event_id")),
    )


def _automation_model(result: CheckResult | None) -> AutomationEvidence | None:
    if result is None:
        return None
    return AutomationEvidence(
        status=result.status,
        summary=result.summary,
        counts={key: int(value) for key, value in result.counts.items()},
        references=[EvidenceReference.model_validate(ref) for ref in result.references],
        observed_at=result.observed_at,
    )


def _automation_dict(result: CheckResult | None) -> dict[str, Any] | None:
    if result is None:
        return None
    return {
        "status": result.status,
        "summary": result.summary,
        "counts": {key: int(value) for key, value in result.counts.items()},
        "references": [dict(ref) for ref in result.references],
        "observed_at": isoformat_z(result.observed_at) if result.observed_at else None,
    }


def _build_assessment(
    control: DbRow,
    *,
    automation: AutomationEvidence | None,
    attestation: AttestationView | None,
    now: datetime,
) -> ControlAssessment:
    if automation is not None:
        status: ComplianceStatus = automation.status
        source: str = "automation"
    elif attestation is not None and not attestation.expired:
        status = attestation.status
        source = "attestation"
    else:
        status = "gap"
        source = "none"
    evidence_count = sum(automation.counts.values()) if automation is not None else 0
    return ControlAssessment(
        id=control["id"],
        framework_key=control["framework_key"],
        framework_name=control["framework_name"],
        ref=control["ref"],
        title=control["title"],
        description=control["description"],
        automation_key=control["automation_key"],
        evidence_expectations=list(control["evidence_expectations"]),
        sort_order=int(control["sort_order"]),
        status=status,
        status_source=cast(Any, source),
        automation=automation,
        attestation=attestation,
        evidence_count=evidence_count,
        freshness=automation.observed_at if automation is not None else None,
        owner_id=attestation.owner_id if attestation is not None else None,
        owner_name=attestation.owner_name if attestation is not None else None,
        updated_at=now,
    )


def _summary(controls: list[ControlAssessment]) -> StatusSummary:
    counts: dict[str, int] = {"met": 0, "partial": 0, "gap": 0}
    for control in controls:
        counts[control.status] += 1
    attested = sum(
        1
        for control in controls
        if control.attestation is not None and not control.attestation.expired
    )
    stale = sum(
        1 for control in controls if control.attestation is not None and control.attestation.expired
    )
    return StatusSummary(
        met=counts["met"],
        partial=counts["partial"],
        gap=counts["gap"],
        total=len(controls),
        attested=attested,
        stale_attestations=stale,
    )


async def _run_checks(
    conn: DbConnection,
    org_id: uuid.UUID,
    controls: list[DbRow],
    start: datetime,
    end: datetime,
    now: datetime,
) -> dict[uuid.UUID, CheckResult | None]:
    cache: dict[str, CheckResult] = {}
    results: dict[uuid.UUID, CheckResult | None] = {}
    for control in controls:
        key = cast(str | None, control["automation_key"])
        if key is None:
            results[control["id"]] = None
            continue
        if key not in cache:
            cache[key] = await CHECKS[key](conn, org_id, start, end, now)
        results[control["id"]] = cache[key]
    return results


async def _persist_evidence(
    conn: DbConnection,
    org_id: uuid.UUID,
    control_id: uuid.UUID,
    start: datetime,
    end: datetime,
    *,
    status: ComplianceStatus,
    automation: CheckResult | None,
    now: datetime,
) -> None:
    await execute(
        conn,
        """
        INSERT INTO control_evidence (
            org_id, control_id, period_start, period_end, status, evidence, computed_at,
            updated_at
        ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
        ON CONFLICT (org_id, control_id, period_start, period_end) DO UPDATE SET
            status = EXCLUDED.status,
            evidence = EXCLUDED.evidence,
            computed_at = EXCLUDED.computed_at,
            updated_at = now()
        """,
        (
            org_id,
            control_id,
            start,
            end,
            status,
            Jsonb(_automation_dict(automation) or {}),
            now,
            now,
        ),
    )


async def _assess_period(
    conn: DbConnection,
    org_id: uuid.UUID,
    *,
    framework_key: str | None,
    start: datetime,
    end: datetime,
    now: datetime,
    persist: bool,
) -> tuple[list[ControlAssessment], FrameworkSummary | None]:
    framework_summary: FrameworkSummary | None = None
    if framework_key is not None:
        framework = await _load_framework(conn, framework_key)
        if framework is None:
            raise NotFound("Framework not found")
        framework_summary = _framework_summary(framework)
    controls = await _load_controls(conn, framework_key)
    results = await _run_checks(conn, org_id, controls, start, end, now)
    stored = await _latest_attestations(conn, org_id)
    user_ids: set[uuid.UUID] = set()
    for row in stored.values():
        for field in ("owner_id", "attested_by"):
            value = row[field]
            if value is not None:
                user_ids.add(value if isinstance(value, uuid.UUID) else uuid.UUID(str(value)))
    names = await _user_names(conn, user_ids)
    assessments: list[ControlAssessment] = []
    for control in controls:
        automation = _automation_model(results[control["id"]])
        att_row = stored.get(control["id"])
        attestation = _attestation_view(att_row, names, now) if att_row is not None else None
        assessment = _build_assessment(
            control, automation=automation, attestation=attestation, now=now
        )
        assessments.append(assessment)
        if persist:
            await _persist_evidence(
                conn,
                org_id,
                control["id"],
                start,
                end,
                status=assessment.status,
                automation=results[control["id"]],
                now=now,
            )
    return assessments, framework_summary


async def get_controls(
    conn: DbConnection,
    org_id: uuid.UUID,
    *,
    framework_key: str | None,
    period_start: datetime | None,
    period_end: datetime | None,
) -> ControlList:
    """Assess controls for a period, recompute automation evidence and persist it."""
    now = utcnow()
    start, end = resolve_period(period_start, period_end, now)
    assessments, framework = await _assess_period(
        conn,
        org_id,
        framework_key=framework_key,
        start=start,
        end=end,
        now=now,
        persist=True,
    )
    return ControlList(
        framework=framework,
        period_start=start,
        period_end=end,
        computed_at=now,
        summary=_summary(assessments),
        items=assessments,
    )


def _signing_payload(
    *,
    org_id: uuid.UUID,
    control: DbRow,
    status: str,
    narrative_hash: str,
    owner_id: uuid.UUID,
    attested_by: uuid.UUID,
    attested_at: datetime,
    expires_at: datetime,
    signing_key_id: str,
    algorithm: str,
) -> dict[str, Any]:
    return {
        "kind": "compliance.control_attestation",
        "org_id": str(org_id),
        "control_id": str(control["id"]),
        "framework_key": control["framework_key"],
        "ref": control["ref"],
        "status": status,
        "narrative_hash": narrative_hash,
        "owner_id": str(owner_id),
        "attested_by": str(attested_by),
        "attested_at": isoformat_z(attested_at),
        "expires_at": isoformat_z(expires_at),
        "signing_key_id": signing_key_id,
        "algorithm": algorithm,
    }


async def attest_control(
    conn: DbConnection,
    settings: Settings,
    principal: Principal,
    control_id: uuid.UUID,
    payload: AttestRequest,
) -> ControlAssessment:
    """Record and sign a human attestation, then return the updated assessment."""
    if principal.kind != "session" or principal.user_id is None:
        raise NotFound("Control not found")  # pragma: no cover - dependency guards this
    org_id = principal.org_id
    control = await _load_control(conn, control_id)
    if control is None:
        raise NotFound("Control not found")
    owner = await fetchone(
        conn,
        """
        SELECT u.id, u.name
        FROM org_memberships m
        JOIN users u ON u.id = m.user_id
        WHERE m.org_id = %s AND m.user_id = %s AND u.status = 'active'
        """,
        (org_id, payload.owner_id),
    )
    if owner is None:
        raise ValidationFailed("owner must be an active member of the organization")
    now = utcnow()
    expires_at = _as_utc(payload.expires_at)
    if expires_at <= now:
        raise ValidationFailed("expires_at must be in the future")
    start, end = resolve_period(payload.period_start, payload.period_end, now)
    automation: CheckResult | None = None
    automation_key = cast(str | None, control["automation_key"])
    if automation_key is not None:
        automation = await CHECKS[automation_key](conn, org_id, start, end, now)

    narrative_hash = format_hash(sha256_bytes(payload.narrative.encode()))
    signer = await org_signer(conn, settings, org_id)
    signed_payload = _signing_payload(
        org_id=org_id,
        control=control,
        status=payload.status,
        narrative_hash=narrative_hash,
        owner_id=payload.owner_id,
        attested_by=principal.user_id,
        attested_at=now,
        expires_at=expires_at,
        signing_key_id=signer.key_id,
        algorithm=signer.algorithm,
    )
    signature = signer.sign(ATTESTATION_DOMAIN + canonicalize(signed_payload)).hex()
    project_id = await default_project_id(conn, org_id)
    actor = {"type": "user", "id": str(principal.user_id)}
    governance = await append_inline_event(
        conn,
        org_id=org_id,
        project_id=project_id,
        stream_id="governance",
        event_type="compliance.attested",
        actor=actor,
        payload_inline={
            "control_id": str(control_id),
            "framework_key": control["framework_key"],
            "ref": control["ref"],
            "status": payload.status,
            "owner_id": str(payload.owner_id),
            "attested_at": isoformat_z(now),
            "expires_at": isoformat_z(expires_at),
            "narrative_hash": narrative_hash,
            "signature": signature,
            "signing_key_id": signer.key_id,
            "algorithm": signer.algorithm,
        },
    )
    await append_access_event(
        conn,
        org_id=org_id,
        project_id=project_id,
        actor=actor,
        action="compliance.attested",
        resource=f"control:{control_id}",
        request_id=current_request_id(),
    )

    attestation_doc: dict[str, Any] = {
        "status": payload.status,
        "narrative": payload.narrative,
        "narrative_hash": narrative_hash,
        "owner_id": str(payload.owner_id),
        "attested_by": str(principal.user_id),
        "attested_at": isoformat_z(now),
        "expires_at": isoformat_z(expires_at),
        "signature": signature,
        "signing_key_id": signer.key_id,
        "algorithm": signer.algorithm,
        "signed_payload": signed_payload,
        "ledger_event_id": str(governance["event_id"]),
    }
    effective_status: ComplianceStatus = (
        automation.status if automation is not None else payload.status
    )
    row = await fetchone(
        conn,
        """
        INSERT INTO control_evidence (
            org_id, control_id, period_start, period_end, status, evidence, computed_at,
            attestation, owner_id, expires_at, attested_by, attested_at, updated_at
        ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
        ON CONFLICT (org_id, control_id, period_start, period_end) DO UPDATE SET
            status = EXCLUDED.status,
            evidence = EXCLUDED.evidence,
            computed_at = EXCLUDED.computed_at,
            attestation = EXCLUDED.attestation,
            owner_id = EXCLUDED.owner_id,
            expires_at = EXCLUDED.expires_at,
            attested_by = EXCLUDED.attested_by,
            attested_at = EXCLUDED.attested_at,
            updated_at = now()
        RETURNING control_id, attestation, owner_id, expires_at, attested_by, attested_at
        """,
        (
            org_id,
            control_id,
            start,
            end,
            effective_status,
            Jsonb(_automation_dict(automation) or {}),
            now,
            Jsonb(attestation_doc),
            payload.owner_id,
            expires_at,
            principal.user_id,
            now,
            now,
        ),
    )
    assert row is not None
    names: dict[uuid.UUID, str] = {payload.owner_id: str(owner["name"])}
    attested_row = await fetchone(
        conn, "SELECT name FROM users WHERE id = %s", (principal.user_id,)
    )
    if attested_row is not None:
        names[principal.user_id] = str(attested_row["name"])
    attestation = _attestation_view(row, names, now)
    assessment = _build_assessment(
        control,
        automation=_automation_model(automation),
        attestation=attestation,
        now=now,
    )
    return assessment


async def generate_report(
    conn: DbConnection,
    settings: Settings,
    principal: Principal,
    payload: ReportRequest,
) -> ComplianceReport:
    """Assess one framework for a period and emit a signed-hash compliance report."""
    del settings
    org_id = principal.org_id
    now = utcnow()
    start, end = resolve_period(payload.period_start, payload.period_end, now)
    assessments, framework = await _assess_period(
        conn,
        org_id,
        framework_key=payload.framework,
        start=start,
        end=end,
        now=now,
        persist=True,
    )
    assert framework is not None
    gaps = [
        ReportGap(
            control_id=item.id,
            ref=item.ref,
            title=item.title,
            status=item.status,
            reason=(
                item.automation.summary
                if item.automation is not None
                else (
                    f"Attestation expired at {isoformat_z(item.attestation.expires_at)}."
                    if item.attestation is not None and item.attestation.expired
                    else "No automated check or valid manual attestation for this control."
                )
            ),
        )
        for item in assessments
        if item.status != "met"
    ]
    report = ComplianceReport(
        id=f"rpt_{uuid.uuid4().hex}",
        framework=framework,
        period_start=start,
        period_end=end,
        generated_at=now,
        generated_by=_actor(principal),
        summary=_summary(assessments),
        controls=assessments,
        gaps=gaps,
        attestations=[item for item in assessments if item.attestation is not None],
        report_hash="",
        ledger_event_id=None,
        disclaimer=REPORT_DISCLAIMER,
    )
    core = report.model_dump(mode="json", exclude={"report_hash", "ledger_event_id"})
    report_hash = format_hash(sha256_bytes(canonicalize(core)))
    project_id = await default_project_id(conn, org_id)
    actor = _actor(principal)
    governance = await append_inline_event(
        conn,
        org_id=org_id,
        project_id=project_id,
        stream_id="governance",
        event_type="compliance.report_generated",
        actor=actor,
        payload_inline={
            "report_id": report.id,
            "framework_key": framework.key,
            "period_start": isoformat_z(start),
            "period_end": isoformat_z(end),
            "summary": report.summary.model_dump(mode="json"),
            "report_hash": report_hash,
        },
    )
    await append_access_event(
        conn,
        org_id=org_id,
        project_id=project_id,
        actor=actor,
        action="compliance.report_generated",
        resource=f"report:{report.id}",
        request_id=current_request_id(),
    )
    return report.model_copy(
        update={"report_hash": report_hash, "ledger_event_id": str(governance["event_id"])}
    )
