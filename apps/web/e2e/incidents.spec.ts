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

test("incidents: register, deadline recalculation, link, comment and packet export", async ({
  page,
  request,
  context,
}) => {
  const email = `${unique("e2e-incident")}@example.test`;

  // --- Arrange through the API ---
  const register = await request.post("/v1/auth/register", {
    data: { email, password: PASSWORD, name: "E2E Incident User", org_name: unique("E2E Incident Org") },
  });
  expect(register.status()).toBe(201);
  const csrf = (await request.storageState()).cookies.find(
    (cookie) => cookie.name === "vl_csrf",
  )?.value;
  expect(csrf).toBeTruthy();

  const keyResponse = await request.post("/v1/api-keys", {
    headers: { "X-VL-CSRF": csrf ?? "" },
    data: { name: "e2e incident ingest", scopes: ["ingest"] },
  });
  expect(keyResponse.status()).toBe(201);
  const { key } = (await keyResponse.json()) as { key: string };

  const now = new Date();
  const ingest = await request.post("/v1/ingest", {
    headers: { Authorization: `Bearer ${key}`, "Idempotency-Key": unique("idem") },
    data: {
      agent: { name: unique("incident-agent"), version: "1.0.0", framework: "e2e", risk_class: "high" },
      environment: "production",
      trace: {
        trace_id: unique("trace").replaceAll("-", ""),
        name: "e2e incident trace",
        status: "ok",
        started_at: now.toISOString(),
        ended_at: new Date(now.getTime() + 500).toISOString(),
      },
      decisions: [
        {
          decision_type: "claim_denial",
          outcome: "deny",
          risk: "high",
          summary: "E2E incident decision.",
        },
      ],
    },
  });
  expect(ingest.status()).toBe(201);
  const decisions = await request.get("/v1/decisions");
  const decisionId = ((await decisions.json()) as { items: Array<{ decision_id: string }> }).items[0]
    ?.decision_id;
  expect(decisionId).toBeTruthy();

  // --- UI with a clean browser session ---
  await context.clearCookies();
  await page.goto("/login");
  await page.getByLabel("Work email").fill(email);
  await page.getByLabel("Password").fill(PASSWORD);
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page).toHaveURL(/\/$/);

  await page.getByRole("link", { name: "Incidents" }).first().click();
  await expect(page.getByRole("heading", { name: "Incidents", level: 1 })).toBeVisible();

  let axe = await new AxeBuilder({ page }).analyze();
  expect(summarize(axe.violations)).toEqual([]);

  const title = `E2E incident ${unique("t")}`;
  await page.getByRole("button", { name: "New incident" }).click();
  await page.getByLabel("Title").fill(title);
  await page.getByLabel("Severity").selectOption("high");
  await page.getByLabel("Awareness time").fill("2026-12-20T10:00");
  await page.getByLabel("Reportable under Art. 73").check();
  await page.getByRole("button", { name: "Register incident" }).click();

  await expect(page.getByRole("heading", { name: title })).toBeVisible();
  await expect(page.getByText(/10 days/)).toBeVisible();
  await expect(page.getByText(/remaining|Overdue/)).toBeVisible();

  // A severity change recalculates the suggested clock.
  await page.getByLabel("Severity").selectOption("critical");
  await page.getByRole("button", { name: "Save", exact: true }).click();
  await expect(page.getByText(/2 days/)).toBeVisible();

  // Link a decision, comment and export the packet.
  await page.getByLabel("Decision id").fill(decisionId ?? "");
  await page.getByRole("button", { name: "Link", exact: true }).click();
  await expect(page.getByRole("link", { name: decisionId ?? "" })).toBeVisible();

  await page.getByLabel("Add a comment").fill("Mitigation deployed and monitored.");
  await page.getByRole("button", { name: "Add comment" }).click();
  await expect(page.getByText("Mitigation deployed and monitored.")).toBeVisible();

  const downloadPromise = page.waitForEvent("download");
  await page.getByRole("button", { name: "Export packet" }).click();
  const download = await downloadPromise;
  expect(download.suggestedFilename()).toMatch(/^incident-.*\.json$/);
  await expect(page.getByText(/Last exported packet: sha256:/)).toBeVisible();

  axe = await new AxeBuilder({ page }).analyze();
  expect(summarize(axe.violations)).toEqual([]);
});
