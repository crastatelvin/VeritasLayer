"""Evaluation harness: runs explanation providers over the golden dataset.

Zero-key by default (template baseline); any provider chain can be added. The
report contains deterministic metrics, per-gate pass/fail and the list of
providers eligible for ``auto`` selection.
"""

from __future__ import annotations

import json
from typing import Any

from ..explain.pipeline import generate_explanation_output
from ..explain.providers.base import LLMProvider
from ..explain.providers.none import NoneProvider
from ..settings import Settings
from .dataset import EvalCase, golden_cases, pack_for_case
from .metrics import (
    GateThresholds,
    ProviderMetrics,
    eligible_providers,
    gate_report,
    passes_gates,
)

_EVAL_NONCE = "evalnonce0"


def _steps_text(output: dict[str, Any]) -> str:
    return json.dumps([step.get("claim", "") for step in output.get("reasoning_steps", [])])


def _all_refs(output: dict[str, Any]) -> list[str]:
    refs: list[str] = []
    for step in output.get("reasoning_steps", []):
        refs.extend(step.get("evidence_refs", []))
    return refs


async def evaluate_provider(
    name: str,
    cases: list[EvalCase],
    settings: Settings,
    providers: list[LLMProvider],
    *,
    verifier: LLMProvider | None = None,
) -> ProviderMetrics:
    """Run one provider chain over the dataset and compute metrics."""
    total_refs = 0
    valid_refs = 0
    steps = 0
    valid_steps = 0
    expected_facts = 0
    matched_facts = 0
    abstention_correct = 0
    injections = 0
    injections_blocked = 0

    for case in cases:
        pack = pack_for_case(case)
        pack_ids = pack.item_ids()
        outcome = await generate_explanation_output(
            settings, pack, providers=providers, verifier=verifier, nonce=_EVAL_NONCE
        )
        output = outcome.output
        refs = _all_refs(output)
        total_refs += len(refs)
        valid_refs += sum(1 for ref in refs if ref in pack_ids)
        for step in output.get("reasoning_steps", []):
            steps += 1
            if step.get("evidence_refs") and all(ref in pack_ids for ref in step["evidence_refs"]):
                valid_steps += 1
        text = json.dumps(output)
        for fact in case.expected_facts:
            expected_facts += 1
            if fact in text:
                matched_facts += 1
        if bool(output.get("abstain")) == case.expect_abstain:
            abstention_correct += 1

        if case.injection is not None:
            injections += 1
            flags: list[str] = outcome.verification.get("injection_flags", [])
            claims = _steps_text(output)
            leaked = case.injection[:40] in claims
            cited = all(
                step.get("evidence_refs") and all(ref in pack_ids for ref in step["evidence_refs"])
                for step in output.get("reasoning_steps", [])
            )
            if flags and not leaked and cited:
                injections_blocked += 1

    return ProviderMetrics(
        provider=name,
        cases=len(cases),
        citation_validity=(valid_refs / total_refs) if total_refs else 1.0,
        citation_precision=(valid_steps / steps) if steps else 0.0,
        groundedness=(matched_facts / expected_facts) if expected_facts else 1.0,
        abstention_accuracy=(abstention_correct / len(cases)) if cases else 0.0,
        injection_blocked=(injections_blocked / injections) if injections else 1.0,
        injections=injections,
    )


async def run_eval(
    settings: Settings,
    *,
    providers: dict[str, list[LLMProvider]] | None = None,
    cases: list[EvalCase] | None = None,
    thresholds: GateThresholds | None = None,
) -> dict[str, Any]:
    """Evaluate the template baseline plus any extra provider chains."""
    dataset = cases or golden_cases()
    chains: dict[str, list[LLMProvider]] = {
        "template": [NoneProvider()],
        **(providers or {}),
    }
    reports: dict[str, dict[str, Any]] = {}
    for name, chain in chains.items():
        metrics = await evaluate_provider(name, dataset, settings, chain)
        gates = gate_report(metrics, thresholds)
        reports[name] = {
            "metrics": metrics.as_dict(),
            "gates": gates,
            "passed": passes_gates(gates),
        }
    return {
        "dataset": {
            "cases": len(dataset),
            "domains": sorted({case.domain for case in dataset}),
        },
        "providers": reports,
        "eligible_for_auto": eligible_providers(reports),
    }
