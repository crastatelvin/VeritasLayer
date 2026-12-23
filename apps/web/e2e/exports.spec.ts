import { readFile } from "node:fs/promises";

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

test("exports: create an audit packet, list it and download the verifiable ZIP", async ({
  page,
  request,
  context,
}) => {
  const email = `${unique("e2e-export")}@example.test`;

  // --- Arrange through the API ---
  const register = await request.post("/v1/auth/register", {
    data: {
      email,
      password: PASSWORD,
      name: "E2E Export User",
      org_name: unique("E2E Export Org"),
    },
  });
  expect(register.status()).toBe(201);
  const csrf = (await request.storageState()).cookies.find(
    (cookie) => cookie.name === "vl_csrf",
  )?.value;
  expect(csrf).toBeTruthy();

  const keyResponse = await request.post("/v1/api-keys", {
    headers: { "X-VL-CSRF": csrf ?? "" },
    data: { name: "e2e export ingest", scopes: ["ingest"] },
  });
  expect(keyResponse.status()).toBe(201);
  const { key } = (await keyResponse.json()) as { key: string };

  const now = new Date();
  const ingest = await request.post("/v1/ingest", {
    headers: { Authorization: `Bearer ${key}`, "Idempotency-Key": unique("idem") },
    data: {
      agent: { name: unique("export-agent"), version: "1.0.0", framework: "e2e", risk_class: "high" },
      environment: "production",
      trace: {
        trace_id: unique("trace").replaceAll("-", ""),
        name: "e2e export trace",
        status: "ok",
        started_at: now.toISOString(),
        ended_at: new Date(now.getTime() + 500).toISOString(),
      },
      decisions: [
        {
          decision_type: "claim_denial",
          subject_ref: "customer:export-e2e",
          outcome: "deny",
          risk: "high",
          summary: "E2E export decision.",
          rationale: "Recorded to exercise the export pipeline.",
        },
      ],
    },
  });
  expect(ingest.status()).toBe(201);

  const decisions = await request.get("/v1/decisions");
  expect(decisions.status()).toBe(200);
  const decisionId = ((await decisions.json()) as { items: Array<{ decision_id: string }> })
    .items[0]?.decision_id;
  expect(decisionId).toBeTruthy();

  // --- UI with a clean browser session ---
  await context.clearCookies();
  await page.goto("/login");
  await page.getByLabel("Work email").fill(email);
  await page.getByLabel("Password").fill(PASSWORD);
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page).toHaveURL(/\/$/);

  await page.getByRole("link", { name: "Exports" }).first().click();
  await expect(page).toHaveURL(/\/exports$/);
  await expect(page.getByRole("heading", { name: "Exports", level: 1 })).toBeVisible();

  let axe = await new AxeBuilder({ page }).analyze();
  expect(summarize(axe.violations)).toEqual([]);

  const composer = page.getByRole("region", { name: "Create export" });
  await composer.getByLabel("Kind").selectOption("audit_packet");
  await composer.getByLabel("Decision IDs (optional)").fill(decisionId ?? "");
  await composer.getByRole("button", { name: "Create export" }).click();

  const row = page.getByRole("row").filter({ hasText: "Audit packet" }).first();
  await expect(row).toContainText("ready");
  await expect(row).toContainText("sha256:");

  const downloadPromise = page.waitForEvent("download");
  await row.getByRole("button", { name: "Download" }).click();
  const download = await downloadPromise;
  expect(download.suggestedFilename()).toMatch(/^veritas-export-.*\.zip$/);
  const downloadPath = await download.path();
  expect(downloadPath).toBeTruthy();
  const bytes = await readFile(downloadPath ?? "");
  expect(bytes.subarray(0, 2).toString()).toBe("PK");

  await expect(page.getByRole("heading", { name: "Verify offline" })).toBeVisible();
  await expect(page.getByText(/veritas-verify veritas-export-<id>\.zip/)).toBeVisible();

  axe = await new AxeBuilder({ page }).analyze();
  expect(summarize(axe.violations)).toEqual([]);
});
