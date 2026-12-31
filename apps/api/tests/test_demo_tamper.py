"""Smoke test for the one-command tamper demo."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]


def test_demo_tamper_json_reports_valid_bundle_and_detection() -> None:
    result = subprocess.run(  # noqa: S603 - fixed repo-local script and interpreter
        [sys.executable, str(ROOT / "scripts" / "demo_tamper.py"), "--json"],
        cwd=ROOT,
        check=False,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode == 0, result.stderr
    payload = json.loads(result.stdout)
    assert payload["valid"]["ok"] is True
    assert payload["valid"]["events"] == 4
    assert payload["detected"] is True
    assert payload["tampered"]["ok"] is False
    assert "event_hash mismatch" in payload["tampered"]["first_error"]
