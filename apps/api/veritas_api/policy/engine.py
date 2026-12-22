"""Deterministic policy-set evaluation over an evidence-neutral context.

Policies are evaluated in a stable order (``priority`` then ``id`` then
``version``). Each policy yields an outcome; the overall action is the most
restrictive outcome (``deny`` > ``require_approval`` > ``redact`` > ``allow``).
A policy whose expression fails at runtime is resolved by its ``fail_mode``:
``closed`` denies, ``open`` allows, and either way the error is recorded on the
outcome and the remaining policies still run.

This module is pure: persistence, activation, simulation and ledger recording
are layered on top by the API. CEL evaluation is sandboxed in
:mod:`veritas_api.policy.cel`.
"""

from __future__ import annotations

import time
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from .cel import (
    CelEngine,
    CelLimits,
    CompiledExpression,
    PolicyCelError,
)
from .spec import PolicyActionName, PolicySpec, RiskClass

__all__ = [
    "ActorContext",
    "AgentContext",
    "DecisionContext",
    "EvaluationContext",
    "PolicyEngine",
    "PolicyEvaluation",
    "PolicyOutcome",
]

_ACTION_RANK: dict[PolicyActionName, int] = {
    "allow": 0,
    "redact": 1,
    "require_approval": 2,
    "deny": 3,
}


class AgentContext(BaseModel):
    """Facts about the agent that produced the decision."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=120)
    version: str | None = Field(default=None, max_length=64)
    risk_class: RiskClass | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)


class DecisionContext(BaseModel):
    """Facts about the decision being evaluated."""

    model_config = ConfigDict(extra="forbid")

    type: str = Field(min_length=1, max_length=120)
    outcome: str | None = Field(default=None, max_length=120)
    amount_usd: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    attributes: dict[str, Any] = Field(default_factory=dict)


class ActorContext(BaseModel):
    """The caller/requester (used for separation-of-duties rules)."""

    model_config = ConfigDict(extra="forbid")

    id: str | None = Field(default=None, max_length=128)
    role: str | None = Field(default=None, max_length=64)


class EvaluationContext(BaseModel):
    """Non-PII inputs visible to policy expressions.

    Policies cannot perform I/O or resolve any identifier outside this object,
    so a policy's result depends only on the policy version and this context.
    """

    model_config = ConfigDict(extra="forbid")

    agent: AgentContext
    decision: DecisionContext
    actor: ActorContext = Field(default_factory=ActorContext)
    environment: str = Field(default="production", min_length=1, max_length=64)
    request: dict[str, Any] = Field(default_factory=dict)

    def to_cel(self) -> dict[str, Any]:
        """Return a plain JSON-compatible mapping for CEL."""
        return self.model_dump(mode="json")


@dataclass(frozen=True)
class PolicyOutcome:
    """What one policy version decided for one context."""

    policy_id: str
    version: int
    action: PolicyActionName
    matched: bool
    reasons: tuple[str, ...]
    error: str | None = None
    elapsed_ms: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "policy_id": self.policy_id,
            "version": self.version,
            "action": self.action,
            "matched": self.matched,
            "reasons": list(self.reasons),
            "elapsed_ms": round(self.elapsed_ms, 4),
        }
        if self.error is not None:
            payload["error"] = self.error
        return payload


@dataclass(frozen=True)
class PolicyEvaluation:
    """The aggregate result of evaluating every policy in a set."""

    action: PolicyActionName
    results: tuple[PolicyOutcome, ...]
    elapsed_ms: float

    @property
    def matched(self) -> tuple[PolicyOutcome, ...]:
        """Outcomes whose condition matched."""
        return tuple(result for result in self.results if result.matched)

    @property
    def matched_policy_ids(self) -> tuple[str, ...]:
        return tuple(result.policy_id for result in self.matched)

    def to_dict(self) -> dict[str, Any]:
        return {
            "action": self.action,
            "results": [result.to_dict() for result in self.results],
            "matched_policy_ids": list(self.matched_policy_ids),
            "elapsed_ms": round(self.elapsed_ms, 4),
        }


@dataclass(frozen=True)
class _CompiledPolicy:
    spec: PolicySpec
    expression: CompiledExpression


def _reason_for(spec: PolicySpec) -> str:
    return spec.then.reason or spec.then.action


def _aggregate(outcomes: list[PolicyOutcome]) -> PolicyActionName:
    action: PolicyActionName = "allow"
    rank = _ACTION_RANK[action]
    for outcome in outcomes:
        candidate_rank = _ACTION_RANK[outcome.action]
        if candidate_rank > rank:
            action = outcome.action
            rank = candidate_rank
    return action


class PolicyEngine:
    """Holds compiled policies and evaluates contexts deterministically.

    The engine is safe to reuse across requests; it is mutated only by
    :meth:`set_policies`, :meth:`add`, :meth:`remove` and :meth:`clear` when a
    policy configuration changes. Evaluation takes no locks and performs no I/O.
    """

    def __init__(
        self,
        policies: Iterable[PolicySpec] = (),
        *,
        limits: CelLimits | None = None,
        cel: CelEngine | None = None,
    ) -> None:
        self._cel = cel or CelEngine(limits)
        self._by_id: dict[str, _CompiledPolicy] = {}
        if policies:
            self.set_policies(policies)

    @property
    def cel(self) -> CelEngine:
        return self._cel

    def __len__(self) -> int:
        return len(self._by_id)

    def policy_ids(self) -> tuple[str, ...]:
        """Ids in deterministic evaluation order."""
        return tuple(item.spec.id for item in self._ordered())

    def set_policies(self, policies: Iterable[PolicySpec]) -> None:
        """Replace the whole policy set (used on activation/rollback)."""
        compiled: dict[str, _CompiledPolicy] = {}
        for spec in policies:
            if spec.id in compiled:
                raise ValueError(f"duplicate policy id in set: {spec.id}")
            compiled[spec.id] = _CompiledPolicy(spec=spec, expression=self._cel.compile(spec.when))
        self._by_id = compiled

    def add(self, spec: PolicySpec) -> None:
        """Add or replace the policy with ``spec.id`` (e.g. a new version)."""
        expression = self._cel.compile(spec.when)
        self._by_id[spec.id] = _CompiledPolicy(spec=spec, expression=expression)

    def remove(self, policy_id: str) -> bool:
        """Remove a policy (retired); returns whether it existed."""
        return self._by_id.pop(policy_id, None) is not None

    def clear(self) -> None:
        self._by_id.clear()

    def _ordered(self) -> list[_CompiledPolicy]:
        return sorted(
            self._by_id.values(),
            key=lambda item: (item.spec.priority, item.spec.id, item.spec.version),
        )

    def evaluate(
        self,
        context: EvaluationContext | Mapping[str, Any],
    ) -> PolicyEvaluation:
        """Evaluate all policies against ``context``.

        ``context`` may be an :class:`EvaluationContext` or a raw mapping that
        validates into one. Unknown fields are rejected rather than silently
        ignored so a typo in a caller's payload cannot bypass a rule.
        """
        resolved = (
            context
            if isinstance(context, EvaluationContext)
            else EvaluationContext.model_validate(context)
        )
        activation = resolved.to_cel()
        started = time.perf_counter()
        outcomes: list[PolicyOutcome] = []
        for item in self._ordered():
            spec = item.spec
            policy_started = time.perf_counter()
            try:
                matched = self._cel.evaluate(item.expression, activation)
            except PolicyCelError as exc:
                closed = spec.fail_mode == "closed"
                outcomes.append(
                    PolicyOutcome(
                        policy_id=spec.id,
                        version=spec.version,
                        action="deny" if closed else "allow",
                        matched=False,
                        reasons=(f"fail_{spec.fail_mode}: {exc.code}",),
                        error=exc.detail,
                        elapsed_ms=(time.perf_counter() - policy_started) * 1000.0,
                    )
                )
                continue
            elapsed_ms = (time.perf_counter() - policy_started) * 1000.0
            if matched:
                outcomes.append(
                    PolicyOutcome(
                        policy_id=spec.id,
                        version=spec.version,
                        action=spec.then.action,
                        matched=True,
                        reasons=(_reason_for(spec),),
                        elapsed_ms=elapsed_ms,
                    )
                )
            else:
                outcomes.append(
                    PolicyOutcome(
                        policy_id=spec.id,
                        version=spec.version,
                        action="allow",
                        matched=False,
                        reasons=(),
                        elapsed_ms=elapsed_ms,
                    )
                )
        return PolicyEvaluation(
            action=_aggregate(outcomes),
            results=tuple(outcomes),
            elapsed_ms=(time.perf_counter() - started) * 1000.0,
        )
