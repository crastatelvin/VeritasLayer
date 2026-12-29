"""Consistency checks for the M5.6 compliance pack and policy drafts."""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
POLICIES = ROOT / "docs" / "policies"
COMPLIANCE = ROOT / "docs" / "compliance"

SOC2_REFS = ("CC6.1", "CC7.2", "CC8.1", "A1.2", "C1.2")


def test_soc2_narratives_cover_every_shipped_control_and_reference_real_files() -> None:
    narratives = (COMPLIANCE / "CONTROL_NARRATIVES.md").read_text(encoding="utf-8")
    for ref in SOC2_REFS:
        assert f"## {ref} —" in narratives

    repo_paths = re.findall(r"`((?:apps|packages|db|scripts|docs)/[^`]+)`", narratives)
    assert repo_paths
    for raw in repo_paths:
        path = raw.rstrip("/")
        if "*" in path or "<" in path:
            continue
        assert (ROOT / path).exists(), f"narrative references missing path: {raw}"


def test_every_policy_is_an_unapproved_draft_with_an_approval_record() -> None:
    index = (POLICIES / "README.md").read_text(encoding="utf-8")
    policy_files = sorted(path for path in POLICIES.glob("*.md") if path.name != "README.md")
    assert len(policy_files) >= 8
    for path in policy_files:
        text = path.read_text(encoding="utf-8")
        assert "Draft — pending management approval" in text, path.name
        assert "PENDING management approval" in text, path.name
        assert "## Approval record" in text, path.name
        assert f"./{path.name}" in index, f"{path.name} is not linked from policies/README.md"


def test_readiness_checklist_and_pentest_tracker_do_not_claim_signoff() -> None:
    checklist = (COMPLIANCE / "SOC2_READINESS_CHECKLIST.md").read_text(encoding="utf-8")
    assert "NOT SIGNED OFF" in checklist
    assert "PENDING" in checklist
    assert "External penetration test: **NOT BOOKED / NOT COMPLETED**" in checklist

    pentest = (COMPLIANCE / "PENTEST_FINDINGS.md").read_text(encoding="utf-8")
    assert "NOT booked or completed" in pentest
    assert "zero open high/critical" in pentest

    dpia = (ROOT / "docs" / "legal" / "DPIA_TEMPLATE.md").read_text(encoding="utf-8")
    assert "DRAFT TEMPLATE" in dpia
    assert "not a completed DPIA" in dpia


def test_vendor_register_lists_optional_integrations_as_disabled_and_unreviewed() -> None:
    register = (COMPLIANCE / "VENDOR_REGISTER.md").read_text(encoding="utf-8")
    for expected in ("V-005", "V-006", "V-008", "V-009", "V-010", "V-013", "V-014", "V-015"):
        assert expected in register
    assert "Optional — disabled by default" in register
    assert "due diligence is not complete" in register
