#!/usr/bin/env python3
"""Seed a demo organisation with agents and decisions.

Creates (once) the demo org ``Acme AI`` with an owner user, an ingest API key,
a project/environment, and 200 decisions across 25 traces. Re-running is a
no-op. Development tool: connects as the database owner (no RLS role), never
run against production data.

Usage:
    uv run python scripts/seed.py
"""

from __future__ import annotations

import asyncio
import sys
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

from veritas_api.compliance.catalog import sync_catalog
from veritas_api.crypto import LocalKeyProvider
from veritas_api.db import DbConnection, fetchone, tenant_connection
from veritas_api.identity.dependencies import Principal
from veritas_api.identity.passwords import hash_password
from veritas_api.identity.tokens import generate_api_key
from veritas_api.ingest.schemas import IngestRequest
from veritas_api.ingest.service import ingest_batch
from veritas_api.settings import Settings
from veritas_api.storage import LocalFSStore
from veritas_verify.canonical import canonicalize, sha256_bytes

DEMO_ORG_SLUG = "demo-acme"
DEMO_EMAIL = "demo@veritaslayer.local"
DEMO_PASSWORD = "demo-password-123"  # noqa: S105 - local demo account, printed by the seed
BATCHES = 25
DECISIONS_PER_BATCH = 8


async def _bootstrap(conn: DbConnection, settings: Settings) -> dict | None:
    existing = await fetchone(
        conn, "SELECT id, name, slug FROM orgs WHERE slug = %s", (DEMO_ORG_SLUG,)
    )
    if existing is not None:
        return None
    org_id = uuid.uuid4()
    user_id = uuid.uuid4()
    project_id = uuid.uuid4()
    environment_id = uuid.uuid4()
    key_id = uuid.uuid4()
    api_key, prefix, last4, key_hash = generate_api_key(settings.api_key_pepper)
    await conn.execute(
        "INSERT INTO orgs (id, name, slug) VALUES (%s, 'Acme AI', %s)", (org_id, DEMO_ORG_SLUG)
    )
    await conn.execute(
        "INSERT INTO users (id, email, password_hash, name) VALUES (%s, %s, %s, 'Demo Owner')",
        (user_id, DEMO_EMAIL, hash_password(DEMO_PASSWORD)),
    )
    await conn.execute(
        "INSERT INTO org_memberships (org_id, user_id, role) VALUES (%s, %s, 'owner')",
        (org_id, user_id),
    )
    await conn.execute(
        """
        INSERT INTO projects (id, org_id, name, slug)
        VALUES (%s, %s, 'Claims Operations', 'claims')
        """,
        (project_id, org_id),
    )
    await conn.execute(
        """
        INSERT INTO environments (id, project_id, org_id, name, is_production)
        VALUES (%s, %s, %s, 'production', true)
        """,
        (environment_id, project_id, org_id),
    )
    await conn.execute(
        """
        INSERT INTO api_keys (
            id, org_id, project_id, name, key_prefix, key_hash, scopes, created_by
        )
        VALUES (%s, %s, %s, 'demo ingest', %s, %s, %s, %s)
        """,
        (
            key_id,
            org_id,
            project_id,
            prefix,
            key_hash,
            ["ingest", "read", "write", "admin"],
            user_id,
        ),
    )
    return {
        "org_id": org_id,
        "org_name": "Acme AI",
        "user_id": user_id,
        "project_id": project_id,
        "key_id": key_id,
        "api_key": api_key,
        "key_prefix": prefix,
        "key_last4": last4,
    }


def _batch_body(index: int, base: datetime) -> dict:
    occurred = base + timedelta(hours=index)
    agent = "claims-triage"
    trace_id = uuid.uuid4().hex
    spans = [
        {
            "span_id": f"s{index}-retrieval",
            "kind": "retrieval",
            "name": "policy_docs",
            "status": "ok",
            "started_at": occurred.isoformat(),
            "ended_at": (occurred + timedelta(milliseconds=180)).isoformat(),
            "attributes": {"doc_ids": ["pol-17", "pol-42"]},
        },
        {
            "span_id": f"s{index}-llm",
            "parent_span_id": f"s{index}-retrieval",
            "kind": "llm",
            "name": "reason",
            "status": "ok",
            "started_at": occurred.isoformat(),
            "ended_at": (occurred + timedelta(milliseconds=640)).isoformat(),
            "attributes": {"model": "demo-model", "input_tokens": 912, "output_tokens": 144},
        },
    ]
    decisions = []
    for n in range(DECISIONS_PER_BATCH):
        deny = (index + n) % 2 == 0
        decisions.append(
            {
                "decision_type": "claim_denial" if deny else "claim_approval",
                "outcome": "deny" if deny else "approve",
                "risk": "high" if deny else "medium",
                "summary": (
                    f"Claim CLM-{index:03d}{n} denied under policy exclusion 4.2."
                    if deny
                    else f"Claim CLM-{index:03d}{n} approved after document review."
                ),
                "rationale": "Policy 17 section 4.2 excludes pre-existing conditions.",
                "subject_ref": f"customer:{index}-{n}",
                "evidence": [
                    {
                        "kind": "document",
                        "label": "Policy 17 §4.2",
                        "content": (
                            "Conditions documented within 12 months before coverage are excluded."
                        ),
                        "source_uri": "kb://policies/17#4.2",
                    }
                ],
                "attributes": {"amount_usd": 1000 + index * 10 + n},
                "occurred_at": (occurred + timedelta(seconds=n)).isoformat(),
            }
        )
    return {
        "agent": {"name": agent, "version": "2.3.1", "framework": "demo", "risk_class": "high"},
        "environment": "production",
        "trace": {
            "trace_id": trace_id,
            "name": f"evaluate_claim_{index}",
            "status": "ok",
            "started_at": occurred.isoformat(),
            "ended_at": (occurred + timedelta(seconds=1)).isoformat(),
            "attributes": {"model": "demo-model"},
        },
        "spans": spans,
        "decisions": decisions,
    }


async def seed_demo_data(settings: Settings) -> dict:
    """Create the demo org and 200 decisions once; returns a summary."""
    async with tenant_connection(settings) as conn:
        await sync_catalog(conn)
    org_id = uuid.uuid4()
    async with tenant_connection(settings, org_id=org_id) as conn:
        bootstrap = await _bootstrap(conn, settings)
    if bootstrap is None:
        return {"seeded": False, "reason": "demo org already exists"}

    principal = Principal(
        kind="api_key",
        org_id=bootstrap["org_id"],
        org_name=bootstrap["org_name"],
        org_slug=DEMO_ORG_SLUG,
        scopes=frozenset({"ingest", "admin"}),
        api_key_id=bootstrap["key_id"],
    )
    store = LocalFSStore(Path(settings.data_dir) / "objects")
    provider = LocalKeyProvider(
        Path(settings.data_dir) / "keys",
        env=settings.env,
        allow_local_keys=settings.allow_local_keys,
    )
    base = datetime.now(UTC) - timedelta(days=30)
    async with tenant_connection(settings, org_id=bootstrap["org_id"]) as conn:
        for index in range(BATCHES):
            body = _batch_body(index, base)
            request = IngestRequest.model_validate(body)
            await ingest_batch(
                conn,
                settings,
                principal,
                request,
                idempotency_key=f"seed:{index}",
                request_hash=sha256_bytes(canonicalize(request.model_dump(mode="json"))),
                object_store=store,
                key_provider=provider,
            )
    return {
        "seeded": True,
        "org": bootstrap["org_name"],
        "email": DEMO_EMAIL,
        "password": DEMO_PASSWORD,
        "api_key": bootstrap["api_key"],
        "decisions": BATCHES * DECISIONS_PER_BATCH,
    }


def main() -> int:
    settings = Settings(_env_file=None)
    summary = asyncio.run(seed_demo_data(settings))
    if not summary["seeded"]:
        print(f"demo data already present ({summary['reason']}); nothing to do")
        return 0
    print("Seeded the Acme AI demo workspace:\n")
    for field in ("org", "email", "password", "api_key", "decisions"):
        print(f"  {field:10} {summary[field]}")
    print("\nRun `make dev` and open http://127.0.0.1:5173 to explore it.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
