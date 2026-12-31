#!/usr/bin/env python3
"""One-command tamper-evidence demo.

Builds a small synthetic evidence bundle with a signed checkpoint, verifies it,
then changes one recorded event and verifies the copy again. The demo needs no
PostgreSQL, API server, Docker or LLM key; it exercises the same offline
verifier used for real export bundles.

Usage:
    uv run python scripts/demo_tamper.py
    python scripts/demo_tamper.py --json
    python scripts/demo_tamper.py --keep /tmp/opencode/vl-tamper-demo
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
import tempfile
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPT_DIR))

from tamper_sim import SCENARIOS, build_valid_bundle  # noqa: E402

from veritas_verify.verify import VerifyOptions, verify_bundle  # noqa: E402


def _event_edit_scenario() -> Any:
    return next(scenario for scenario in SCENARIOS if scenario.name == "event_edit")


def run_demo(root: Path) -> dict[str, Any]:
    valid_dir = root / "valid-bundle"
    tampered_dir = root / "tampered-bundle"
    valid, signer = build_valid_bundle(valid_dir)
    options = VerifyOptions(trust_fingerprints=frozenset({signer.public_key().fingerprint}))

    baseline = verify_bundle(valid, options)
    if not baseline.ok:
        raise RuntimeError(f"demo bundle failed before tampering: {baseline.errors}")

    shutil.copytree(valid, tampered_dir)
    _event_edit_scenario().mutate(tampered_dir)
    tampered = verify_bundle(tampered_dir, options)

    return {
        "valid": {
            "ok": baseline.ok,
            "events": baseline.events,
            "checkpoints": baseline.checkpoints,
            "payloads": baseline.payloads,
            "bundle": str(valid),
        },
        "tampered": {
            "ok": tampered.ok,
            "events": tampered.events,
            "checkpoints": tampered.checkpoints,
            "payloads": tampered.payloads,
            "first_error": tampered.errors[0] if tampered.errors else None,
            "error_count": len(tampered.errors),
            "bundle": str(tampered_dir),
        },
        "detected": not tampered.ok,
        "trust_fingerprint": signer.public_key().fingerprint,
    }


def _print_human(result: dict[str, Any]) -> None:
    valid = result["valid"]
    tampered = result["tampered"]
    print("VeritasLayer tamper-evidence demo")
    print("=" * 34)
    print()
    print("1. Generated a synthetic evidence bundle with 4 hash-chained events,")
    print("   encrypted payload files and one signed Merkle checkpoint.")
    print(f"   Trust key: {result['trust_fingerprint']}")
    print()
    print("2. Verified the untouched bundle with the pinned trust key...")
    print(
        f"   PASS: {valid['events']} events, {valid['checkpoints']} checkpoint(s), "
        f"{valid['payloads']} payload(s)"
    )
    print()
    print("3. Tampered with a copy: changed event 2's event_type from")
    print("   decision.recorded to decision.tampered (a simulated audit-log edit).")
    print()
    print("4. Verified the tampered bundle with the same key...")
    if tampered["ok"]:
        print("   FAIL: verifier accepted the tampered bundle; the demo is broken.")
    else:
        print("   DETECTED: verifier rejected the tampered bundle.")
        print(f"   First error: {tampered['first_error']}")
        print(f"   Total verification errors: {tampered['error_count']}")
    print()
    print("The event hash chain binds every record to the previous hash and the")
    print("checkpoint commits the Merkle root under the signing key. Editing an")
    print("event breaks recomputation even if a database row or JSON file is changed.")
    print()
    print("Try the full scenario suite: uv run python scripts/tamper_sim.py")
    print("Verify a real export:       veritas-verify --trust <fingerprint> <bundle>")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", action="store_true", dest="as_json", help="emit JSON result")
    parser.add_argument("--keep", type=Path, help="retain generated bundles in this directory")
    args = parser.parse_args(argv)

    if args.keep is not None:
        args.keep.mkdir(parents=True, exist_ok=True)
        root = args.keep
        result = run_demo(root)
    else:
        with tempfile.TemporaryDirectory(prefix="vl-demo-tamper-") as tmp:
            result = run_demo(Path(tmp))

    if args.as_json:
        print(json.dumps(result, indent=2))
    else:
        _print_human(result)

    return 0 if result["detected"] and result["valid"]["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
