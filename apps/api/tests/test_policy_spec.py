"""Policy spec schema and YAML loading: validation paths and acceptance."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from veritas_api.policy import (
    CelEngine,
    CelLimits,
    PolicySpec,
    PolicySpecError,
    load_policy_file,
    load_policy_yaml,
    validate_policy_spec,
)

ROOT = Path(__file__).resolve().parents[3]
EXAMPLE = ROOT / "examples" / "policies" / "high_value_refund.yaml"


def _base(**overrides: Any) -> dict[str, Any]:
    spec: dict[str, Any] = {
        "id": "refund_limit",
        "name": "Refund limit",
        "when": 'decision.type == "refund"',
        "then": {"action": "deny", "reason": "refunds_not_allowed"},
    }
    spec.update(overrides)
    return spec


def _paths(data: Any) -> list[tuple[str, str]]:
    with pytest.raises(PolicySpecError) as excinfo:
        validate_policy_spec(data)
    return [(issue.path, issue.code) for issue in excinfo.value.issues]


def test_example_yaml_validates() -> None:
    spec = load_policy_file(EXAMPLE)
    assert spec.id == "high_value_refund_requires_approval"
    assert spec.version == 1
    assert spec.priority == 100
    assert spec.stage == "pre_execution"
    assert spec.fail_mode == "closed"
    assert spec.control is not None
    assert (spec.control.framework, spec.control.ref) == ("eu_ai_act", "Art.14")
    assert spec.tags == ["refunds", "human-oversight"]
    action = spec.then
    assert action.action == "require_approval"
    assert action.approvers.role == "finance_approver"
    assert action.approvers.min == 1
    assert action.approvers.not_same_as == "requester"
    assert action.sla_minutes == 60
    assert action.on_timeout == "deny"
    assert spec.effective_on_timeout == "deny"


def test_minimal_spec_defaults() -> None:
    spec = validate_policy_spec(_base())
    assert spec.version == 1
    assert spec.priority == 100
    assert spec.stage == "pre_execution"
    assert spec.fail_mode == "closed"
    assert spec.control is None
    assert spec.description is None
    assert spec.tags == []
    assert spec.on_timeout is None
    assert spec.then.action == "deny"
    assert spec.effective_on_timeout == "deny"


def test_yaml_loader_accepts_json_and_multiline() -> None:
    text = """
id: allow_reader
name: Allow read-only requests
priority: 5
when: |
  request.mode == "read" &&
  agent.metadata.tier != "untrusted"
then:
  action: allow
  reason: read_only_request
tags:
  - reads
  - low-risk
"""
    spec = load_policy_yaml(text)
    assert spec.priority == 5
    assert spec.tags == ["reads", "low-risk"]
    assert spec.then.action == "allow"
    assert spec.then.reason == "read_only_request"


def test_top_level_timeout_applies_to_approval() -> None:
    spec = validate_policy_spec(
        _base(
            then={
                "action": "require_approval",
                "approvers": {"role": "finance_approver"},
            },
            on_timeout="allow",
        )
    )
    assert spec.effective_on_timeout == "allow"
    assert spec.then.action == "require_approval"


def test_conflicting_timeout_locations_rejected() -> None:
    data = _base(
        then={
            "action": "require_approval",
            "approvers": {"role": "finance_approver"},
            "on_timeout": "deny",
        },
        on_timeout="allow",
    )
    pairs = _paths(data)
    assert pairs == [("", "value_error")]
    with pytest.raises(PolicySpecError) as excinfo:
        validate_policy_spec(data)
    assert "on_timeout" in excinfo.value.issues[0].message


def test_top_level_timeout_rejected_for_non_approval() -> None:
    pairs = _paths(_base(on_timeout="deny"))
    assert pairs == [("", "value_error")]


@pytest.mark.parametrize(
    ("overrides", "expected_path", "expected_code"),
    [
        ({"extra": 1}, "extra", "extra_forbidden"),
        ({"id": "Bad!"}, "id", "string_pattern_mismatch"),
        ({"name": ""}, "name", "string_too_short"),
        ({"version": 0}, "version", "greater_than_equal"),
        ({"priority": 10_001}, "priority", "less_than_equal"),
        ({"stage": "runtime"}, "stage", "literal_error"),
        ({"when": "   "}, "when", "value_error"),
        ({"fail_mode": "openish"}, "fail_mode", "literal_error"),
        ({"tags": ["Upper"]}, "tags", "value_error"),
        ({"tags": ["ok", "ok"]}, "tags", "value_error"),
        (
            {"control": {"framework": "Bad", "ref": "1"}},
            "control.framework",
            "string_pattern_mismatch",
        ),
        ({"then": {"action": "nope"}}, "then.action", "union_tag_invalid"),
        ({"then": {"action": "deny", "reason": ""}}, "then.reason", "string_too_short"),
        ({"then": {"action": "deny", "bogus": 1}}, "then.bogus", "extra_forbidden"),
        (
            {"then": {"action": "require_approval"}},
            "then.approvers",
            "missing",
        ),
        (
            {"then": {"action": "require_approval", "approvers": {"role": "Finance"}}},
            "then.approvers.role",
            "string_pattern_mismatch",
        ),
        (
            {"then": {"action": "require_approval", "approvers": {"role": "finance", "min": 0}}},
            "then.approvers.min",
            "greater_than_equal",
        ),
        (
            {
                "then": {
                    "action": "require_approval",
                    "approvers": {"role": "finance"},
                    "sla_minutes": 0,
                }
            },
            "then.sla_minutes",
            "greater_than_equal",
        ),
        (
            {
                "then": {
                    "action": "require_approval",
                    "approvers": {"role": "finance"},
                    "on_timeout": "ignore",
                }
            },
            "then.on_timeout",
            "literal_error",
        ),
        ({"then": {"action": "redact", "fields": []}}, "then.fields", "too_short"),
    ],
)
def test_validation_reports_paths(
    overrides: dict[str, Any], expected_path: str, expected_code: str
) -> None:
    pairs = _paths(_base(**overrides))
    assert (expected_path, expected_code) in pairs


def test_redact_fields_rules() -> None:
    spec = validate_policy_spec(
        _base(then={"action": "redact", "fields": ["decision.pii.email", "request.cards[0]"]})
    )
    assert spec.then.action == "redact"
    assert spec.then.mode == "mask"
    assert spec.then.reason == "redacted_by_policy"

    spec = validate_policy_spec(_base(then={"action": "redact", "fields": ["x"], "mode": "remove"}))
    assert spec.then.mode == "remove"

    with pytest.raises(PolicySpecError) as excinfo:
        validate_policy_spec(_base(then={"action": "redact", "fields": ["a", "a"]}))
    issue = excinfo.value.issues[0]
    assert issue.path == "then"
    assert "duplicate field path" in issue.message

    with pytest.raises(PolicySpecError) as excinfo:
        validate_policy_spec(_base(then={"action": "redact", "fields": ["bad field"]}))
    assert "invalid field path" in excinfo.value.issues[0].message


def test_missing_and_blank_when() -> None:
    data = _base()
    del data["when"]
    assert _paths(data) == [("when", "missing")]
    assert _paths(_base(when="")) == [("when", "string_too_short")]
    assert _paths(_base(when="  \t ")) == [("when", "value_error")]


def test_when_must_compile() -> None:
    with pytest.raises(PolicySpecError) as excinfo:
        validate_policy_spec(_base(when="decision.type =="))
    issue = excinfo.value.issues[0]
    assert (issue.path, issue.code) == ("when", "cel_compile_error")


def test_when_respects_engine_limits() -> None:
    with pytest.raises(PolicySpecError) as excinfo:
        validate_policy_spec(
            _base(when=" + ".join(["1"] * 40) + " == 40"),
            cel=CelEngine(CelLimits(max_ast_nodes=10)),
        )
    issue = excinfo.value.issues[0]
    assert (issue.path, issue.code) == ("when", "cel_limit_exceeded")


def test_non_mapping_document_rejected() -> None:
    with pytest.raises(PolicySpecError) as excinfo:
        validate_policy_spec(["not", "a", "mapping"])  # type: ignore[arg-type]
    assert excinfo.value.issues[0].code == "not_an_object"
    assert excinfo.value.issues[0].path == "$"


def test_issue_serialization() -> None:
    with pytest.raises(PolicySpecError) as excinfo:
        validate_policy_spec(_base(version=0))
    payload = excinfo.value.to_errors()
    assert payload[0]["path"] == "version"
    assert payload[0]["code"] == "greater_than_equal"
    assert "invalid policy spec" in str(excinfo.value)


def test_yaml_loader_errors() -> None:
    with pytest.raises(PolicySpecError) as excinfo:
        load_policy_yaml("id: [unclosed")
    assert (excinfo.value.issues[0].path, excinfo.value.issues[0].code) == ("$", "invalid_yaml")

    with pytest.raises(PolicySpecError) as excinfo:
        load_policy_yaml("id: a\n---\nid: b\n")
    assert excinfo.value.issues[0].code == "document_count"

    with pytest.raises(PolicySpecError) as excinfo:
        load_policy_yaml("- just\n- a\n- list\n")
    assert excinfo.value.issues[0].code == "not_an_object"

    with pytest.raises(PolicySpecError) as excinfo:
        load_policy_yaml("")
    assert excinfo.value.issues[0].code == "document_count"

    oversized = "id: a\n# " + "x" * (64 * 1024)
    with pytest.raises(PolicySpecError) as excinfo:
        load_policy_yaml(oversized)
    assert excinfo.value.issues[0].code == "too_large"


def test_policy_file_size_cap(tmp_path: Path) -> None:
    path = tmp_path / "big.yaml"
    path.write_text("x" * (64 * 1024 + 1), encoding="utf-8")
    with pytest.raises(PolicySpecError) as excinfo:
        load_policy_file(path)
    assert excinfo.value.issues[0].code == "too_large"


def test_policy_spec_is_strict() -> None:
    spec = PolicySpec.model_validate(_base())
    assert spec.model_dump(mode="json")["id"] == "refund_limit"
    with pytest.raises(ValidationError):
        PolicySpec.model_validate(_base(type="typo"))
