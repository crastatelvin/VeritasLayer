import { afterEach, describe, expect, test } from "vitest";

import { Veritas, VeritasApiError } from "../src/index.ts";
import type { IngestRequest } from "../src/types.ts";
import { startMockServer, type MockServer } from "./server.ts";

const servers: MockServer[] = [];

afterEach(async () => {
  for (const server of servers.splice(0)) {
    await server.close();
  }
});

async function mock(
  responder?: Parameters<typeof startMockServer>[0],
): Promise<MockServer> {
  const server = await startMockServer(responder);
  servers.push(server);
  return server;
}

function client(
  baseUrl: string,
  overrides: Partial<ConstructorParameters<typeof Veritas>[0]> = {},
): Veritas {
  return new Veritas(
    {
      apiKey: "vl_live_test_key",
      baseUrl,
      flushIntervalMs: 0,
      sleep: async () => {},
      ...overrides,
    },
    { agent: { name: "test-agent", version: "1.0.0" }, environment: "staging" },
  );
}

describe("Veritas client", () => {
  test("batches a trace, span and decision with auth, idempotency and redaction", async () => {
    const server = await mock();
    const sdk = client(server.url);
    const trace = sdk.startTrace({ name: "support" });
    const span = trace.span({ kind: "llm", name: "draft" });
    trace.recordDecision({
      decision_type: "refund",
      outcome: "approve",
      attributes: { email: "alice@example.com", password: "hunter2" },
    });
    span.end({ "gen_ai.request.model": "test-model" });
    await sdk.flush();

    expect(server.requests).toHaveLength(1);
    const sent = server.requests[0]!;
    expect(sent.method).toBe("POST");
    expect(sent.url).toBe("/v1/ingest");
    expect(sent.headers["authorization"]).toBe("Bearer vl_live_test_key");
    expect(sent.headers["idempotency-key"]).toBeTruthy();
    const body = sent.body as IngestRequest;
    expect(body.agent).toEqual({ name: "test-agent", version: "1.0.0" });
    expect(body.environment).toBe("staging");
    expect(body.trace?.trace_id).toBe(trace.id);
    expect(body.spans).toHaveLength(1);
    expect(body.spans[0]?.ended_at).toBeTruthy();
    expect(body.spans[0]?.attributes["gen_ai.request.model"]).toBe("test-model");
    expect(body.decisions).toHaveLength(1);
    expect(body.decisions[0]?.attributes["email"]).toBe("[REDACTED:email]");
    expect(body.decisions[0]?.attributes["password"]).toBe("[REDACTED:secret]");

    // A second flush has nothing left to send.
    await sdk.flush();
    expect(server.requests).toHaveLength(1);
  });

  test("retries 5xx with the same idempotency key", async () => {
    const server = await mock((_request, index) =>
      index === 0
        ? { status: 500, body: { detail: "boom" } }
        : { status: 201, body: { receipts: [] } },
    );
    const sdk = client(server.url);
    sdk.startTrace().recordDecision({ decision_type: "retry-me" });
    await sdk.flush();
    expect(server.requests).toHaveLength(2);
    expect(server.requests[0]!.headers["idempotency-key"]).toBe(
      server.requests[1]!.headers["idempotency-key"],
    );
  });

  test("honours Retry-After on 429", async () => {
    const server = await mock((_request, index) =>
      index === 0
        ? { status: 429, headers: { "retry-after": "2" }, body: { detail: "slow down" } }
        : { status: 201, body: { receipts: [] } },
    );
    const sleeps: number[] = [];
    const sdk = client(server.url, {
      sleep: async (ms: number) => {
        sleeps.push(ms);
      },
    });
    sdk.startTrace().recordDecision({ decision_type: "throttled" });
    await sdk.flush();
    expect(sleeps).toEqual([2000]);
    expect(server.requests).toHaveLength(2);
  });

  test("splits large traces by batchSize", async () => {
    const server = await mock();
    const sdk = client(server.url, { batchSize: 2 });
    const trace = sdk.startTrace();
    for (let index = 0; index < 3; index += 1) {
      trace.span({ name: `span-${index}` });
    }
    await sdk.flush();
    expect(server.requests).toHaveLength(2);
    const counts = server.requests.map((request) => (request.body as IngestRequest).spans.length);
    expect(counts).toEqual([2, 1]);
    for (const request of server.requests) {
      expect((request.body as IngestRequest).trace?.trace_id).toBe(trace.id);
    }
  });

  test("surfaces non-retryable API errors without retrying", async () => {
    const server = await mock(() => ({
      status: 403,
      body: { detail: "forbidden" },
      headers: { "x-request-id": "req_test" },
    }));
    const sdk = client(server.url);
    sdk.startTrace().recordDecision({ decision_type: "denied" });
    const failure = sdk.flush();
    await expect(failure).rejects.toBeInstanceOf(VeritasApiError);
    await expect(failure).rejects.toMatchObject({ status: 403, requestId: "req_test" });
    expect(server.requests).toHaveLength(1);
  });

  test("requires an API key", async () => {
    const sdk = new Veritas({ apiKey: undefined, baseUrl: "http://127.0.0.1:1", flushIntervalMs: 0 });
    sdk.recordDecision({ decision_type: "no-key" });
    await expect(sdk.flush()).rejects.toThrow(/API key/);
  });

  test("auto-flushes on the interval and close stops the timer", async () => {
    const server = await mock();
    const sdk = client(server.url, { flushIntervalMs: 20 });
    sdk.startTrace().recordDecision({ decision_type: "auto" });
    await new Promise((resolve) => setTimeout(resolve, 150));
    expect(server.requests.length).toBeGreaterThanOrEqual(1);
    await sdk.close();
    const afterClose = server.requests.length;
    sdk.startTrace().recordDecision({ decision_type: "after-close" });
    await new Promise((resolve) => setTimeout(resolve, 80));
    expect(server.requests.length).toBe(afterClose);
  });
});
