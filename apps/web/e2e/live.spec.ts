import AxeBuilder from "@axe-core/playwright";
import { expect, test } from "@playwright/test";

const PASSWORD = "correct horse battery staple";

function summarize(violations: Array<{ id: string; nodes: Array<{ target: unknown }> }>) {
  return violations.map((violation) => ({
    id: violation.id,
    targets: violation.nodes.map((node) => node.target),
  }));
}

function unique(prefix: string): string {
  return `${prefix}-${Date.now()}-${Math.random().toString(16).slice(2, 8)}`;
}

test("live tail: replay, pause buffers new events and resume flushes them", async ({
  page,
  request,
  context,
}) => {
  const email = `${unique("e2e-live")}@example.test`;

  // --- Arrange through the API ---
  const register = await request.post("/v1/auth/register", {
    data: {
      email,
      password: PASSWORD,
      name: "E2E Live User",
      org_name: unique("E2E Live Org"),
    },
  });
  expect(register.status()).toBe(201);
  const csrf = (await request.storageState()).cookies.find(
    (cookie) => cookie.name === "vl_csrf",
  )?.value;
  expect(csrf).toBeTruthy();

  const keyResponse = await request.post("/v1/api-keys", {
    headers: { "X-VL-CSRF": csrf ?? "" },
    data: { name: "e2e live ingest", scopes: ["ingest"] },
  });
  expect(keyResponse.status()).toBe(201);
  const { key } = (await keyResponse.json()) as { key: string };

  async function ingestDecision(decisionId: string, agent: string): Promise<void> {
    const now = new Date();
    const response = await request.post("/v1/ingest", {
      headers: { Authorization: `Bearer ${key}`, "Idempotency-Key": unique("idem") },
      data: {
        agent: { name: agent, version: "1.0.0", framework: "e2e", risk_class: "high" },
        environment: "production",
        trace: {
          trace_id: unique("trace").replaceAll("-", ""),
          name: "e2e live trace",
          status: "ok",
          started_at: now.toISOString(),
          ended_at: new Date(now.getTime() + 500).toISOString(),
        },
        decisions: [
          {
            decision_id: decisionId,
            decision_type: "claim_denial",
            subject_ref: "customer:live-e2e",
            outcome: "deny",
            risk: "high",
            summary: `Live tail decision ${decisionId}.`,
            rationale: "Recorded to exercise the live tail.",
          },
        ],
      },
    });
    expect(response.status()).toBe(201);
  }

  const replayedId = `dec_live${Date.now().toString(36)}a`;
  await ingestDecision(replayedId, unique("live-agent"));

  // --- UI with a clean browser session ---
  await context.clearCookies();
  await page.goto("/login");
  await page.getByLabel("Work email").fill(email);
  await page.getByLabel("Password").fill(PASSWORD);
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page).toHaveURL(/\/$/);

  await page.getByRole("link", { name: "Live tail" }).first().click();
  await expect(page).toHaveURL(/\/live$/);
  await expect(page.getByRole("heading", { name: "Live tail", level: 1 })).toBeVisible();
  await expect(page.getByText("Connected")).toBeVisible();
  await expect(page.getByRole("list", { name: "Live ledger events" })).toContainText(
    replayedId,
  );

  let axe = await new AxeBuilder({ page }).analyze();
  expect(summarize(axe.violations)).toEqual([]);

  // Pause, ingest a new decision, and confirm it is buffered as "N new".
  await page.getByRole("button", { name: "Pause" }).click();
  const pausedId = `dec_live${Date.now().toString(36)}b`;
  await ingestDecision(pausedId, unique("live-agent-paused"));
  await expect(page.getByRole("button", { name: /new .*resume/i })).toBeVisible();
  await expect(page.getByRole("list", { name: "Live ledger events" })).not.toContainText(
    pausedId,
  );

  // Resume flushes the buffered event into the list.
  await page.getByRole("button", { name: /new .*resume/i }).click();
  await expect(page.getByRole("list", { name: "Live ledger events" })).toContainText(
    pausedId,
  );

  axe = await new AxeBuilder({ page }).analyze();
  expect(summarize(axe.violations)).toEqual([]);
});
