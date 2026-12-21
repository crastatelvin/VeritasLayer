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
