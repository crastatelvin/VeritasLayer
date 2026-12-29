"""Hardening checks: rate limits, CSRF coverage, log scrubbing and SSRF issuer rules."""

from __future__ import annotations

import logging
import re
import uuid

import httpx
import pytest

from veritas_api.db import tenant_connection
from veritas_api.errors import ValidationFailed
from veritas_api.identity.oidc import check_issuer
from veritas_api.identity.permissions import ROUTE_PERMISSIONS
from veritas_api.log import JsonFormatter, scrub
from veritas_api.ratelimit import fixed_window

from .helpers import register_user

_PATH_PARAM = re.compile(r"\{([^}]+)\}")


def _concrete_path(path: str) -> str:
    return _PATH_PARAM.sub(lambda _match: str(uuid.uuid4()), path)


async def test_fixed_window_counts_and_reports_retry_after(api_settings) -> None:
    async with tenant_connection(api_settings) as conn:
        key = f"test:{uuid.uuid4().hex}"
        assert await fixed_window(conn, [key], 2) == (True, 0)
        assert await fixed_window(conn, [key], 2) == (True, 0)
        allowed, retry_after = await fixed_window(conn, [key], 2)
        assert allowed is False
        assert retry_after >= 1
        other = f"test:{uuid.uuid4().hex}"
        assert await fixed_window(conn, [other], 2) == (True, 0)


async def test_fixed_window_counts_multiple_buckets_in_one_statement(api_settings) -> None:
    async with tenant_connection(api_settings) as conn:
        user_bucket = f"user:{uuid.uuid4().hex}"
        org_bucket = f"org:{uuid.uuid4().hex}"
        assert await fixed_window(conn, [user_bucket, org_bucket], 2) == (True, 0)
        # Key order does not matter, and both buckets are counted together.
        assert await fixed_window(conn, [org_bucket, user_bucket], 2) == (True, 0)
        allowed, retry_after = await fixed_window(conn, [user_bucket, org_bucket], 2)
        assert allowed is False
        assert retry_after >= 1
        async with conn.cursor() as cur:
            await cur.execute(
                "SELECT key, count FROM rate_limits WHERE key = ANY(%s) ORDER BY key",
                ([user_bucket, org_bucket],),
            )
            rows = await cur.fetchall()
        assert {row["key"]: row["count"] for row in rows} == {
            user_bucket: 3,
            org_bucket: 3,
        }


async def test_fixed_window_rejects_when_any_bucket_exceeds_limit(api_settings) -> None:
    async with tenant_connection(api_settings) as conn:
        hot_bucket = f"user:{uuid.uuid4().hex}"
        fresh_bucket = f"org:{uuid.uuid4().hex}"
        assert await fixed_window(conn, [hot_bucket], 2) == (True, 0)
        assert await fixed_window(conn, [hot_bucket], 2) == (True, 0)
        # The hot bucket is now over the limit; the fresh bucket still gets
        # incremented because rejected requests count too.
        allowed, retry_after = await fixed_window(conn, [fresh_bucket, hot_bucket], 2)
        assert allowed is False
        assert retry_after >= 1
        async with conn.cursor() as cur:
            await cur.execute(
                "SELECT key, count FROM rate_limits WHERE key = ANY(%s) ORDER BY key",
                ([hot_bucket, fresh_bucket],),
            )
            rows = await cur.fetchall()
        assert {row["key"]: row["count"] for row in rows} == {
            hot_bucket: 3,
            fresh_bucket: 1,
        }


async def test_fixed_window_non_durable_relaxes_only_local_synchronous_commit(
    api_settings,
) -> None:
    async with tenant_connection(api_settings) as conn:
        key = f"test:{uuid.uuid4().hex}"
        assert await fixed_window(conn, [key], 1, durable=False) == (True, 0)
        async with conn.cursor() as cur:
            await cur.execute("SHOW synchronous_commit")
            row = await cur.fetchone()
        assert row["synchronous_commit"] == "off"
        allowed, retry_after = await fixed_window(conn, [key], 1, durable=False)
        assert allowed is False
        assert retry_after >= 1
    # Default (durable) calls keep the configured synchronous_commit setting.
    async with tenant_connection(api_settings) as conn:
        await fixed_window(conn, [f"test:{uuid.uuid4().hex}"], 5)
        async with conn.cursor() as cur:
            await cur.execute("SHOW synchronous_commit")
            row = await cur.fetchone()
        assert row["synchronous_commit"] != "off"


async def test_api_rate_limit_returns_429_with_retry_after(
    api_client: httpx.AsyncClient, api_settings
) -> None:
    await register_user(api_client)
    api_settings.rate_limit_api_per_min = 2
    response = None
    for _ in range(8):
        response = await api_client.get("/v1/auth/me")
        if response.status_code == 429:
            break
    assert response is not None
    assert response.status_code == 429, response.text
    assert response.headers["retry-after"]
    problem = response.json()
    assert problem["code"] == "rate_limited"
    assert problem["status"] == 429


async def test_org_rate_limit_returns_429(api_client: httpx.AsyncClient, api_settings) -> None:
    await register_user(api_client)
    api_settings.rate_limit_org_per_min = 1
    response = None
    for _ in range(4):
        response = await api_client.get("/v1/auth/me")
        if response.status_code == 429:
            break
    assert response is not None and response.status_code == 429, response.text
    assert response.headers["retry-after"]


async def test_every_mutating_route_requires_csrf(
    api_client: httpx.AsyncClient, api_settings
) -> None:
    await register_user(api_client)
    api_settings.rate_limit_api_per_min = 10_000
    failures: list[str] = []
    for method, path in sorted(ROUTE_PERMISSIONS):
        if method in ("GET", "HEAD"):
            continue
        response = await api_client.request(method, _concrete_path(path))
        if response.status_code != 403:
            failures.append(f"{method} {path}: {response.status_code}")
    assert failures == [], "\n".join(failures)


def test_log_scrubbing_redacts_secrets() -> None:
    text = scrub(
        "Authorization: Bearer abc.def.ghi password=hunter2 "
        "vl_live_secret123456 sk-abcdefghijklmnop"
    )
    for secret in ("abc.def.ghi", "hunter2", "vl_live_secret123456", "sk-abcdefghijklmnop"):
        assert secret not in text
    record = logging.LogRecord(
        "veritas.test", logging.INFO, __file__, 1, "token=abc123 leaked", None, None
    )
    output = JsonFormatter().format(record)
    assert "abc123" not in output
    assert "[REDACTED]" in output


def test_oidc_issuer_blocks_private_and_plain_http_hosts() -> None:
    for issuer in (
        "https://169.254.169.254",
        "https://10.0.0.5/x",
        "https://127.0.0.1",
        "https://192.168.1.1",
        "http://example.test",
        "ftp://example.test",
    ):
        with pytest.raises(ValidationFailed):
            check_issuer(issuer, allow_http_localhost=False)
    assert check_issuer("https://idp.example.test", allow_http_localhost=False) == (
        "https://idp.example.test"
    )
    assert check_issuer("http://127.0.0.1:8080", allow_http_localhost=True) == (
        "http://127.0.0.1:8080"
    )
