"""The tamper simulation must detect every scenario it applies."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import ModuleType

ROOT = Path(__file__).resolve().parents[3]


def _load_script() -> ModuleType:
    spec = importlib.util.spec_from_file_location(
        "vl_tamper_sim", ROOT / "scripts" / "tamper_sim.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def test_every_tamper_scenario_is_detected(tmp_path: Path) -> None:
    script = _load_script()
    results = script.run_scenarios(tmp_path)
    missed = [result["name"] for result in results if not result["detected"]]
    assert missed == [], f"verifier failed to detect tampering: {missed}"
    assert len(results) == len(script.SCENARIOS)


def test_cli_exit_zero_and_json_output(tmp_path: Path, capsys) -> None:  # type: ignore[no-untyped-def]
    import json

    script = _load_script()
    assert script.main(["--keep", str(tmp_path), "--json"]) == 0
    output = json.loads(capsys.readouterr().out)
    assert output["detected"] == output["total"] == len(script.SCENARIOS)
