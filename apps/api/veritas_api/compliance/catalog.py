"""Versioned compliance framework catalog loaded from YAML.

The YAML files under ``compliance/frameworks/`` are the source of truth for the
shipped framework packs. Loading validates every control (including that any
``automation_key`` resolves to a real check) and syncing upserts the catalog
idempotently by framework key and control ref. Removed YAML entries are never
deleted automatically because existing evidence rows may reference them.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field, field_validator

from ..db import DbConnection, advisory_lock, execute, fetchone
from .checks import AUTOMATION_KEYS

FRAMEWORKS_DIR = Path(__file__).resolve().parent / "frameworks"


class ControlSpec(BaseModel):
    """One control in a framework pack."""

    model_config = ConfigDict(extra="forbid")

    ref: str = Field(min_length=1, max_length=160)
    title: str = Field(min_length=1, max_length=240)
    description: str = Field(min_length=1)
    automation_key: str | None = None
    evidence_expectations: list[str] = Field(default_factory=list)

    @field_validator("automation_key")
    @classmethod
    def _known_automation(cls, value: str | None) -> str | None:
        if value is not None and value not in AUTOMATION_KEYS:
            raise ValueError(f"unknown automation_key: {value}")
        return value


class FrameworkSpec(BaseModel):
    """One framework pack loaded from YAML."""

    model_config = ConfigDict(extra="forbid")

    key: str = Field(min_length=1, max_length=80, pattern=r"^[a-z0-9_]+$")
    name: str = Field(min_length=1, max_length=200)
    version: str = Field(min_length=1, max_length=200)
    authority: str = Field(min_length=1, max_length=200)
    source_url: str | None = None
    description: str = Field(min_length=1)
    sort_order: int = 0
    controls: list[ControlSpec] = Field(min_length=1)

    @field_validator("controls")
    @classmethod
    def _unique_refs(cls, controls: list[ControlSpec]) -> list[ControlSpec]:
        refs = [control.ref for control in controls]
        if len(refs) != len(set(refs)):
            raise ValueError("duplicate control ref in framework")
        return controls


def load_catalog(directory: Path | None = None) -> list[FrameworkSpec]:
    """Load and validate every YAML framework pack in stable sort order."""
    root = directory or FRAMEWORKS_DIR
    specs: list[FrameworkSpec] = []
    seen: set[str] = set()
    for path in sorted(root.glob("*.yaml")):
        raw: Any = yaml.safe_load(path.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            raise ValueError(f"{path.name}: framework YAML must be a mapping")
        spec = FrameworkSpec.model_validate(raw)
        if spec.key in seen:
            raise ValueError(f"{path.name}: duplicate framework key {spec.key!r}")
        seen.add(spec.key)
        specs.append(spec)
    if not specs:
        raise ValueError(f"no framework YAML files found in {root}")
    return sorted(specs, key=lambda item: (item.sort_order, item.key))


async def sync_catalog(conn: DbConnection, directory: Path | None = None) -> int:
    """Upsert the shipped catalog; returns the number of controls synced."""
    specs = load_catalog(directory)
    await advisory_lock(conn, "compliance:catalog")
    synced = 0
    for framework in specs:
        row = await fetchone(
            conn,
            """
            INSERT INTO compliance_frameworks (
                key, name, version, authority, source_url, description, sort_order
            ) VALUES (%s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (key) DO UPDATE SET
                name = EXCLUDED.name,
                version = EXCLUDED.version,
                authority = EXCLUDED.authority,
                source_url = EXCLUDED.source_url,
                description = EXCLUDED.description,
                sort_order = EXCLUDED.sort_order,
                updated_at = now()
            RETURNING id
            """,
            (
                framework.key,
                framework.name,
                framework.version,
                framework.authority,
                framework.source_url,
                framework.description,
                framework.sort_order,
            ),
        )
        assert row is not None
        framework_id = row["id"]
        for index, control in enumerate(framework.controls):
            await execute(
                conn,
                """
                INSERT INTO compliance_controls (
                    framework_id, ref, title, description, automation_key,
                    evidence_expectations, sort_order
                ) VALUES (%s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (framework_id, ref) DO UPDATE SET
                    title = EXCLUDED.title,
                    description = EXCLUDED.description,
                    automation_key = EXCLUDED.automation_key,
                    evidence_expectations = EXCLUDED.evidence_expectations,
                    sort_order = EXCLUDED.sort_order,
                    updated_at = now()
                """,
                (
                    framework_id,
                    control.ref,
                    control.title,
                    control.description,
                    control.automation_key,
                    Jsonb(control.evidence_expectations),
                    (index + 1) * 10,
                ),
            )
            synced += 1
    return synced
