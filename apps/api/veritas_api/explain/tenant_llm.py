"""Per-tenant LLM configuration with encrypted BYOK keys.

The provider API key is sealed with the tenant DEK (AES-256-GCM, AAD binds org and
provider) and only its last four characters are stored for display. The decrypted
key is returned only to in-process adapters - never through the API.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass

from ..crypto import LocalKeyProvider, decrypt_payload, encrypt_payload
from ..db import DbConnection, fetchone
from ..ledger.keys import get_or_create_tenant_dek
from .providers.registry import KNOWN_PROVIDERS


@dataclass(frozen=True)
class TenantLLMConfig:
    provider: str
    model: str | None
    base_url: str | None
    key_last4: str | None


def _aad(org_id: uuid.UUID, provider: str) -> bytes:
    return f"vl:llm-key:v1:{org_id}:{provider}".encode()


async def get_tenant_llm_settings(
    conn: DbConnection,
    org_id: uuid.UUID,
    key_provider: LocalKeyProvider,
    *,
    include_key: bool = False,
) -> tuple[TenantLLMConfig, str | None] | None:
    """Return the tenant configuration and (only when requested) the decrypted key."""
    row = await fetchone(
        conn,
        """
        SELECT provider, model, base_url, api_key_enc, key_last4
        FROM tenant_llm_settings WHERE org_id = %s
        """,
        (org_id,),
    )
    if row is None:
        return None
    config = TenantLLMConfig(
        provider=row["provider"],
        model=row["model"],
        base_url=row["base_url"],
        key_last4=row["key_last4"],
    )
    if not include_key or row["api_key_enc"] is None:
        return config, None
    tenant_dek = await get_or_create_tenant_dek(conn, org_id, key_provider)
    api_key = decrypt_payload(
        row["api_key_enc"], tenant_dek, _aad(org_id, row["provider"])
    ).decode()
    return config, api_key


async def set_tenant_llm_settings(
    conn: DbConnection,
    org_id: uuid.UUID,
    *,
    provider: str,
    model: str | None = None,
    base_url: str | None = None,
    api_key: str | None = None,
    updated_by: uuid.UUID | None = None,
    key_provider: LocalKeyProvider,
) -> TenantLLMConfig:
    """Create/update the tenant configuration; a provider change without a new key clears it."""
    if provider not in KNOWN_PROVIDERS:
        raise ValueError(f"unknown provider: {provider}")
    existing = await fetchone(
        conn,
        "SELECT provider, api_key_enc, key_last4 FROM tenant_llm_settings WHERE org_id = %s",
        (org_id,),
    )

    sealed: bytes | None
    last4: str | None
    if api_key is not None:
        if not api_key:
            raise ValueError("api_key must not be empty")
        tenant_dek = await get_or_create_tenant_dek(conn, org_id, key_provider)
        sealed = encrypt_payload(api_key.encode(), tenant_dek, _aad(org_id, provider))
        last4 = api_key[-4:]
    elif existing is not None and existing["provider"] == provider:
        sealed = existing["api_key_enc"]
        last4 = existing["key_last4"]
    else:
        # A key is bound to its provider by the AAD: never reuse it across providers.
        sealed = None
        last4 = None

    row = await fetchone(
        conn,
        """
        INSERT INTO tenant_llm_settings (
            org_id, provider, model, base_url, api_key_enc, key_last4, updated_by
        ) VALUES (%s, %s, %s, %s, %s, %s, %s)
        ON CONFLICT (org_id) DO UPDATE SET
            provider = EXCLUDED.provider,
            model = EXCLUDED.model,
            base_url = EXCLUDED.base_url,
            api_key_enc = EXCLUDED.api_key_enc,
            key_last4 = EXCLUDED.key_last4,
            updated_by = EXCLUDED.updated_by,
            updated_at = now()
        RETURNING provider, model, base_url, key_last4
        """,
        (org_id, provider, model, base_url, sealed, last4, updated_by),
    )
    assert row is not None
    return TenantLLMConfig(
        provider=row["provider"],
        model=row["model"],
        base_url=row["base_url"],
        key_last4=row["key_last4"],
    )
