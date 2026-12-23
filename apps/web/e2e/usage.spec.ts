import { execFileSync } from "node:child_process";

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

function setEventLimit(orgId: string, limit: number): void {
  const url = process.env["VERITAS_DATABASE_URL"] ?? "postgresql://127.0.0.1:55432/veritas_dev";
  execFileSync(
    "psql",
    [
      url,
      "-v",
      "ON_ERROR_STOP=1",
      "-q",
      "-c",
      `UPDATE orgs SET settings = settings || '{"usage_overrides": {"events_per_month": ${limit}}}'::jsonb WHERE id = '${orgId}'`,
    ],
    { stdio: "pipe" },
  );
}

test("usage: meters, soft-cap warning and a 402 hard cap that keeps acknowledged data", async ({
  page,
  request,
  context,
}) => {
  const email = `${unique("e2e-usage")}@example.test`;

  // --- Arrange through the API ---
  const register = await request.post("/v1/auth/register", {
    data: {
      email,
      password: PASSWORD,
      name: "E2E Usage User",
      org_name: unique("E2E Usage Org"),
    },
  });
  expect(register.status()).toBe(201);
  const registered = (await register.json()) as { org: { id: string } };
  const orgId = registered.org.id;
  const csrf = (await request.storageState()).cookies.find(
    (cookie) => cookie.name === "vl_csrf",
  )?.value;
  expect(csrf).toBeTruthy();

  const keyResponse = await request.post("/v1/api-keys", {
    headers: { "X-VL-CSRF": csrf ?? "" },
    data: { name: "e2e usage ingest", scopes: ["ingest"] },
  });
  expect(keyResponse.status()).toBe(201);
  const { key } = (await keyResponse.json()) as { key: string };

  async function ingest(agent: string): Promise<number> {
    const now = new Date();
    const response = await request.post("/v1/ingest", {
      headers: { Authorization: `Bearer ${key}`, "Idempotency-Key": unique("idem") },
      data: {
        agent: { name: agent, version: "1.0.0", framework: "e2e", risk_class: "high" },
        environment: "production",
        trace: {
          trace_id: unique("trace").replaceAll("-", ""),
          name: "e2e usage trace",
          status: "ok",
          started_at: now.toISOString(),
          ended_at: new Date(now.getTime() + 500).toISOString(),
        },
        decisions: [
          {
            decision_type: "claim_denial",
            subject_ref: "customer:usage-e2e",
            outcome: "deny",
            risk: "high",
            summary: "E2E usage decision.",
            rationale: "Recorded to exercise usage metering.",
          },
        ],
      },
    });
    return response.status();
  }

  // Each batch is 2 events (trace + decision). Cap at 5 after 4 events: warning at 80%.
  expect(await ingest(unique("usage-agent"))).toBe(201);
  expect(await ingest(unique("usage-agent"))).toBe(201);
  setEventLimit(orgId, 5);

  // --- UI with a clean browser session ---
  await context.clearCookies();
  await page.goto("/login");
  await page.getByLabel("Work email").fill(email);
  await page.getByLabel("Password").fill(PASSWORD);
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page).toHaveURL(/\/$/);

  await page.getByRole("link", { name: "Usage" }).first().click();
  await expect(page).toHaveURL(/\/usage$/);
  await expect(page.getByRole("heading", { name: "Usage", level: 1 })).toBeVisible();
  await expect(page.getByText("Free", { exact: true }).first()).toBeVisible();
  const eventsMeter = page.getByRole("progressbar", { name: "Ledger events ingested usage" });
  await expect(eventsMeter).toHaveAttribute("aria-valuetext", "4 of 5");
  await expect(page.getByText("Approaching a plan limit")).toBeVisible();
  await expect(page.getByText(/Ledger events ingested: 4 of 5 used/)).toBeVisible();
  await expect(page.getByRole("table", { name: "Available plans and their limits" })).toContainText(
    "Enterprise",
  );

  let axe = await new AxeBuilder({ page }).analyze();
  expect(summarize(axe.violations)).toEqual([]);

  // The next batch is rejected with 402 and nothing acknowledged is lost.
  expect(await ingest(unique("usage-agent-capped"))).toBe(402);
  await page.reload();
  await expect(
    page.getByRole("progressbar", { name: "Ledger events ingested usage" }),
  ).toHaveAttribute("aria-valuetext", "4 of 5");
  await expect(page.getByText("Approaching a plan limit")).toBeVisible();

  axe = await new AxeBuilder({ page }).analyze();
  expect(summarize(axe.violations)).toEqual([]);
});
