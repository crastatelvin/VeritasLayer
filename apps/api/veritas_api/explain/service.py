"""Explanation generation, versioning and ledger governance events."""

from __future__ import annotations

import uuid
from typing import Any

from psycopg.types.json import Jsonb

from veritas_verify.canonical import canonicalize, sha256_bytes

from ..billing.service import record_explanation_usage
from ..crypto import LocalKeyProvider
from ..db import DbConnection, execute, fetchall, fetchone
from ..ledger.access import append_inline_event
from ..settings import Settings
from ..storage import ObjectStore
from .evidence import build_evidence_pack
from .pipeline import generate_explanation_output
from .providers.base import LLMProvider

EXPLAIN_BUILD = "explain.build"


async def generate_explanation(
    conn: DbConnection,
    settings: Settings,
    org_id: uuid.UUID,
    decision_id: str,
    *,
    actor: dict[str, str],
    created_by: uuid.UUID | None,
    object_store: ObjectStore,
    key_provider: LocalKeyProvider,
    force: bool = False,
    providers: list[LLMProvider] | None = None,
    verifier: LLMProvider | None = None,
    nonce: str | None = None,
) -> dict[str, Any]:
    """Build (or return the cached) template explanation for a decision.

    Zero-key path: no LLM is called. The artifact is versioned: regenerating
    supersedes the previous current row and appends ``explanation.generated`` to
    the governance stream with the artifact hash (never the prose).
    """
    pack = await build_evidence_pack(
        conn, org_id, decision_id, key_provider=key_provider, object_store=object_store
    )
    outcome = await generate_explanation_output(
        settings, pack, providers=providers, verifier=verifier, nonce=nonce
    )
    output = outcome.output
    verification = outcome.verification
    generation_mode = outcome.generation_mode
    artifact_hash = sha256_bytes(canonicalize({"output": output, "verification": verification}))

    existing = await fetchone(
        conn,
        """
        SELECT * FROM explanations
        WHERE org_id = %s AND decision_id = %s AND status = 'current'
          AND evidence_pack_hash = %s AND provider = %s AND generation_mode = %s
        LIMIT 1
        """,
        (
            org_id,
            decision_id,
            bytes.fromhex(pack.pack_hash),
            outcome.provider,
            generation_mode,
        ),
    )
    if existing is not None and not force:
        return existing

    if existing is not None:
        await execute(
            conn,
            "UPDATE explanations SET status = 'superseded' WHERE id = %s",
            (existing["id"],),
        )

    row = await fetchone(
        conn,
        """
        INSERT INTO explanations (
            org_id, decision_id, evidence_pack_hash, provider, model, prompt_version,
            schema_version, generation_mode, output, verification, artifact_hash, created_by
        ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
        RETURNING *
        """,
        (
            org_id,
            decision_id,
            bytes.fromhex(pack.pack_hash),
            outcome.provider,
            outcome.model,
            outcome.prompt_version,
            outcome.schema_version,
            generation_mode,
            Jsonb(output),
            Jsonb(verification),
            artifact_hash,
            created_by,
        ),
    )
    assert row is not None
    await record_explanation_usage(conn, org_id)

    decision = await fetchone(
        conn,
        "SELECT project_id FROM decisions WHERE org_id = %s AND decision_id = %s",
        (org_id, decision_id),
    )
    await append_inline_event(
        conn,
        org_id=org_id,
        project_id=decision["project_id"] if decision else uuid.UUID(int=0),
        stream_id="governance",
        event_type="explanation.generated",
        actor=actor,
        payload_inline={
            "explanation_id": str(row["id"]),
            "decision_id": decision_id,
            "artifact_hash": f"sha256:{artifact_hash.hex()}",
            "evidence_pack_hash": f"sha256:{pack.pack_hash}",
            "generation_mode": generation_mode,
            "provider": outcome.provider,
            "model": outcome.model,
        },
    )
    return row


async def list_explanations(
    conn: DbConnection, org_id: uuid.UUID, decision_id: str
) -> list[dict[str, Any]]:
    return await fetchall(
        conn,
        """
        SELECT * FROM explanations
        WHERE org_id = %s AND decision_id = %s
        ORDER BY created_at DESC, id
        """,
        (org_id, decision_id),
    )


async def get_explanation(
    conn: DbConnection, org_id: uuid.UUID, explanation_id: uuid.UUID
) -> dict[str, Any] | None:
    return await fetchone(
        conn, "SELECT * FROM explanations WHERE org_id = %s AND id = %s", (org_id, explanation_id)
    )


async def explain_build(payload: dict[str, Any], *, settings: Settings) -> None:
    """Worker entry point for ``explain.build`` jobs (auto-explain, regeneration)."""
    from ..db import tenant_connection
    from ..services import build_key_provider, build_object_store

    org_id = uuid.UUID(payload["org_id"])
    async with tenant_connection(settings, org_id=org_id) as conn:
        await generate_explanation(
            conn,
            settings,
            org_id,
            payload["decision_id"],
            actor={"type": "system", "id": "vl-worker"},
            created_by=None,
            object_store=build_object_store(settings),
            key_provider=build_key_provider(settings),
            force=bool(payload.get("force", False)),
        )
