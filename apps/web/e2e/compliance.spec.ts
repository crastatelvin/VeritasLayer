import { readFile } from "node:fs/promises";

import AxeBuilder from "@axe-core/playwright";
import { expect, test } from "@playwright/test";

const PASSWORD = "correct horse battery staple";
const DAY_MS = 86_400_000;

function summarize(violations: Array<{ id: string; nodes: Array<{ target: unknown }> }>) {
  return violations.map((violation) => ({
    id: violation.id,
    targets: violation.nodes.map((node) => node.target),
  }));
}

function unique(prefix: string): string {
  return `${prefix}-${Date.now()}-${Math.random().toString(16).slice(2, 8)}`;
}

test("compliance: frameworks, evidence, attestation, recompute and report export", async ({
  page,
  request,
  context,
}) => {
  const email = `${unique("e2e-compliance")}@example.test`;

  // --- Arrange through the API ---
  const register = await request.post("/v1/auth/register", {
    data: {
      email,
      password: PASSWORD,
      name: "E2E Compliance User",
      org_name: unique("E2E Compliance Org"),
    },
  });
  expect(register.status()).toBe(201);
  const csrf = (await request.storageState()).cookies.find(
    (cookie) => cookie.name === "vl_csrf",
  )?.value;
  expect(csrf).toBeTruthy();

  const keyResponse = await request.post("/v1/api-keys", {
    headers: { "X-VL-CSRF": csrf ?? "" },
    data: { name: "e2e compliance ingest", scopes: ["ingest"] },
  });
  expect(keyResponse.status()).toBe(201);
  const { key } = (await keyResponse.json()) as { key: string };

  const now = new Date();
  const ingest = await request.post("/v1/ingest", {
    headers: { Authorization: `Bearer ${key}`, "Idempotency-Key": unique("idem") },
    data: {
      agent: {
        name: unique("compliance-agent"),
        version: "1.0.0",
        framework: "e2e",
        risk_class: "high",
      },
      environment: "production",
      trace: {
        trace_id: unique("trace").replaceAll("-", ""),
        name: "e2e compliance trace",
        status: "ok",
        started_at: now.toISOString(),
        ended_at: new Date(now.getTime() + 500).toISOString(),
      },
      decisions: [
        {
          decision_type: "claim_denial",
          subject_ref: "customer:compliance-e2e",
          outcome: "deny",
          risk: "high",
          summary: "E2E compliance decision.",
          rationale: "Decision recorded to exercise compliance checks.",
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

  await page.getByRole("link", { name: "Compliance" }).first().click();
  await expect(page).toHaveURL(/\/compliance$/);
  await expect(page.getByRole("heading", { name: "Compliance", level: 1 })).toBeVisible();
  await expect(page.getByRole("tab", { name: "EU AI Act" })).toHaveAttribute(
    "aria-selected",
    "true",
  );

  const art12 = page.getByRole("row", { name: /Art\. 12/ });
  await expect(art12).toContainText("met");
  await expect(art12).toContainText("Automation");
  await expect(page.getByRole("heading", { name: "Gap register" })).toBeVisible();

  let axe = await new AxeBuilder({ page }).analyze();
  expect(summarize(axe.violations)).toEqual([]);

  // Generate a report and inspect the downloaded artifact.
  const downloadPromise = page.waitForEvent("download");
  await page.getByRole("button", { name: "Generate report" }).click();
  const download = await downloadPromise;
  expect(download.suggestedFilename()).toMatch(/^compliance-report-eu_ai_act-.*\.json$/);
  const downloadPath = await download.path();
  expect(downloadPath).toBeTruthy();
  const report = JSON.parse(await readFile(downloadPath ?? "", "utf8")) as {
    framework: { key: string };
    report_hash: string;
    ledger_event_id: string | null;
  };
  expect(report.framework.key).toBe("eu_ai_act");
  expect(report.report_hash).toMatch(/^sha256:[0-9a-f]{64}$/);
  expect(report.ledger_event_id).toBeTruthy();
  await expect(page.getByRole("heading", { name: "Report ready" })).toBeVisible();
  await expect(page.getByText(report.report_hash)).toBeVisible();

  // Switch frameworks and attest a manual control from its drawer.
  await page.getByRole("tab", { name: "Colorado AI Act" }).click();
  await expect(page.getByRole("tab", { name: "Colorado AI Act" })).toHaveAttribute(
    "aria-selected",
    "true",
  );
  const manualRow = page.getByRole("row", { name: /SB24-205 Impact assessment/ });
  await expect(manualRow).toContainText("gap");
  await expect(manualRow).toContainText("None");
  await manualRow.getByRole("button", { name: /View SB24-205 Impact assessment/ }).click();

  const drawer = page.getByRole("dialog", { name: "Impact assessment for high-risk systems" });
  await expect(drawer).toBeVisible();
  await expect(drawer).toContainText("Impact assessment is documented, owned and reviewed");
  axe = await new AxeBuilder({ page }).analyze();
  expect(summarize(axe.violations)).toEqual([]);

  const narrative =
    "Impact assessment reviewed, approved and stored in the governance repository for the period.";
  const expiry = new Date(Date.now() + 90 * DAY_MS).toISOString().slice(0, 10);
  await drawer.getByLabel("Narrative").fill(narrative);
  await drawer.getByLabel("Expiry date").fill(expiry);
  await drawer.getByRole("button", { name: "Record attestation" }).click();
  await expect(drawer.getByRole("status")).toContainText("Attestation recorded");
  await expect(drawer.getByText(narrative)).toBeVisible();
  await expect(drawer.getByText(/ledger event/)).toBeVisible();
  await drawer.getByRole("button", { name: "Close control details" }).click();
  await expect(drawer).toBeHidden();

  await expect(manualRow).toContainText("met");
  await expect(manualRow).toContainText("Attestation");

  // Recompute a historical period for the EU framework and confirm the automated
  // status changes to gap.
  await page.getByRole("tab", { name: "EU AI Act" }).click();
  await expect(page.getByRole("tab", { name: "EU AI Act" })).toHaveAttribute(
    "aria-selected",
    "true",
  );
  await page.getByLabel("Period start (UTC)").fill("2024-01-01");
  await page.getByLabel("Period end (UTC)").fill("2024-02-01");
  const responsePromise = page.waitForResponse(
    (response) =>
      response.url().includes("/v1/compliance/controls") &&
      response.url().includes("2024-01-01") &&
      response.status() === 200,
  );
  await page.getByRole("button", { name: "Recompute" }).click();
  await responsePromise;
  await expect(page.getByRole("row", { name: /Art\. 12/ })).toContainText("gap");

  axe = await new AxeBuilder({ page }).analyze();
  expect(summarize(axe.violations)).toEqual([]);
});
