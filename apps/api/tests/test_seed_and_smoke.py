"""Tests for the demo seed and the end-to-end smoke script."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import ModuleType

import httpx

ROOT = Path(__file__).resolve().parents[3]


def _load(relative: str, name: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, ROOT / relative)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


async def test_seed_creates_demo_data_once(api_settings) -> None:  # type: ignore[no-untyped-def]
    seed = _load("scripts/seed.py", "vl_seed")
    settings = api_settings.model_copy(update={"db_role": ""})

    first = await seed.seed_demo_data(settings)
    assert first["seeded"] is True
    assert first["decisions"] == 200
    assert first["api_key"].startswith("vl_live_")

    second = await seed.seed_demo_data(settings)
    assert second["seeded"] is False


async def test_smoke_script_passes(api_client: httpx.AsyncClient) -> None:
    smoke = _load("scripts/smoke.py", "vl_smoke")
    steps = await smoke.run_smoke(api_client)
    assert steps["bundle"] == "verified"
    assert steps["decision"].startswith("dec_")
    assert steps["explain"] in ("template", "abstained")
    assert steps["healthz"] == steps["readyz"] == "ok"
