"""Shared test helpers for API tests."""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import httpx
from fastapi import FastAPI

from veritas_api.settings import Settings


def make_settings(**overrides: object) -> Settings:
    values: dict[str, object] = {
        "env": "test",
        "log_level": "WARNING",
        "cors_origins": "http://127.0.0.1:5173",
    }
    values.update(overrides)
    return Settings(_env_file=None, **values)  # type: ignore[arg-type]


@asynccontextmanager
async def make_client(
    app: FastAPI, *, raise_app_exceptions: bool = True
) -> AsyncIterator[httpx.AsyncClient]:
    transport = httpx.ASGITransport(app=app, raise_app_exceptions=raise_app_exceptions)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        yield client


PASSWORD = "correct horse battery staple"
ALLOWED_ORIGIN = "http://127.0.0.1:5173"


async def register_user(
    client: httpx.AsyncClient,
    *,
    email: str | None = None,
    org_name: str = "Acme AI",
    password: str = PASSWORD,
) -> dict:
    """Register a user (creating org/project/environment/session) and return the body."""
    response = await client.post(
        "/v1/auth/register",
        json={
            "email": email or f"user-{uuid.uuid4().hex[:12]}@example.test",
            "password": password,
            "name": "Test User",
            "org_name": f"{org_name} {uuid.uuid4().hex[:6]}",
        },
    )
    assert response.status_code == 201, response.text
    return response.json()


def csrf_headers(client: httpx.AsyncClient, *, origin: str = ALLOWED_ORIGIN) -> dict[str, str]:
    from veritas_api.identity.tokens import CSRF_COOKIE

    return {"X-VL-CSRF": client.cookies[CSRF_COOKIE], "Origin": origin}


async def create_api_key(
    client: httpx.AsyncClient, scopes: list[str], *, name: str = "test key"
) -> dict:
    response = await client.post(
        "/v1/api-keys", json={"name": name, "scopes": scopes}, headers=csrf_headers(client)
    )
    assert response.status_code == 201, response.text
    return response.json()


def iso_z(offset_seconds: int = 0) -> str:
    """UTC ISO-8601 timestamp with a Z suffix, offset from now."""
    from datetime import UTC, datetime, timedelta

    value = datetime.now(UTC) + timedelta(seconds=offset_seconds)
    return value.isoformat(timespec="milliseconds").replace("+00:00", "Z")


def ingest_body(agent_name: str, *, decision_summary: str = "Denied claim CLM-8841") -> dict:
    """A DESIGN §8.2-shaped ingest batch with one trace, two spans and one decision."""
    return {
        "agent": {
            "name": agent_name,
            "version": "2.3.1",
            "framework": "langgraph",
            "risk_class": "high",
        },
        "environment": "production",
        "trace": {
            "trace_id": uuid.uuid4().hex,
            "name": "evaluate_claim",
            "status": "ok",
            "started_at": iso_z(),
            "ended_at": iso_z(1),
            "attributes": {"model": "test-model"},
        },
        "spans": [
            {
                "span_id": "s1",
                "kind": "retrieval",
                "name": "policy_docs",
                "started_at": iso_z(),
                "ended_at": iso_z(1),
                "attributes": {"doc_ids": ["pol-17", "pol-42"]},
            },
            {
                "span_id": "s2",
                "parent_span_id": "s1",
                "kind": "llm",
                "name": "reason",
                "started_at": iso_z(),
                "ended_at": iso_z(1),
                "attributes": {"input_tokens": 912, "output_tokens": 144},
            },
        ],
        "decisions": [
            {
                "decision_type": "claim_denial",
                "subject_ref": "customer:9f2c",
                "outcome": "deny",
                "risk": "high",
                "summary": decision_summary,
                "rationale": (
                    "Policy 17 section 4.2 excludes conditions documented within 12 months."
                ),
                "evidence": [
                    {
                        "kind": "document",
                        "label": "Policy 17 §4.2",
                        "content": {
                            "text": "contact alice@example.com",
                            "api_key": "sk-super-secret-1234567890",
                        },
                        "source_uri": "kb://policies/17#4.2",
                    }
                ],
                "attributes": {"amount_usd": 4200},
            }
        ],
    }


async def ingest_auth(client: httpx.AsyncClient) -> tuple[dict, dict]:
    """Register a user and return (registration body, ingest-scoped API key)."""
    user = await register_user(client)
    key = await create_api_key(client, ["ingest"], name="ingest key")
    return user, key


async def ingest(
    client: httpx.AsyncClient,
    key: str,
    body: dict,
    *,
    idempotency_key: str | None = None,
) -> httpx.Response:
    return await client.post(
        "/v1/ingest",
        json=body,
        headers={
            "Authorization": f"Bearer {key}",
            "Idempotency-Key": idempotency_key or uuid.uuid4().hex,
        },
    )
