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

test("search and audit log: find a redacted decision and inspect an audit event", async ({
  page,
  request,
  context,
}) => {
  const email = `${unique("e2e-search")}@example.test`;
  const token = `zq${Math.random().toString(16).slice(2, 12)}`;

  // --- Arrange through the API ---
  const register = await request.post("/v1/auth/register", {
    data: {
      email,
      password: PASSWORD,
      name: "E2E Search User",
      org_name: unique("E2E Search Org"),
    },
  });
  expect(register.status()).toBe(201);
  const csrf = (await request.storageState()).cookies.find(
    (cookie) => cookie.name === "vl_csrf",
  )?.value;
  expect(csrf).toBeTruthy();

  const keyResponse = await request.post("/v1/api-keys", {
    headers: { "X-VL-CSRF": csrf ?? "" },
    data: { name: "e2e search ingest", scopes: ["ingest"] },
  });
  expect(keyResponse.status()).toBe(201);
  const { key } = (await keyResponse.json()) as { key: string };

  const now = new Date();
  const ingest = await request.post("/v1/ingest", {
    headers: { Authorization: `Bearer ${key}`, "Idempotency-Key": unique("idem") },
    data: {
      agent: { name: unique("search-agent"), version: "1.0.0", framework: "e2e", risk_class: "high" },
      environment: "production",
      trace: {
        trace_id: unique("trace").replaceAll("-", ""),
        name: "e2e search trace",
        status: "ok",
        started_at: now.toISOString(),
        ended_at: new Date(now.getTime() + 500).toISOString(),
      },
      decisions: [
        {
          decision_type: "claim_denial",
          subject_ref: "customer:search-e2e",
          outcome: "deny",
          risk: "high",
          summary: `Denied claim ${token} after manual review.`,
          rationale: "Recorded to exercise full-text search.",
        },
      ],
    },
  });
  expect(ingest.status()).toBe(201);

  // --- UI with a clean browser session ---
  await context.clearCookies();
  await page.goto("/login");
  await page.getByLabel("Work email").fill(email);
  await page.getByLabel("Password").fill(PASSWORD);
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page).toHaveURL(/\/$/);

  await page.getByRole("link", { name: "Search" }).first().click();
  await expect(page).toHaveURL(/\/search$/);
  await expect(page.getByRole("heading", { name: "Search", level: 1 })).toBeVisible();
  await page.getByLabel("Search the ledger").fill(token);
  await page.getByRole("button", { name: "Search", exact: true }).click();

  const result = page.getByRole("listitem").filter({ hasText: token }).first();
  await expect(result).toContainText("decision");
  await result.getByRole("link").click();
  await expect(page).toHaveURL(/\/decisions\/dec_/);

  let axe = await new AxeBuilder({ page }).analyze();
  expect(summarize(axe.violations)).toEqual([]);

  // --- Audit log: filters, list and event detail ---
  await page.getByRole("link", { name: "Audit log" }).first().click();
  await expect(page).toHaveURL(/\/audit$/);
  await expect(page.getByRole("heading", { name: "Audit log", level: 1 })).toBeVisible();
  await expect(page.getByRole("row").filter({ hasText: "access.logged" }).first()).toBeVisible();

  await page.getByLabel("Event type (optional)").fill("access.logged");
  await page.getByRole("button", { name: "Apply filters" }).click();
  const row = page.getByRole("row").filter({ hasText: "access.logged" }).first();
  await expect(row).toBeVisible();
  await row.getByRole("button", { name: "View" }).click();
  const detail = page.getByRole("region", { name: "Audit event detail" });
  await expect(detail).toBeVisible();
  await expect(detail.getByText("Inline payload")).toBeVisible();
  await expect(detail.getByText("access.logged").first()).toBeVisible();
  await expect(detail.getByText(/^hash sha256:/)).toBeVisible();

  axe = await new AxeBuilder({ page }).analyze();
  expect(summarize(axe.violations)).toEqual([]);
});
