"""Tests for encrypted tenant LLM settings and the explanation budget."""

from __future__ import annotations

import uuid
from pathlib import Path

import httpx
import pytest

from veritas_api.crypto import LocalKeyProvider
from veritas_api.db import tenant_connection
from veritas_api.explain.budget import explanation_budget
from veritas_api.explain.tenant_llm import get_tenant_llm_settings, set_tenant_llm_settings

from .helpers import ingest as _ingest
from .helpers import ingest_auth as _ingest_auth
from .helpers import ingest_body as _ingest_body
from .helpers import register_user


def _provider(api_settings) -> LocalKeyProvider:  # type: ignore[no-untyped-def]
    return LocalKeyProvider(Path(api_settings.data_dir) / "keys")


async def test_tenant_llm_key_roundtrip_and_at_rest_encryption(
    api_client: httpx.AsyncClient, api_settings, db_conn
) -> None:
    user = await register_user(api_client)
    org_id = uuid.UUID(user["org"]["id"])
    provider = _provider(api_settings)
    raw_key = "sk-tenant-secret-abcd1234"

    async with tenant_connection(api_settings, org_id=org_id) as conn:
        config = await set_tenant_llm_settings(
            conn,
            org_id,
            provider="openai",
            model="gpt-test",
            api_key=raw_key,
            key_provider=provider,
        )
    assert config.provider == "openai"
    assert config.key_last4 == "1234"

    with db_conn.cursor() as cur:
        cur.execute(
            "SELECT api_key_enc FROM tenant_llm_settings WHERE org_id = %s", (user["org"]["id"],)
        )
        stored = cur.fetchone()[0]
    assert stored is not None
    assert raw_key.encode() not in stored

    async with tenant_connection(api_settings, org_id=org_id) as conn:
        loaded, decrypted = await get_tenant_llm_settings(conn, org_id, provider, include_key=True)
        without_key, no_key = await get_tenant_llm_settings(conn, org_id, provider)
    assert loaded is not None and loaded.provider == "openai"
    assert decrypted == raw_key
    assert without_key is not None and without_key.key_last4 == "1234"
    assert no_key is None

    # Changing provider without supplying a new key clears it (the AAD binds provider).
    async with tenant_connection(api_settings, org_id=org_id) as conn:
        changed = await set_tenant_llm_settings(
            conn, org_id, provider="anthropic", key_provider=provider
        )
        _, after_change = await get_tenant_llm_settings(conn, org_id, provider, include_key=True)
    assert changed.key_last4 is None
    assert after_change is None


async def test_tenant_llm_settings_are_tenant_isolated(
    api_client: httpx.AsyncClient, client_factory, api_settings
) -> None:
    first = await register_user(api_client)
    other = client_factory()
    second = await register_user(other)
    provider = _provider(api_settings)

    async with tenant_connection(api_settings, org_id=uuid.UUID(first["org"]["id"])) as conn:
        await set_tenant_llm_settings(
            conn,
            uuid.UUID(first["org"]["id"]),
            provider="openai",
            api_key="sk-first-org-9999",
            key_provider=provider,
        )

    async with tenant_connection(api_settings, org_id=uuid.UUID(second["org"]["id"])) as conn:
        assert (
            await get_tenant_llm_settings(
                conn, uuid.UUID(second["org"]["id"]), provider, include_key=True
            )
            is None
        )


async def test_unknown_provider_is_rejected(api_client: httpx.AsyncClient, api_settings) -> None:
    user = await register_user(api_client)
    org_id = uuid.UUID(user["org"]["id"])
    async with tenant_connection(api_settings, org_id=org_id) as conn:
        with pytest.raises(ValueError, match="unknown provider"):
            await set_tenant_llm_settings(
                conn, org_id, provider="skynet", key_provider=_provider(api_settings)
            )


async def test_explanation_budget_counts_only_llm_artifacts(
    api_client: httpx.AsyncClient, api_settings, db_conn
) -> None:
    user, key = await _ingest_auth(api_client)
    await _ingest(api_client, key["key"], _ingest_body(f"budget-{uuid.uuid4().hex[:8]}"))
    org_id = user["org"]["id"]
    with db_conn.cursor() as cur:
        cur.execute(
            "SELECT decision_id FROM decisions WHERE org_id = %s ORDER BY occurred_at LIMIT 1",
            (org_id,),
        )
        decision_id = cur.fetchone()[0]

    original = api_settings.llm_monthly_explanation_cap
    api_settings.llm_monthly_explanation_cap = 1
    try:
        async with tenant_connection(api_settings, org_id=uuid.UUID(org_id)) as conn:
            before = await explanation_budget(conn, uuid.UUID(org_id), api_settings)
        assert before.allowed is True and before.used == 0

        with db_conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO explanations (
                    org_id, decision_id, evidence_pack_hash, provider, model,
                    prompt_version, schema_version, generation_mode, output,
                    verification, artifact_hash
                ) VALUES (%s, %s, %s, 'mock', 'mock-1', 'p1', '1', 'llm_structural',
                          '{}'::jsonb, '{}'::jsonb, %s)
                """,
                (org_id, decision_id, bytes(32), bytes(32)),
            )
        db_conn.commit()

        async with tenant_connection(api_settings, org_id=uuid.UUID(org_id)) as conn:
            after = await explanation_budget(conn, uuid.UUID(org_id), api_settings)
        assert after.allowed is False
        assert (after.used, after.limit, after.remaining) == (1, 1, 0)
        assert after.reason is not None and "budget" in after.reason
    finally:
        api_settings.llm_monthly_explanation_cap = original
