"""``veritas-verify`` command line interface.

Exit codes (DESIGN §5.7): ``0`` bundle is valid, ``1`` bundle is invalid,
``2`` usage or IO error.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .verify import VerificationReport, VerifyOptions, verify_bundle


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="veritas-verify",
        description="Verify a VeritasLayer evidence bundle offline (no network access).",
    )
    parser.add_argument("bundle", type=Path, help="bundle directory or .zip")
    parser.add_argument(
        "--trust",
        action="append",
        default=[],
        metavar="FINGERPRINT",
        help="trusted signing-key fingerprint (sha256:...); repeatable",
    )
    parser.add_argument(
        "--trust-file",
        type=Path,
        metavar="PATH",
        help="file with one trusted fingerprint per line (# comments allowed)",
    )
    parser.add_argument(
        "--allow-unpinned",
        action="store_true",
        help="verify self-consistency without pinned keys (NOT recommended)",
    )
    parser.add_argument(
        "--require-anchors",
        action="store_true",
        help="require external anchor receipts (cryptographic verification is P1)",
    )
    parser.add_argument("--json", action="store_true", dest="as_json", help="machine output")
    return parser


def _read_trust_file(path: Path) -> list[str]:
    lines = path.read_text(encoding="utf-8").splitlines()
    return [line.strip() for line in lines if line.strip() and not line.strip().startswith("#")]


def _print_human(report: VerificationReport, bundle: Path) -> None:
    print("VeritasLayer bundle verification")
    print(f"  bundle:      {bundle}")
    print(f"  mode:        {report.mode or 'unknown'}")
    print(f"  org:         {report.org_id or 'unknown'}")
    print(
        f"  verified:    {report.streams} stream(s), {report.events} event(s), "
        f"{report.checkpoints} checkpoint(s), {report.proofs} proof(s), "
        f"{report.payloads} payload(s)"
    )
    if report.tombstones:
        print(f"  tombstones:  {len(report.tombstones)} expected erasure(s) covered")
    if report.anchors:
        print(f"  anchors:     {len(report.anchors)} receipt(s) bound to checkpoints")
    for warning in report.warnings:
        print(f"  warning: {warning}")
    if report.ok:
        print("  RESULT: OK - bundle is valid")
        return
    print("  RESULT: INVALID")
    for error in report.errors:
        print(f"    - {error}")


def main(argv: list[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    trust = list(args.trust)
    if args.trust_file is not None:
        try:
            trust.extend(_read_trust_file(args.trust_file))
        except OSError as exc:
            print(f"error: cannot read trust file: {exc}", file=sys.stderr)
            return 2
    if not args.bundle.exists():
        print(f"error: bundle not found: {args.bundle}", file=sys.stderr)
        return 2

    options = VerifyOptions(
        trust_fingerprints=frozenset(trust),
        allow_unpinned=args.allow_unpinned,
        require_anchors=args.require_anchors,
    )
    try:
        report = verify_bundle(args.bundle, options)
    except OSError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    if args.as_json:
        print(
            json.dumps({**report.as_dict(), "bundle": str(args.bundle)}, indent=2, sort_keys=True)
        )
    else:
        _print_human(report, args.bundle)
    return 0 if report.ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
