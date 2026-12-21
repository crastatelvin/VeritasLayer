#!/usr/bin/env python3
"""End-to-end smoke test against a running VeritasLayer API.

Registers a user, ingests a trace with a decision, reads it back, generates an
explanation, exports a proof bundle and verifies that bundle offline with the
``veritas_verify`` library. Requires the API on :8000 (``make dev-api``) with a
migrated database.

Usage:
    make smoke            # or: uv run python scripts/smoke.py
"""

from __future__ import annotations

import asyncio
import io
import json
import os
import sys
import tempfile
import uuid
import zipfile
from datetime import UTC, datetime
from pathlib import Path

import httpx

from veritas_verify.verify import VerifyOptions, verify_bundle


def _require(response: httpx.Response, expected: int) -> dict:
    if response.status_code != expected:
        try:
            detail = response.json().get("detail")
        except ValueError:
            detail = response.text[:200]
        raise RuntimeError(
            f"{response.request.method} {response.request.url.path} -> "
            f"{response.status_code} (expected {expected}): {detail}"
        )
    return response.json()


async def run_smoke(client: httpx.AsyncClient) -> dict[str, str]:
    """Run every smoke step against ``client``; returns a step -> result mapping."""
    steps: dict[str, str] = {}
    _require(await client.get("/healthz"), 200)
    steps["healthz"] = "ok"
    _require(await client.get("/readyz"), 200)
    steps["readyz"] = "ok"
    version = _require(await client.get("/v1/version"), 200)
    steps["version"] = str(version["version"])

    suffix = uuid.uuid4().hex[:10]
    now = datetime.now(UTC)
    register = _require(
        await client.post(
            "/v1/auth/register",
            json={
                "email": f"smoke-{suffix}@example.test",
                "password": "correct horse battery staple",
                "name": "Smoke Test",
                "org_name": f"Smoke {suffix}",
            },
        ),
        201,
    )
    org_id = register["org"]["id"]
    csrf = client.cookies.get("vl_csrf")
    if not csrf:
        raise RuntimeError("registration did not set the CSRF cookie")
    headers = {"X-VL-CSRF": csrf}
    key = _require(
        await client.post(
            "/v1/api-keys", json={"name": "smoke", "scopes": ["ingest", "read"]}, headers=headers
        ),
        201,
    )
    agent = f"smoke-{suffix}"
    stream = f"agent:{agent}:production"
    _require(
        await client.post(
            "/v1/ingest",
            headers={"Authorization": f"Bearer {key['key']}", "Idempotency-Key": uuid.uuid4().hex},
            json={
                "agent": {"name": agent, "version": "1.0.0"},
                "environment": "production",
                "trace": {
                    "trace_id": uuid.uuid4().hex,
                    "name": "smoke trace",
                    "status": "ok",
                    "started_at": now.isoformat(),
                    "ended_at": now.isoformat(),
                },
                "decisions": [
                    {
                        "decision_type": "smoke_decision",
                        "outcome": "allow",
                        "risk": "low",
                        "summary": "Smoke decision with synthetic evidence.",
                        "evidence": [
                            {"kind": "document", "label": "Synthetic doc", "content": "ok"}
                        ],
                    }
                ],
            },
        ),
        201,
    )
    steps["ingest"] = "ok"

    decisions = _require(await client.get("/v1/decisions"), 200)["items"]
    if not decisions:
        raise RuntimeError("ingested decision is not visible")
    decision_id = decisions[0]["decision_id"]
    steps["decision"] = decision_id

    explanation = _require(
        await client.post(f"/v1/decisions/{decision_id}/explain", json={}, headers=headers), 201
    )
    if not explanation["output"]["reasoning_steps"]:
        raise RuntimeError("explanation has no reasoning steps")
    steps["explain"] = explanation["generation_mode"]

    export = _require(
        await client.post(
            "/v1/exports",
            json={"kind": "proof_bundle", "stream_ids": [stream]},
            headers=headers,
        ),
        201,
    )
    if export["status"] != "ready":
        raise RuntimeError(f"export is {export['status']}, expected ready")
    steps["export"] = export["id"]

    download = await client.get(f"/v1/exports/{export['id']}/download")
    if download.status_code != 200:
        raise RuntimeError(f"download -> {download.status_code}")
    with zipfile.ZipFile(io.BytesIO(download.content)) as archive:
        manifest = json.loads(archive.read("manifest.json"))
    with tempfile.TemporaryDirectory(prefix="vl-smoke-") as tmp:
        bundle_path = Path(tmp) / "bundle.zip"
        bundle_path.write_bytes(download.content)
        report = verify_bundle(
            bundle_path,
            VerifyOptions(trust_fingerprints=frozenset(manifest["key_fingerprints_required"])),
        )
    if not report.ok:
        raise RuntimeError("downloaded bundle failed verification: " + "; ".join(report.errors[:3]))
    steps["bundle"] = "verified"
    steps["org"] = org_id
    return steps


def main() -> int:
    base_url = os.environ.get("VERITAS_API_URL", "http://127.0.0.1:8000")

    async def _run() -> dict[str, str]:
        async with httpx.AsyncClient(base_url=base_url, timeout=60.0) as client:
            return await run_smoke(client)

    try:
        steps = asyncio.run(_run())
    except httpx.HTTPError as exc:
        print(
            f"error: cannot reach the API at {base_url}: {exc}\n"
            "Start Postgres and the API first: `make db && make dev-api`.",
            file=sys.stderr,
        )
        return 2
    except RuntimeError as exc:
        print(f"smoke failed: {exc}", file=sys.stderr)
        return 1
    for name, value in steps.items():
        print(f"  {name:10} {value}")
    print("smoke passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
