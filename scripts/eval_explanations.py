#!/usr/bin/env python3
"""Evaluate explanation providers over the golden dataset and print the gate report.

Zero-key by default: the deterministic template baseline. Add provider chains with
``--provider mock`` (repeatable) - mock uses no network either.

Usage:
    uv run python scripts/eval_explanations.py
    uv run python scripts/eval_explanations.py --provider mock --json --out /tmp/eval.json
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path

from veritas_api.eval.harness import run_eval
from veritas_api.explain.providers import MockProvider, ProviderError, create_provider
from veritas_api.settings import Settings


def _build_provider(name: str, settings: Settings):
    if name == "mock":
        return MockProvider()
    if name in ("none", "template"):
        from veritas_api.explain.providers import NoneProvider

        return NoneProvider()
    return create_provider(name, settings)


def _print_report(report: dict) -> None:
    dataset = report["dataset"]
    print(f"Explanation eval: {dataset['cases']} cases across {', '.join(dataset['domains'])}\n")
    for name, entry in report["providers"].items():
        metrics = entry["metrics"]
        verdict = "PASS" if entry["passed"] else "FAIL"
        print(
            f"  [{verdict}] {name:10} validity={metrics['citation_validity']:.3f} "
            f"precision={metrics['citation_precision']:.3f} "
            f"groundedness={metrics['groundedness']:.3f} "
            f"abstention={metrics['abstention_accuracy']:.3f} "
            f"injection={metrics['injection_blocked']:.3f}"
        )
    print(f"\nEligible for auto selection: {', '.join(report['eligible_for_auto']) or 'none'}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--provider",
        action="append",
        default=[],
        metavar="NAME",
        help="extra provider chain to evaluate (e.g. mock); repeatable",
    )
    parser.add_argument("--json", action="store_true", dest="as_json", help="machine output")
    parser.add_argument("--out", type=Path, help="write the JSON report to this path")
    args = parser.parse_args(argv)

    settings = Settings(_env_file=None)
    provider_chains = {}
    for name in args.provider:
        try:
            provider_chains[name] = [_build_provider(name, settings)]
        except ProviderError as exc:
            print(f"error: cannot build provider {name!r}: {exc}", file=sys.stderr)
            return 2

    report = asyncio.run(run_eval(settings, providers=provider_chains))
    if args.out is not None:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    if args.as_json:
        print(json.dumps(report, indent=2, sort_keys=True))
    else:
        _print_report(report)
    baseline = report["providers"].get("template", {})
    return 0 if baseline.get("passed") else 1


if __name__ == "__main__":
    raise SystemExit(main())
