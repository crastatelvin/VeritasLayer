# VeritasLayer Python SDK

Capture traces, spans and decisions from any Python agent, redact them locally
and deliver them to the VeritasLayer API through a durable spool.

```bash
pip install -e packages/sdk-python   # from the repository root (uv workspace)
```

## Quickstart

```python
from veritaslayer import AuditTrace, Config, VeritasClient

vl = VeritasClient(
    Config(base_url="http://127.0.0.1:8000", api_key="vl_live_...", agent="claims-triage")
)


@AuditTrace(vl, decision_type="claim_denial")
def triage_claim(claim_id: str) -> dict:
    with vl.span("retrieval", "policy_docs") as span:
        docs = ["pol-17", "pol-42"]
        span.record(output=docs)
    vl.record_decision(
        "claim_denial",
        outcome="deny",
        rationale="Policy 17 section 4.2 excludes pre-existing conditions.",
        evidence=[{"kind": "document", "label": "Policy 17 §4.2", "content": "..."}],
    )
    return {"claim_id": claim_id, "decision": "deny"}


triage_claim("CLM-8841")
vl.flush()
```

`@AuditTrace` works on sync and async functions. Nested decorated calls become
child spans of the active trace (contextvars propagate across threads and tasks).

## Auto-instrumentation (opt-in)

```python
installed = vl.instrument()  # patches OpenAI if installed; returns what was enabled
```

- **OpenAI SDK:** `Completions.create` / `AsyncCompletions.create` become `llm`
  spans with model, redacted messages, output and token usage.
- **LangChain / LangGraph:** `vl.instrument()` returns a callback handler
  (when `langchain_core` is installed) that maps LLM, tool and retriever runs to
  spans. Pass it to your chain: `chain.invoke(..., config={"callbacks": [handler]})`.

Instrumentation is failure-isolated: a capture error never changes the wrapped
call's result or exception.

## Behaviour

- **Redaction first:** captured input, output, attributes, rationale and evidence
  run through the same structured redaction engine as the server (emails, keys,
  tokens, cards, IBANs, ...). Nothing leaves the process unredacted.
- **Durable spool:** batches are written to a local SQLite spool (default
  `.veritas/spool.db`) before sending and removed only after the API
  acknowledges them. Retries reuse the same `Idempotency-Key`, so redelivery
  never duplicates events. `fail_mode` is `spool` (block, then raise), `open`
  (drop with a warning) or `closed` (raise immediately).
- **Never masks application errors:** the decorated function's return value and
  exceptions are unchanged.
- **Configuration:** every field has a default (`Config()`), and
  `Config.from_env()` reads `VERITAS_SDK_*` variables.

See `tests/test_sdk_core.py` for executable examples of every behaviour.
