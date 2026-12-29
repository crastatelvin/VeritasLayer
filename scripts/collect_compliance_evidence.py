#!/usr/bin/env python3
"""Collect a signed-hash compliance evidence report from the compliance center.

Calls ``POST /v1/compliance/reports`` for a framework and period using a
read-scoped organization API key. The API recomputes automation evidence,
persists it, writes a governance ledger event and returns the report with a
canonical ``report_hash``. This script verifies that hash locally before
writing an evidence packet (JSON) that can be retained for the SOC 2 evidence
folder. Never prints the API key.

Usage:
    uv run python scripts/collect_compliance_evidence.py \\
        --base-url http://127.0.0.1:8000 \\
        --api-key "$VERITAS_API_KEY" \\
        --framework soc2_subset \\
        --output /tmp/soc2-evidence.json

Exit codes: 0 success, 1 hash mismatch or API error, 2 usage/input error.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx

from veritas_verify.canonical import canonicalize, format_hash, sha256_bytes

KIND = "veritaslayer.compliance_evidence.v1"


def _utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def _iso(value: datetime) -> str:
    return _utc(value).isoformat().replace("+00:00", "Z")


def default_period(now: datetime | None = None, days: int = 30) -> tuple[str, str]:
    """Stable UTC window ending at the next midnight, matching the API default."""
    current = _utc(now or datetime.now(UTC))
    midnight = current.replace(hour=0, minute=0, second=0, microsecond=0)
    end = midnight + timedelta(days=1)
    start = end - timedelta(days=days)
    return _iso(start), _iso(end)


def compute_report_hash(report: dict[str, Any]) -> str:
    """Recompute the report hash exactly as the API does."""
    core = {
        key: value for key, value in report.items() if key not in {"report_hash", "ledger_event_id"}
    }
    return format_hash(sha256_bytes(canonicalize(core)))


def verify_report_hash(report: dict[str, Any]) -> bool:
    expected = report.get("report_hash")
    return isinstance(expected, str) and compute_report_hash(report) == expected


def collect_report(
    client: httpx.Client,
    *,
    framework: str,
    period_start: str,
    period_end: str,
) -> dict[str, Any]:
    response = client.post(
        "/v1/compliance/reports",
        json={
            "framework": framework,
            "period_start": period_start,
            "period_end": period_end,
        },
    )
    response.raise_for_status()
    report: Any = response.json()
    if not isinstance(report, dict):
        raise ValueError("compliance report response is not a JSON object")
    if not verify_report_hash(report):
        raise ValueError("compliance report hash verification failed")
    return report


def build_evidence(
    client: httpx.Client,
    *,
    framework: str,
    period_start: str,
    period_end: str,
    base_url: str,
    now: datetime | None = None,
) -> dict[str, Any]:
    report = collect_report(
        client,
        framework=framework,
        period_start=period_start,
        period_end=period_end,
    )
    return {
        "kind": KIND,
        "collected_at": _iso(now or datetime.now(UTC)),
        "base_url": base_url,
        "framework": framework,
        "period_start": period_start,
        "period_end": period_end,
        "report_hash_verified": True,
        "export_sha256": format_hash(sha256_bytes(canonicalize(report))),
        "report": report,
    }


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--base-url",
        default=os.environ.get("VERITAS_API_URL", "http://127.0.0.1:8000"),
    )
    parser.add_argument(
        "--api-key",
        default=os.environ.get("VERITAS_API_KEY"),
        help="read-scoped API key (or VERITAS_API_KEY)",
    )
    parser.add_argument("--framework", default="soc2_subset")
    parser.add_argument("--period-start", default=None, help="ISO-8601 UTC timestamp")
    parser.add_argument("--period-end", default=None, help="ISO-8601 UTC timestamp")
    parser.add_argument("--days", type=int, default=30, help="default window length in days")
    parser.add_argument("--output", type=Path, default=None, help="write JSON packet to file")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = _parser()
    args = parser.parse_args(argv)
    if not args.api_key:
        parser.error("--api-key or VERITAS_API_KEY is required")
    if (args.period_start is None) != (args.period_end is None):
        parser.error("--period-start and --period-end must be provided together")
    if args.days < 1 or args.days > 366:
        parser.error("--days must be between 1 and 366")
    if args.period_start is not None and args.period_end is not None:
        try:
            start = _utc(datetime.fromisoformat(args.period_start.replace("Z", "+00:00")))
            end = _utc(datetime.fromisoformat(args.period_end.replace("Z", "+00:00")))
        except ValueError as exc:
            parser.error(f"invalid period timestamp: {exc}")
        if end <= start:
            parser.error("--period-end must be after --period-start")
        period_start, period_end = _iso(start), _iso(end)
    else:
        period_start, period_end = default_period(days=args.days)

    base_url = args.base_url.rstrip("/")
    try:
        with httpx.Client(
            base_url=base_url,
            headers={"Authorization": f"Bearer {args.api_key}"},
            timeout=30.0,
        ) as client:
            evidence = build_evidence(
                client,
                framework=args.framework,
                period_start=period_start,
                period_end=period_end,
                base_url=base_url,
            )
    except (httpx.HTTPError, ValueError) as exc:
        print(f"compliance evidence collection failed: {exc}", file=sys.stderr)
        return 1

    rendered = json.dumps(evidence, indent=2, ensure_ascii=False) + "\n"
    if args.output is not None:
        args.output.write_text(rendered, encoding="utf-8")
    else:
        print(rendered, end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
