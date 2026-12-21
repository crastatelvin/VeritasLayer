"""Explanation evaluation: golden dataset, metrics, gates and harness."""

from .dataset import EvalCase, golden_cases, pack_for_case
from .harness import evaluate_provider, run_eval
from .metrics import GateThresholds, ProviderMetrics, eligible_providers, gate_report, passes_gates

__all__ = [
    "EvalCase",
    "GateThresholds",
    "ProviderMetrics",
    "eligible_providers",
    "evaluate_provider",
    "gate_report",
    "golden_cases",
    "pack_for_case",
    "passes_gates",
    "run_eval",
]
