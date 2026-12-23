/**
 * Run against a local API:
 *
 *   VERITAS_API_KEY=vl_live_... VERITAS_BASE_URL=http://127.0.0.1:8000 \
 *     node examples/quickstart.ts
 */
import { Veritas } from "../src/index.ts";

const client = new Veritas(
  { apiKey: process.env.VERITAS_API_KEY, baseUrl: process.env.VERITAS_BASE_URL },
  { agent: { name: "support-agent", version: "1.4.0", framework: "typescript" } },
);

const trace = client.startTrace({ name: "resolve refund request" });
const retrieval = trace.span({ kind: "retrieval", name: "policy lookup" });
retrieval.end({ "retrieval.documents": 3 });

const answer = trace.span({ kind: "llm", name: "draft answer" });
trace.recordDecision({
  decision_type: "refund_decision",
  outcome: "approve",
  risk: "medium",
  summary: "Refund approved under policy 17 section 4.2.",
  attributes: { amount_usd: 420, customer_email: "alice@example.com" },
});
answer.end({ "gen_ai.request.model": "local-demo" });

await client.close();
console.log("trace flushed:", trace.id);
