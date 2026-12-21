"""Invariant I7: switching LLM providers changes only metadata and prose.

The same evidence pack is explained with the deterministic template and two
different mock providers. The output/verification shapes, the stored artifact
columns, the evidence-pack hash and the ledger chain must be identical; only
provider metadata and prose may differ.
"""

from __future__ import annotations

import json
import uuid
from pathlib import Path

import httpx

from veritas_api.crypto import LocalKeyProvider
from veritas_api.db import fetchall, tenant_connection
from veritas_api.explain.pipeline import generate_explanation_output
from veritas_api.explain.providers import MockProvider, NoneProvider
from veritas_api.explain.service import generate_explanation
from veritas_api.storage import LocalFSStore
from veritas_verify.events import verify_event_chain

from .test_explain_pipeline import _pack


def _payload(ref: str, summary: str) -> dict:
    return {
        "summary": f"{summary} cites {ref}.",
        "reasoning_steps": [
            {"claim": f"{summary} step.", "evidence_refs": [ref], "support": "direct"}
        ],
        "assumptions": [],
        "caveats": [],
        "missing_evidence": [],
        "abstain": False,
        "abstain_reason": None,
    }


_PROVIDER_SPECIFIC_KEYS = {
    "openai",
    "anthropic",
    "google",
    "choices",
    "content_blocks",
    "candidates",
    "usage_metadata",
}


async def test_same_pack_across_providers_has_identical_shape(
    api_client: httpx.AsyncClient, api_settings
) -> None:
    pack = await _pack(api_client, api_settings)
    ref = pack.items[0].id

    template = await generate_explanation_output(api_settings, pack, providers=[NoneProvider()])
    provider_a = await generate_explanation_output(
        api_settings, pack, providers=[MockProvider(payload=_payload(ref, "Provider A"))]
    )
    provider_b = await generate_explanation_output(
        api_settings, pack, providers=[MockProvider(payload=_payload(ref, "Provider B"))]
    )

    outputs = [template.output, provider_a.output, provider_b.output]
    assert all(set(output) == set(outputs[0]) for output in outputs)
    assert all(
        set(step) == {"claim", "evidence_refs", "support"}
        for output in outputs
        for step in output["reasoning_steps"]
    )
    assert provider_a.output["summary"] != provider_b.output["summary"]
    assert template.provider == "none"
    assert (provider_a.provider, provider_b.provider) == ("mock", "mock")

    llm_verifications = [
        {
            key: value
            for key, value in outcome.verification.items()
            if key not in ("provider", "model")
        }
        for outcome in (provider_a, provider_b)
    ]
    assert set(llm_verifications[0]) == set(llm_verifications[1])


async def test_stored_artifacts_and_ledger_chain_are_provider_neutral(
    api_client: httpx.AsyncClient, api_settings, db_conn
) -> None:
    pack = await _pack(api_client, api_settings)
    ref = pack.items[0].id
    with db_conn.cursor() as cur:
        cur.execute("SELECT org_id FROM decisions WHERE decision_id = %s", (pack.decision_id,))
        user_org = cur.fetchone()[0]

    store = LocalFSStore(Path(api_settings.data_dir) / "objects")
    key_provider = LocalKeyProvider(Path(api_settings.data_dir) / "keys")

    async def run(provider: MockProvider) -> dict:
        async with tenant_connection(api_settings, org_id=user_org) as conn:
            return await generate_explanation(
                conn,
                api_settings,
                user_org,
                pack.decision_id,
                actor={"type": "user", "id": str(uuid.uuid4())},
                created_by=None,
                object_store=store,
                key_provider=key_provider,
                providers=[provider],
                force=True,
            )

    first = await run(MockProvider(payload=_payload(ref, "Provider A")))
    second = await run(MockProvider(payload=_payload(ref, "Provider B")))

    assert first["id"] != second["id"]
    assert set(first) == set(second)
    assert first["evidence_pack_hash"] == second["evidence_pack_hash"]
    assert set(first["output"]) == set(second["output"])
    assert first["output"]["summary"] != second["output"]["summary"]
    assert second["status"] == "current"
    with db_conn.cursor() as cur:
        cur.execute("SELECT status FROM explanations WHERE id = %s", (first["id"],))
        assert cur.fetchone()[0] == "superseded"

    for artifact in (first, second):
        serialized = json.dumps(artifact["output"]).lower()
        assert not any(f'"{key}"' in serialized for key in _PROVIDER_SPECIFIC_KEYS)

    async with tenant_connection(api_settings, org_id=user_org) as conn:
        governance = await fetchall(
            conn,
            """
            SELECT envelope FROM ledger_events
            WHERE org_id = %s AND stream_id = 'governance' AND event_type = 'explanation.generated'
            ORDER BY seq
            """,
            (user_org,),
        )
    assert len(governance) >= 2
    assert verify_event_chain([row["envelope"] for row in governance]) == []


def test_api_schema_exposes_no_provider_specific_fields(api_settings) -> None:  # type: ignore[no-untyped-def]
    from veritas_api.main import create_app

    schema_text = json.dumps(create_app(api_settings).openapi()).lower()
    for key in ("openai", "anthropic", "content_blocks", "candidates"):
        assert key not in schema_text
    assert "explanationdetail" in schema_text
