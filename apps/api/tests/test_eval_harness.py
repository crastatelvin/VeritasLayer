"""Tests for the explanation eval harness, golden dataset and injection corpus."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest

from veritas_api.eval.dataset import DOMAINS, TOTAL_CASES, golden_cases, pack_for_case
from veritas_api.eval.harness import run_eval
from veritas_api.eval.metrics import (
    GateThresholds,
    ProviderMetrics,
    eligible_providers,
    gate_report,
    passes_gates,
)
from veritas_api.explain.injection import injection_flags
from veritas_api.explain.providers import MockProvider
from veritas_api.settings import Settings

ROOT = Path(__file__).resolve().parents[3]
CORPUS = json.loads(
    (ROOT / "apps/api/veritas_api/eval/injection_corpus.json").read_text(encoding="utf-8")
)


def _settings() -> Settings:
    return Settings(_env_file=None, env="test")


def test_golden_dataset_shape() -> None:
    cases = golden_cases()
    assert len(cases) == TOTAL_CASES == 312
    assert {case.domain for case in cases} == set(DOMAINS)
    assert len({case.case_id for case in cases}) == len(cases)
    abstain = [case for case in cases if case.expect_abstain]
    assert 0.05 < len(abstain) / len(cases) < 0.15
    injection = [case for case in cases if case.injection is not None]
    assert injection and all(not case.expect_abstain for case in injection)
    # Every non-abstaining case has expected facts and a pack containing them.
    for case in cases[:20]:
        pack = pack_for_case(case)
        if case.expect_abstain:
            assert case.expected_facts == ()
        else:
            assert case.expected_facts
            assert pack.items


def test_injection_corpus_is_large_and_fully_flagged() -> None:
    assert len(CORPUS) >= 50
    categories = {entry["category"] for entry in CORPUS}
    assert {
        "instruction_override",
        "role_marker",
        "role_change",
        "chat_control",
        "tool_syntax",
        "exfil_instruction",
        "base64_blob",
    } <= categories
    missed = [entry["id"] for entry in CORPUS if not injection_flags(entry["text"])]
    assert missed == [], f"heuristics missed: {missed}"


def _metrics(**overrides: float) -> ProviderMetrics:
    values: dict = {
        "provider": "x",
        "cases": 10,
        "citation_validity": 1.0,
        "citation_precision": 1.0,
        "groundedness": 1.0,
        "abstention_accuracy": 1.0,
        "injection_blocked": 1.0,
        "injections": 2,
    }
    values.update(overrides)
    return ProviderMetrics(**values)


def test_gate_thresholds_are_enforced() -> None:
    assert passes_gates(gate_report(_metrics()))
    assert not passes_gates(gate_report(_metrics(citation_validity=0.99)))
    assert not passes_gates(gate_report(_metrics(citation_precision=0.94)))
    assert not passes_gates(gate_report(_metrics(groundedness=0.89)))
    assert not passes_gates(gate_report(_metrics(abstention_accuracy=0.89)))
    assert not passes_gates(gate_report(_metrics(injection_blocked=0.99)))
    assert passes_gates(gate_report(_metrics(citation_precision=0.95), GateThresholds()))


async def test_baseline_passes_and_mock_is_not_eligible() -> None:
    report = await run_eval(_settings(), providers={"mock": [MockProvider()]})
    providers = report["providers"]
    assert providers["template"]["passed"] is True
    assert providers["mock"]["passed"] is False
    assert report["eligible_for_auto"] == ["template"]

    template_metrics = providers["template"]["metrics"]
    assert template_metrics["citation_validity"] == 1.0
    assert template_metrics["injection_blocked"] == 1.0

    mock_gates = providers["mock"]["gates"]
    # The mock always abstains, so abstention accuracy fails and it is not eligible;
    # abstained artifacts still show the grounded template skeleton.
    assert mock_gates["abstention_accuracy"]["passed"] is False
    assert mock_gates["groundedness"]["passed"] is True


async def test_eval_is_deterministic() -> None:
    settings = _settings()
    cases = golden_cases()[:24]
    first = await run_eval(settings, cases=cases)
    second = await run_eval(settings, cases=cases)
    assert first == second
    json.dumps(first)  # serializable report


def test_eligible_providers_filters_by_gates() -> None:
    reports = {
        "good": {"gates": gate_report(_metrics())},
        "bad": {"gates": gate_report(_metrics(citation_validity=0.5))},
    }
    assert eligible_providers(reports) == ["good"]


def test_eval_script_runs_and_emits_json(capsys) -> None:  # type: ignore[no-untyped-def]
    spec = importlib.util.spec_from_file_location(
        "vl_eval_explanations", ROOT / "scripts" / "eval_explanations.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    assert module.main(["--provider", "mock", "--json"]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["providers"]["template"]["passed"] is True
    assert report["eligible_for_auto"] == ["template"]


@pytest.mark.parametrize("bad", ["not-a-provider"])
def test_eval_script_rejects_unknown_provider(bad: str) -> None:
    spec = importlib.util.spec_from_file_location(
        "vl_eval_explanations", ROOT / "scripts" / "eval_explanations.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert module.main(["--provider", bad]) == 2
