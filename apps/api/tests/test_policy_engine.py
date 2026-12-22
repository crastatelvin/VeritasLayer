"""Deterministic policy-set evaluation: ordering, aggregation, fail modes."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from veritas_api.policy import (
    CelLimits,
    EvaluationContext,
    PolicyEngine,
    PolicySpec,
    load_policy_file,
)

ROOT = Path(__file__).resolve().parents[3]
EXAMPLE = ROOT / "examples" / "policies" / "high_value_refund.yaml"

APPROVERS = {"role": "finance_approver", "min": 1}


def _spec(policy_id: str = "policy_one", **overrides: Any) -> PolicySpec:
    data: dict[str, Any] = {
        "id": policy_id,
        "name": "Test policy",
        "version": 1,
        "priority": 100,
        "when": "true",
        "then": {"action": "allow"},
    }
    data.update(overrides)
    return PolicySpec.model_validate(data)


def _ctx(**overrides: Any) -> EvaluationContext:
    data: dict[str, Any] = {
        "agent": {
            "name": "claims-triage",
            "version": "2.1.0",
            "risk_class": "high",
            "metadata": {"tier": "core"},
        },
        "decision": {
            "type": "refund",
            "outcome": "approve",
            "amount_usd": 600.0,
            "attributes": {"channel": "web"},
        },
        "actor": {"id": "user-1", "role": "requester"},
        "environment": "production",
        "request": {"mode": "write"},
    }
    data.update(overrides)
    return EvaluationContext.model_validate(data)


def test_example_policy_requires_approval_for_high_value_refund() -> None:
    spec = load_policy_file(EXAMPLE)
    engine = PolicyEngine([spec])
    result = engine.evaluate(_ctx())
    assert result.action == "require_approval"
    assert result.matched_policy_ids == ("high_value_refund_requires_approval",)
    outcome = result.results[0]
    assert outcome.matched is True
    assert outcome.reasons == ("approval_required",)
    assert outcome.version == 1

    low_value = _ctx(decision={"type": "refund", "amount_usd": 200.0})
    assert engine.evaluate(low_value).action == "allow"
    assert engine.evaluate(low_value).matched_policy_ids == ()
    other_type = _ctx(decision={"type": "chargeback", "amount_usd": 900.0})
    assert engine.evaluate(other_type).action == "allow"


def test_empty_engine_and_non_matching_policies_allow() -> None:
    engine = PolicyEngine()
    assert len(engine) == 0
    result = engine.evaluate(_ctx())
    assert (result.action, result.results, result.matched_policy_ids) == ("allow", (), ())
    assert result.to_dict()["matched_policy_ids"] == []

    engine.add(_spec("never", when="false", then={"action": "deny"}))
    result = engine.evaluate(_ctx())
    assert result.action == "allow"
    outcome = result.results[0]
    assert (outcome.matched, outcome.action, outcome.reasons) == (False, "allow", ())
    assert result.matched_policy_ids == ()


def test_deterministic_order_priority_then_id() -> None:
    specs = [
        _spec("zebra", priority=100),
        _spec("alpha", priority=100),
        _spec("first", priority=10),
        _spec("later", priority=200),
    ]
    engine = PolicyEngine(specs)
    assert engine.policy_ids() == ("first", "alpha", "zebra", "later")

    shuffled = PolicyEngine(list(reversed(specs)))
    assert shuffled.policy_ids() == engine.policy_ids()

    result = engine.evaluate(_ctx())
    assert [item.policy_id for item in result.results] == [
        "first",
        "alpha",
        "zebra",
        "later",
    ]
    assert result.matched_policy_ids == ("first", "alpha", "zebra", "later")
    assert [item.policy_id for item in shuffled.evaluate(_ctx()).results] == [
        "first",
        "alpha",
        "zebra",
        "later",
    ]


def test_repeated_evaluation_is_deterministic() -> None:
    engine = PolicyEngine(
        [
            _spec(
                "aaa", when='decision.type == "refund"', then={"action": "redact", "fields": ["x"]}
            ),
            _spec(
                "bbb",
                when="decision.amount_usd > 500.0",
                then={"action": "require_approval", "approvers": APPROVERS},
            ),
        ]
    )

    def snapshot() -> tuple[Any, ...]:
        result = engine.evaluate(_ctx())
        return (
            result.action,
            [
                (o.policy_id, o.version, o.action, o.matched, o.reasons, o.error)
                for o in result.results
            ],
        )

    assert snapshot() == snapshot()


@pytest.mark.parametrize(
    ("actions", "expected"),
    [
        (["allow"], "allow"),
        (["allow", "redact"], "redact"),
        (["redact", "require_approval"], "require_approval"),
        (["redact", "require_approval", "deny"], "deny"),
        (["require_approval", "deny", "allow"], "deny"),
        (["require_approval", "allow"], "require_approval"),
    ],
)
def test_action_precedence(actions: list[str], expected: str) -> None:
    specs = []
    for index, action in enumerate(actions):
        if action == "allow":
            then: dict[str, Any] = {"action": "allow"}
        elif action == "deny":
            then = {"action": "deny"}
        elif action == "redact":
            then = {"action": "redact", "fields": ["decision.attributes.channel"]}
        else:
            then = {"action": "require_approval", "approvers": APPROVERS}
        specs.append(_spec(f"p_{index}", priority=index, then=then))
    result = PolicyEngine(specs).evaluate(_ctx())
    assert result.action == expected


def test_allow_and_non_matching_do_not_override_stricter_actions() -> None:
    engine = PolicyEngine(
        [
            _spec("strict_nonmatch", priority=1, when="false", then={"action": "deny"}),
            _spec(
                "allow_match", priority=2, then={"action": "allow", "reason": "explicitly_allowed"}
            ),
            _spec(
                "redact_match",
                priority=3,
                then={"action": "redact", "fields": ["decision.attributes.channel"]},
            ),
        ]
    )
    result = engine.evaluate(_ctx())
    assert result.action == "redact"
    assert result.matched_policy_ids == ("allow_match", "redact_match")
    assert result.results[0].reasons == ()
    assert result.results[1].reasons == ("explicitly_allowed",)
    assert result.results[2].reasons == ("redacted_by_policy",)


def test_outcome_reasons_and_versions() -> None:
    engine = PolicyEngine()
    engine.add(_spec("deny_default", version=3, priority=1, then={"action": "deny"}))
    engine.add(
        _spec(
            "approval_custom",
            version=2,
            priority=2,
            then={
                "action": "require_approval",
                "approvers": APPROVERS,
                "reason": "manager_required",
                "on_timeout": "escalate",
            },
        )
    )
    result = engine.evaluate(_ctx())
    by_id = {outcome.policy_id: outcome for outcome in result.results}
    assert by_id["deny_default"].version == 3
    assert by_id["deny_default"].reasons == ("policy_denied",)
    assert by_id["approval_custom"].version == 2
    assert by_id["approval_custom"].reasons == ("manager_required",)
    assert result.action == "deny"

    assert by_id["approval_custom"].to_dict()["reasons"] == ["manager_required"]
    assert "error" not in by_id["approval_custom"].to_dict()


def test_fail_closed_on_evaluation_error() -> None:
    engine = PolicyEngine(
        [
            _spec(
                "type_error",
                priority=1,
                when="decision.amount_usd > 100.0",
                then={"action": "allow"},
                fail_mode="closed",
            ),
            _spec(
                "other_match",
                priority=2,
                when='decision.type == "refund"',
                then={"action": "allow"},
            ),
        ]
    )
    result = engine.evaluate(_ctx(decision={"type": "refund", "amount_usd": None}))
    failed, other = result.results
    assert failed.policy_id == "type_error"
    assert (failed.matched, failed.action) == (False, "deny")
    assert failed.reasons == ("fail_closed: cel_evaluation_error",)
    assert failed.error is not None and "CEL evaluation failed" in failed.error
    assert other.matched is True
    assert result.action == "deny"
    assert "error" in failed.to_dict()


def test_fail_open_on_evaluation_error_keeps_other_policies() -> None:
    engine = PolicyEngine(
        [
            _spec(
                "type_error",
                priority=1,
                when="decision.amount_usd > 100.0",
                then={"action": "deny"},
                fail_mode="open",
            ),
        ]
    )
    result = engine.evaluate(_ctx(decision={"type": "refund", "amount_usd": None}))
    assert result.action == "allow"
    outcome = result.results[0]
    assert (outcome.matched, outcome.action) == (False, "allow")
    assert outcome.reasons == ("fail_open: cel_evaluation_error",)
    assert outcome.error is not None

    engine.add(
        _spec(
            "redact",
            priority=2,
            when='decision.type == "refund"',
            then={"action": "redact", "fields": ["x"]},
        )
    )
    assert engine.evaluate(_ctx(decision={"type": "refund", "amount_usd": None})).action == "redact"


def test_timeout_and_limit_errors_follow_fail_mode() -> None:
    timeout_engine = PolicyEngine(
        [
            _spec("slow", priority=1, when="true", then={"action": "deny"}),
            _spec("slow_open", priority=2, when="true", fail_mode="open", then={"action": "deny"}),
        ],
        limits=CelLimits(timeout_ms=0.0),
    )
    result = timeout_engine.evaluate(_ctx())
    closed, opened = result.results
    assert closed.reasons == ("fail_closed: cel_timeout",)
    assert closed.action == "deny"
    assert opened.reasons == ("fail_open: cel_timeout",)
    assert opened.action == "allow"
    assert result.action == "deny"

    limited = PolicyEngine(
        [_spec("listed", when="size(request.items) >= 0", then={"action": "deny"})],
        limits=CelLimits(max_list_items=2),
    )
    outcome = limited.evaluate(_ctx(request={"items": [1, 2, 3]})).results[0]
    assert outcome.action == "deny"
    assert outcome.reasons == ("fail_closed: cel_limit_exceeded",)
    assert outcome.error is not None and "list at" in outcome.error


def test_engine_management_and_version_replacement() -> None:
    engine = PolicyEngine([_spec("aaa"), _spec("bbb")])
    assert len(engine) == 2
    assert engine.add(_spec("aaa", version=2, priority=1)) is None
    assert len(engine) == 2
    assert engine.policy_ids() == ("aaa", "bbb")  # aaa now has priority 1
    outcome = engine.evaluate(_ctx()).results[0]
    assert (outcome.policy_id, outcome.version) == ("aaa", 2)

    assert engine.remove("aaa") is True
    assert engine.remove("aaa") is False
    assert engine.policy_ids() == ("bbb",)
    engine.clear()
    assert len(engine) == 0
    assert engine.policy_ids() == ()


def test_duplicate_policy_id_rejected() -> None:
    with pytest.raises(ValueError, match="duplicate policy id"):
        PolicyEngine([_spec("same"), _spec("same")])
    with pytest.raises(ValueError, match="duplicate policy id"):
        PolicyEngine().set_policies([_spec("same"), _spec("same")])


def test_engine_rejects_invalid_expression_on_load() -> None:
    from veritas_api.policy import PolicyCompileError

    with pytest.raises(PolicyCompileError):
        PolicyEngine().add(_spec("broken", when="decision.type =="))


def test_shared_expression_uses_cache() -> None:
    engine = PolicyEngine()
    engine.add(_spec("aaa", when='decision.type == "refund"'))
    engine.add(_spec("bbb", when='decision.type == "refund"'))
    assert engine.cel.cache_misses == 1
    assert engine.cel.cache_hits == 1
    engine.set_policies([_spec("ccc", when='decision.type == "refund"')])
    assert engine.cel.cache_misses == 1
    assert engine.cel.cache_hits == 2


def test_raw_mapping_context_and_strict_validation() -> None:
    engine = PolicyEngine(
        [_spec("refunds", when='decision.type == "refund"', then={"action": "deny"})]
    )
    raw = _ctx().to_cel()
    assert raw["decision"]["amount_usd"] == 600.0
    assert engine.evaluate(raw).action == "deny"

    with pytest.raises(ValidationError):
        engine.evaluate({**raw, "unexpected": True})
    with pytest.raises(ValidationError):
        engine.evaluate({"decision": {"type": "refund"}})
    with pytest.raises(ValidationError):
        engine.evaluate(_ctx(decision={"type": "refund", "amount_usd": -1.0}))


def test_context_to_cel_contains_all_sections() -> None:
    payload = _ctx().to_cel()
    assert set(payload) == {"agent", "decision", "actor", "environment", "request"}
    assert payload["agent"]["metadata"] == {"tier": "core"}
    assert payload["decision"]["attributes"] == {"channel": "web"}


def test_to_dict_shape() -> None:
    engine = PolicyEngine([_spec("shape", when="true", then={"action": "deny", "reason": "no"})])
    payload = engine.evaluate(_ctx()).to_dict()
    assert set(payload) == {"action", "results", "matched_policy_ids", "elapsed_ms"}
    assert payload["action"] == "deny"
    assert payload["matched_policy_ids"] == ["shape"]
    assert set(payload["results"][0]) == {
        "policy_id",
        "version",
        "action",
        "matched",
        "reasons",
        "elapsed_ms",
    }


def test_effective_timeout_defaults() -> None:
    default = _spec("approval", then={"action": "require_approval", "approvers": APPROVERS})
    assert default.effective_on_timeout == "deny"
    escalated = _spec(
        "approval2",
        then={"action": "require_approval", "approvers": APPROVERS, "on_timeout": "escalate"},
    )
    assert escalated.effective_on_timeout == "escalate"
    top_level = _spec(
        "approval3",
        then={"action": "require_approval", "approvers": APPROVERS},
        on_timeout="allow",
    )
    assert top_level.effective_on_timeout == "allow"
    assert _spec("plain").effective_on_timeout == "deny"
