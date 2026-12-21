"""The quickstart example runs end to end against a mock transport."""

from __future__ import annotations

import gzip
import importlib.util
import json
import sys
from pathlib import Path

import httpx

from veritaslayer import Config, VeritasClient

EXAMPLE = Path(__file__).resolve().parents[1] / "examples" / "quickstart.py"


def _load_example():  # type: ignore[no-untyped-def]
    spec = importlib.util.spec_from_file_location("vl_quickstart_example", EXAMPLE)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def test_quickstart_example_delivers(tmp_path: Path) -> None:
    bodies: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        bodies.append(json.loads(gzip.decompress(request.content)))
        return httpx.Response(201, json={"receipts": []})

    client = VeritasClient(
        Config(
            base_url="http://testserver",
            api_key="vl_live_test_key",
            agent="quickstart-agent",
            spool_path=str(tmp_path / "spool.db"),
            enable_background_flush=False,
            transport=httpx.MockTransport(handler),
        )
    )
    example = _load_example()
    result = example.make_agent(client)("ord-1001", 42.5)
    assert result == {"order": "ord-1001", "decision": "approve"}
    assert client.flush() == 1
    client.shutdown()

    body = bodies[0]
    assert body["decisions"][0]["decision_type"] == "refund"
    assert body["decisions"][0]["outcome"] == "approve"
    assert body["spans"][0]["name"] == "lookup_order"
    assert body["spans"][0]["kind"] == "tool"
