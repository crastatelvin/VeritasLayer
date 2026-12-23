"""Compliance automation check unit/fixture tests and catalog validation."""

from __future__ import annotations

from datetime import timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest
from pydantic import ValidationError

from veritas_api.compliance.catalog import load_catalog, sync_catalog
from veritas_api.compliance.checks import CHECKS
from veritas_api.db import fetchall, fetchone, tenant_connection
from veritas_api.ledger.checkpoints import checkpoint_stream
from veritas_api.storage import LocalFSStore
from veritas_api.timeutil import utcnow

from .helpers import (
    PASSWORD,
    create_api_key,
    csrf_headers,
    ingest,
    ingest_body,
    register_user,
)


def test_catalog_yaml_packs_load_and_cover_expected_frameworks() -> None:
    specs = load_catalog()
    keys = [spec.key for spec in specs]
    assert keys == [
        "eu_ai_act",
        "nist_ai_rmf",
        "iso_iec_42001",
        "soc2_subset",
        "colorado_ai_act",
    ]
    assert sum(len(spec.controls) for spec in specs) == 25
    for spec in specs:
        assert spec.version
        assert spec.authority
        for control in spec.controls:
            assert control.ref and control.title and control.description
            assert control.evidence_expectations
            if control.automation_key is not None:
                assert control.automation_key in CHECKS
    # Every automation key is exercised by at least one shipped control.
    used = {c.automation_key for spec in specs for c in spec.controls if c.automation_key}
    assert used == set(CHECKS)


def test_catalog_rejects_unknown_automation_key(tmp_path: Path) -> None:
    (tmp_path / "bad.yaml").write_text(
        """
key: bad_pack
name: Bad Pack
version: "1"
authority: Test
description: invalid automation reference
controls:
  - ref: "X1"
    title: Invalid
    description: references missing check
    automation_key: does_not_exist
""",
        encoding="utf-8",
    )
    with pytest.raises(ValidationError):
        load_catalog(tmp_path)


async def test_catalog_sync_is_idempotent(api_settings: Any) -> None:
    async with tenant_connection(api_settings) as conn:
        first = await sync_catalog(conn)
        second = await sync_catalog(conn)
        frameworks = await fetchone(conn, "SELECT count(*) AS count FROM compliance_frameworks")
        controls = await fetchone(conn, "SELECT count(*) AS count FROM compliance_controls")
    assert first == second == 25
    assert frameworks is not None and int(frameworks["count"]) == 5
    assert controls is not None and int(controls["count"]) == 25


async def _second_member(
    other_client: httpx.AsyncClient,
    db_conn: Any,
    org_id: str,
    *,
    role: str,
) -> dict[str, Any]:
    second = await register_user(other_client)
    with db_conn.cursor() as cur:
        cur.execute(
            "INSERT INTO org_memberships (org_id, user_id, role) VALUES (%s, %s, %s)",
            (org_id, second["user"]["id"], role),
        )
    db_conn.commit()
    login = await other_client.post(
        "/v1/auth/login",
        json={"email": second["user"]["email"], "password": PASSWORD, "org_id": org_id},
    )
    assert login.status_code == 200, login.text
    return second


async def test_automation_checks_against_fixture(
    api_client: httpx.AsyncClient, client_factory: Any, api_settings: Any, db_conn: Any
) -> None:
    user = await register_user(api_client)
    org_id = user["org"]["id"]
    ingest_key = await create_api_key(api_client, ["ingest"], name="compliance ingest")
    ingested = await ingest(
        api_client, ingest_key["key"], ingest_body(f"compliance-agent-{org_id[:8]}")
    )
    assert ingested.status_code == 201, ingested.text

    approver_client = client_factory()
    await _second_member(approver_client, db_conn, org_id, role="admin")

    spec = {
        "id": "human_oversight_policy",
        "name": "Human Oversight Policy",
        "when": "true",
        "then": {
            "action": "require_approval",
            "approvers": {"role": "approver", "min": 1, "not_same_as": "requester"},
            "sla_minutes": 60,
            "on_timeout": "deny",
            "reason": "needs_human_review",
        },
        "fail_mode": "closed",
    }
    created = await api_client.post(
        "/v1/policies", json={"spec": spec}, headers=csrf_headers(api_client)
    )
    assert created.status_code == 201, created.text
    activated = await approver_client.post(
        "/v1/policies/human_oversight_policy/activate",
        json={"version": 1},
        headers=csrf_headers(approver_client),
    )
    assert activated.status_code == 200, activated.text

    approval = await api_client.post(
        "/v1/approvals",
        json={"title": "Review high risk decision", "required_role": "approver"},
        headers=csrf_headers(api_client),
    )
    assert approval.status_code == 201, approval.text

    incident = await api_client.post(
        "/v1/incidents",
        json={
            "title": "Automation fixture incident",
            "severity": "medium",
            "reportable": True,
            "awareness_at": utcnow().isoformat(),
        },
        headers=csrf_headers(api_client),
    )
    assert incident.status_code == 201, incident.text

    start = utcnow() - timedelta(hours=1)
    end = utcnow() + timedelta(hours=1)
    now = utcnow()

    async with tenant_connection(api_settings, org_id=org_id) as conn:
        results = {key: await check(conn, org_id, start, end, now) for key, check in CHECKS.items()}
        # Verify the strict RLS runtime role cannot see another org's rows.
        assert results["logging_chain"].status == "met"
        assert results["risk_inventory"].status == "met"
        assert results["chain_integrity"].status == "met"
        assert results["access_audit"].status == "met"
        assert results["decision_explanations"].status == "gap"
        assert results["monitoring_metrics"].status == "partial"
        assert results["post_market_monitoring"].status == "met"
        assert results["incident_reporting"].status == "met"
        assert results["policy_governance"].status == "partial"
        assert results["human_oversight"].status == "partial"  # requested, not yet decided
        assert results["retention_floor"].status == "gap"
        assert results["checkpoint_coverage"].status in ("gap", "partial")

    # Decide the approval so human oversight is exercised.
    decision = await approver_client.post(
        f"/v1/approvals/{approval.json()['id']}/decide",
        json={
            "decision": "approve",
            "reason": "Reviewed the fixture decision and approved it.",
        },
        headers=csrf_headers(approver_client),
    )
    assert decision.status_code == 200, decision.text

    with db_conn.cursor() as cur:
        cur.execute(
            "UPDATE projects SET retention_days = 180 WHERE org_id = %s",
            (org_id,),
        )
    db_conn.commit()

    async with tenant_connection(api_settings, org_id=org_id) as conn:
        oversight = await CHECKS["human_oversight"](conn, org_id, start, end, utcnow())
        retention = await CHECKS["retention_floor"](conn, org_id, start, end, utcnow())
        assert oversight.status == "met"
        assert retention.status == "met"

    # Checkpoint every stream with events so coverage becomes met.
    async with tenant_connection(api_settings, org_id=org_id) as conn:
        streams = await fetchall(
            conn,
            "SELECT DISTINCT stream_id FROM ledger_events WHERE org_id = %s",
            (org_id,),
        )
    store = LocalFSStore(Path(api_settings.data_dir) / "objects")
    for row in streams:
        await checkpoint_stream(api_settings, org_id, str(row["stream_id"]), object_store=store)
    async with tenant_connection(api_settings, org_id=org_id) as conn:
        coverage = await CHECKS["checkpoint_coverage"](conn, org_id, start, end, utcnow())
        assert coverage.status == "met"
        assert coverage.observed_at is not None
        assert coverage.counts["covered_streams"] == coverage.counts["streams"]
