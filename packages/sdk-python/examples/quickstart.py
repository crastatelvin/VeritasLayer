"""Runnable quickstart agent for the VeritasLayer Python SDK.

Requires the local stack (``make dev``) and an API key:

    export VERITAS_API_KEY=vl_live_...
    uv run python packages/sdk-python/examples/quickstart.py
"""

from __future__ import annotations

import os

from veritaslayer import AuditTrace, Config, VeritasClient


def build_client() -> VeritasClient:
    return VeritasClient(
        Config(
            base_url=os.environ.get("VERITAS_BASE_URL", "http://127.0.0.1:8000"),
            api_key=os.environ.get("VERITAS_API_KEY", ""),
            agent="quickstart-agent",
        )
    )


def make_agent(vl: VeritasClient):  # type: ignore[no-untyped-def]
    """Build the decorated agent function for a client."""

    @AuditTrace(vl, decision_type="refund")
    def handle_refund(order_id: str, amount: float) -> dict:
        with vl.span("tool", "lookup_order") as span:
            order = {"id": order_id, "total": amount}
            span.record(output=order)
        decision = "approve" if amount <= 100 else "escalate"
        vl.record_decision(
            "refund",
            outcome=decision,
            rationale=f"Amount {amount} compared to the 100.00 auto-approval limit.",
            evidence=[{"kind": "record", "label": "order", "content": order}],
            attributes={"amount": amount},
        )
        return {"order": order_id, "decision": decision}

    return handle_refund


if __name__ == "__main__":
    client = build_client()
    print(make_agent(client)("ord-1001", 42.5))
    client.flush()
    client.shutdown()
