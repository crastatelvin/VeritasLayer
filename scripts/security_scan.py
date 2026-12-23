#!/usr/bin/env python
"""HTTP security baseline for a running API (the ZAP-baseline equivalent here).

    uv run python scripts/security_scan.py --base-url http://127.0.0.1:8000

ZAP needs a Java runtime that is not available in this environment, so this
script performs the same class of passive/active checks that a baseline scan
covers for this API: security headers, cookie flags, authentication boundaries,
CSRF and Origin enforcement, CORS allowlisting, error hygiene, body limits,
content-type handling and path traversal. It registers a throwaway user.

Exit code 0 when there are no high/critical findings, 1 otherwise, 2 on error.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
import uuid
from dataclasses import dataclass

import httpx

HIGH = "high"
MEDIUM = "medium"
LOW = "low"
INFO = "info"

_REQUIRED_HEADERS = (
    "x-content-type-options",
    "x-frame-options",
    "referrer-policy",
    "permissions-policy",
    "content-security-policy",
)


@dataclass
class Finding:
    check: str
    severity: str
    detail: str


async def _scan(base_url: str) -> list[Finding]:
    findings: list[Finding] = []

    def record(check: str, severity: str, detail: str) -> None:
        findings.append(Finding(check=check, severity=severity, detail=detail))

    async with httpx.AsyncClient(base_url=base_url, timeout=30.0) as client:
        # 1. Security headers on public and API responses.
        for path in ("/healthz", "/v1/version"):
            response = await client.get(path)
            for header in _REQUIRED_HEADERS:
                if header not in response.headers:
                    record("headers", HIGH, f"{path} is missing {header}")
            csp = response.headers.get("content-security-policy", "")
            if "frame-ancestors 'none'" not in csp:
                record("headers", MEDIUM, f"{path} CSP lacks frame-ancestors 'none'")
            if "strict-transport-security" not in response.headers:
                record("hsts", INFO, f"{path}: no HSTS (expected outside production)")

        # 2. Authentication is required on tenant endpoints.
        for path in (
            "/v1/decisions",
            "/v1/audit-log",
            "/v1/exports",
            "/v1/dsar",
            "/v1/webhooks",
            "/v1/usage",
        ):
            response = await client.get(path)
            if response.status_code != 401:
                record("authn", HIGH, f"{path} returned {response.status_code} without a session")

        # 3. Error hygiene: unknown routes are problem+json without internals.
        unknown = await client.get("/v1/definitely-not-a-route")
        if unknown.status_code != 404:
            record("error-hygiene", MEDIUM, f"unknown route returned {unknown.status_code}")
        body = unknown.text
        for leak in ("Traceback", "psycopg", "veritas_api/", 'File "'):
            if leak in body:
                record("error-hygiene", HIGH, f"unknown route leaks {leak!r}")
        if not unknown.headers.get("content-type", "").startswith("application/problem+json"):
            record("error-hygiene", LOW, "unknown route is not problem+json")

        # 4. Method handling.
        if (await client.post("/healthz")).status_code != 405:
            record("methods", LOW, "POST /healthz did not return 405")

        # 5. CORS: no wildcard and no reflection of a foreign origin.
        preflight = await client.options(
            "/v1/decisions",
            headers={
                "Origin": "https://evil.example",
                "Access-Control-Request-Method": "GET",
            },
        )
        if "access-control-allow-origin" in preflight.headers:
            record(
                "cors",
                HIGH,
                "foreign origin was allowed: " + preflight.headers["access-control-allow-origin"],
            )

        # 6. Register a throwaway user; check cookie flags.
        email = f"scan-{uuid.uuid4().hex[:12]}@example.test"
        registered = await client.post(
            "/v1/auth/register",
            json={
                "email": email,
                "password": "correct horse battery staple",
                "name": "Security Scan",
                "org_name": f"Security Scan {uuid.uuid4().hex[:6]}",
            },
        )
        if registered.status_code != 201:
            record("setup", HIGH, f"could not register a scan user: {registered.status_code}")
            return findings
        set_cookies = registered.headers.get_list("set-cookie")
        session_cookie = next((c for c in set_cookies if c.startswith("vl_session=")), "")
        csrf_cookie = next((c for c in set_cookies if c.startswith("vl_csrf=")), "")
        for flag, cookie in (("HttpOnly", session_cookie), ("SameSite=Lax", session_cookie)):
            if flag.lower() not in cookie.lower():
                record("cookies", HIGH, f"session cookie lacks {flag}")
        if "httponly" in csrf_cookie.lower():
            record("cookies", INFO, "CSRF cookie is HttpOnly; the SPA cannot read it")
        if "secure" not in session_cookie.lower():
            record(
                "cookies", INFO, "session cookie is not Secure (expected on plain-HTTP localhost)"
            )

        csrf = client.cookies.get("vl_csrf") or ""

        # 7. CSRF: a cookie mutation without the header is rejected.
        no_csrf = await client.post("/v1/api-keys", json={"name": "scan", "scopes": ["read"]})
        if no_csrf.status_code != 403:
            record("csrf", HIGH, f"mutation without CSRF returned {no_csrf.status_code}")
        # ... and with the token but a foreign Origin.
        foreign = await client.post(
            "/v1/api-keys",
            json={"name": "scan", "scopes": ["read"]},
            headers={"X-VL-CSRF": csrf, "Origin": "https://evil.example"},
        )
        if foreign.status_code != 403:
            record("csrf", HIGH, f"mutation from a foreign Origin returned {foreign.status_code}")
        # ... and with the token and no Origin (non-browser client) it succeeds.
        allowed = await client.post(
            "/v1/api-keys",
            json={"name": "scan", "scopes": ["ingest"]},
            headers={"X-VL-CSRF": csrf},
        )
        if allowed.status_code != 201:
            record("csrf", HIGH, f"legitimate mutation returned {allowed.status_code}")
        ingest_key = allowed.json().get("key", "")

        # 8. Request body limit.
        oversized = await client.post(
            "/v1/ingest",
            content=b"x" * (5 * 1024 * 1024 + 1024),
            headers={"Content-Type": "application/json"},
        )
        if oversized.status_code != 413:
            record("body-limit", MEDIUM, f"oversized body returned {oversized.status_code}")

    # 9. Ingest input handling with a scoped key.
    async with httpx.AsyncClient(base_url=base_url, timeout=30.0) as key_client:
        key_client.headers["Authorization"] = f"Bearer {ingest_key}"
        wrong_type = await key_client.post(
            "/v1/ingest", content="not json", headers={"Content-Type": "text/plain"}
        )
        if wrong_type.status_code not in (415, 422):
            record("input", MEDIUM, f"ingest with text/plain returned {wrong_type.status_code}")
        bad_json = await key_client.post(
            "/v1/ingest",
            content=b"{not json",
            headers={"Content-Type": "application/json", "Idempotency-Key": "scan-1"},
        )
        if bad_json.status_code != 422:
            record("input", MEDIUM, f"ingest with malformed JSON returned {bad_json.status_code}")
        traversal = await key_client.get("/v1/exports/..%2F..%2Fetc%2Fpasswd")
        if traversal.status_code == 200 or "root:" in traversal.text:
            record("traversal", HIGH, "path traversal reached the filesystem")

    return findings


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    try:
        findings = asyncio.run(_scan(args.base_url))
    except httpx.HTTPError as exc:
        print(f"scan failed: {exc}", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps([finding.__dict__ for finding in findings], indent=2))
    else:
        print(f"VeritasLayer security baseline → {args.base_url}")
        if not findings:
            print("  no findings")
        for finding in sorted(findings, key=lambda item: item.severity):
            print(f"  [{finding.severity:>8}] {finding.check}: {finding.detail}")
        counts: dict[str, int] = {}
        for finding in findings:
            counts[finding.severity] = counts.get(finding.severity, 0) + 1
        print(f"  summary: {counts or 'clean'}")
    return 1 if any(finding.severity in (HIGH, "critical") for finding in findings) else 0


if __name__ == "__main__":
    raise SystemExit(main())
