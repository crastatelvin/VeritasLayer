# VeritasLayer TypeScript SDK

**Stable API line:** `@veritaslayer/sdk` `1.0.0` targets the frozen VeritasLayer
HTTP API major `/v1` and mirrors the Python SDK's core concepts. The package is
built and tested in this repository; npm publication is a release step.

## Install

```bash
npm install @veritaslayer/sdk
```

## Quick start

```ts
import { Veritas } from "@veritaslayer/sdk";

const client = new Veritas(
  { apiKey: process.env.VERITAS_API_KEY },
  { agent: { name: "support-agent", version: "1.4.0" } },
);

const trace = client.startTrace({ name: "resolve refund request" });
const span = trace.span({ kind: "llm", name: "draft answer" });

trace.recordDecision({
  decision_type: "refund_decision",
  outcome: "approve",
  risk: "medium",
  summary: "Refund approved under policy 17 section 4.2.",
  attributes: { amount_usd: 420, customer_email: "alice@example.com" },
});

span.end({ "gen_ai.request.model": "local-demo" });
await client.close(); // flushes buffered events
```

The API key and base URL also come from `VERITAS_API_KEY` and
`VERITAS_BASE_URL` (default `http://127.0.0.1:8000`).

## What it does

- `startTrace`, `trace.span`, `trace.recordDecision` and client-level
  `recordDecision` buffer events per trace.
- Batches flush on `flushIntervalMs` (default 2 s), `flush()` or `close()`;
  `batchSize` caps events per HTTP request.
- Retries on network errors, `429` and `5xx` with exponential backoff
  (honouring `Retry-After`), reusing the same `Idempotency-Key` so retries never
  duplicate a batch.
- Basic client-side redaction of sensitive keys (`password`, `token`, `api_key`,
  …) and email/JWT/API-key/phone patterns before anything leaves the process.
  The API redacts again server-side.

## Development

```bash
npm install
npm test        # Vitest + a local mock HTTP server
npm run build   # tsc -> dist
node examples/quickstart.ts   # against a local API (VERITAS_API_KEY required)
```

## Scope and limitations

- Only the traces/ingest path is covered; there is no OTLP exporter or
  auto-instrumentation yet.
- Redaction is pattern-based, not a policy engine.
- A flush sends the trace envelope with each chunk, so a trace spanning several
  flushes records the trace event more than once (the projection upserts).
