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

test("login → decision → verify proof", async ({ page, request, context }) => {
  const email = `${unique("e2e")}@example.test`;
  const agent = unique("e2e-agent");
  const stream = `agent:${agent}:production`;

  // --- Arrange through the API (the same cookies are shared with the context) ---
  const register = await request.post("/v1/auth/register", {
    data: { email, password: PASSWORD, name: "E2E User", org_name: unique("E2E Org") },
  });
  expect(register.status()).toBe(201);
  const csrf = (await request.storageState()).cookies.find(
    (cookie) => cookie.name === "vl_csrf",
  )?.value;
  expect(csrf).toBeTruthy();

  const keyResponse = await request.post("/v1/api-keys", {
    headers: { "X-VL-CSRF": csrf ?? "" },
    data: { name: "e2e ingest", scopes: ["ingest"] },
  });
  expect(keyResponse.status()).toBe(201);
  const { key } = (await keyResponse.json()) as { key: string };

  const now = new Date();
  const ingest = await request.post("/v1/ingest", {
    headers: { Authorization: `Bearer ${key}`, "Idempotency-Key": unique("idem") },
    data: {
      agent: { name: agent, version: "1.0.0", framework: "e2e" },
      environment: "production",
      trace: {
        trace_id: unique("trace").replaceAll("-", ""),
        name: "e2e trace",
        status: "ok",
        started_at: now.toISOString(),
        ended_at: new Date(now.getTime() + 500).toISOString(),
      },
      decisions: [
        {
          decision_type: "claim_denial",
          outcome: "deny",
          risk: "high",
          summary: "E2E denial: policy exclusion applied.",
          rationale: "Synthetic end-to-end decision.",
          evidence: [{ kind: "document", label: "Policy 1", content: "exclusion 1.2" }],
        },
      ],
    },
  });
  expect(ingest.status()).toBe(201);

  // A checkpoint is required before an inclusion proof exists.
  const exportResponse = await request.post("/v1/exports", {
    headers: { "X-VL-CSRF": csrf ?? "" },
    data: { kind: "proof_bundle", stream_ids: [stream] },
  });
  expect(exportResponse.status()).toBe(201);
  expect(((await exportResponse.json()) as { status: string }).status).toBe("ready");

  // --- Act through the UI with a clean browser session ---
  await context.clearCookies();
  await page.goto("/login");
  await page.getByLabel("Work email").fill(email);
  await page.getByLabel("Password").fill(PASSWORD);
  await page.getByRole("button", { name: "Sign in" }).click();

  await expect(page).toHaveURL(/\/$/);
  await expect(page.getByRole("heading", { name: "Overview" })).toBeVisible();

  let axe = await new AxeBuilder({ page }).analyze();
  expect(summarize(axe.violations)).toEqual([]);

  await page.getByRole("link", { name: "Decisions" }).first().click();
  await expect(page.getByRole("heading", { name: "Decisions" })).toBeVisible();
  await expect(page.getByText("E2E denial: policy exclusion applied.")).toBeVisible();

  axe = await new AxeBuilder({ page }).analyze();
  expect(summarize(axe.violations)).toEqual([]);

  await page.getByText("E2E denial: policy exclusion applied.").click();
  await expect(page.getByRole("heading", { name: "claim_denial" })).toBeVisible();

  await page.getByRole("tab", { name: "Reasoning" }).click();
  await page.getByRole("button", { name: "Generate explanation" }).click();
  await expect(page.getByRole("heading", { name: "Summary" })).toBeVisible();
  await expect(page.getByText("Template", { exact: true })).toBeVisible();

  // A citation chip selects the matching evidence-panel entry.
  const citation = page.locator('button[aria-pressed="false"]', { hasText: "ev_" }).first();
  await citation.click();
  await expect(page.locator('[aria-current="true"]')).toBeVisible();

  axe = await new AxeBuilder({ page }).analyze();
  expect(summarize(axe.violations)).toEqual([]);

  await page.getByRole("tab", { name: "Integrity" }).click();
  await expect(page.getByText("Proof matches checkpoint")).toBeVisible();
  await expect(page.getByRole("button", { name: "Copy Merkle root" })).toBeVisible();

  axe = await new AxeBuilder({ page }).analyze();
  expect(summarize(axe.violations)).toEqual([]);
});
