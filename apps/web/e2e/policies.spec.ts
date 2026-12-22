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

const POLICY_ID = unique("e2e_refund_deny").replaceAll("-", "_");
const POLICY_YAML = `id: ${POLICY_ID}
name: E2E refund deny
when: 'decision.type == "claim_denial"'
then:
  action: deny
  reason: e2e_match
fail_mode: closed
`;

test("policy studio: test panel, dry-run, diff and two-person activation", async ({
  page,
  request,
  context,
}) => {
  const email = `${unique("e2e-policy")}@example.test`;
  const agent = unique("e2e-policy-agent");

  // --- Arrange through the API (same org as the browser session) ---
  const register = await request.post("/v1/auth/register", {
    data: { email, password: PASSWORD, name: "E2E Policy User", org_name: unique("E2E Policy Org") },
  });
  expect(register.status()).toBe(201);
  const csrf = (await request.storageState()).cookies.find(
    (cookie) => cookie.name === "vl_csrf",
  )?.value;
  expect(csrf).toBeTruthy();

  const keyResponse = await request.post("/v1/api-keys", {
    headers: { "X-VL-CSRF": csrf ?? "" },
    data: { name: "e2e policy ingest", scopes: ["ingest"] },
  });
  expect(keyResponse.status()).toBe(201);
  const { key } = (await keyResponse.json()) as { key: string };

  const now = new Date();
  const ingest = await request.post("/v1/ingest", {
    headers: { Authorization: `Bearer ${key}`, "Idempotency-Key": unique("idem") },
    data: {
      agent: { name: agent, version: "1.0.0", framework: "e2e", risk_class: "high" },
      environment: "production",
      trace: {
        trace_id: unique("trace").replaceAll("-", ""),
        name: "e2e policy trace",
        status: "ok",
        started_at: now.toISOString(),
        ended_at: new Date(now.getTime() + 500).toISOString(),
      },
      decisions: [
        {
          decision_type: "claim_denial",
          outcome: "deny",
          risk: "high",
          summary: "E2E policy decision.",
          attributes: { amount_usd: 4200 },
        },
      ],
    },
  });
  expect(ingest.status()).toBe(201);

  // --- Act through the UI with a clean browser session ---
  await context.clearCookies();
  await page.goto("/login");
  await page.getByLabel("Work email").fill(email);
  await page.getByLabel("Password").fill(PASSWORD);
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page).toHaveURL(/\/$/);

  await page.getByRole("link", { name: "Policies" }).first().click();
  await expect(page.getByRole("heading", { name: "Policies", level: 1 })).toBeVisible();

  await page.getByRole("button", { name: "New policy" }).click();
  await page.getByLabel("Policy document (YAML or JSON)").fill(POLICY_YAML);
  await page.getByRole("button", { name: "Create policy" }).click();

  await expect(page).toHaveURL(new RegExp(`/policies/${POLICY_ID}$`));
  await expect(page.getByRole("heading", { name: /E2E refund deny/ })).toBeVisible();
  await expect(page.getByRole("cell", { name: "v1" })).toBeVisible();

  // Test panel: one context, evaluated by the draft version.
  await page
    .getByLabel("Evaluation context (JSON)")
    .fill(
      JSON.stringify({
        agent: { name: agent },
        decision: { type: "claim_denial", outcome: "deny", amount_usd: 4200 },
        environment: "production",
      }),
    );
  await page.getByRole("button", { name: "Run test" }).click();
  const testPanel = page.locator('section[aria-labelledby="test-heading"]');
  await expect(testPanel.getByText(/1 decision\(s\) evaluated/)).toBeVisible();
  await expect(testPanel.getByRole("cell", { name: POLICY_ID })).toBeVisible();
  await expect(testPanel.getByText("With version 1")).toBeVisible();

  // Dry-run over the ingested decision history.
  await page.getByRole("button", { name: "Run dry-run" }).click();
  const dryRun = page.locator('section[aria-labelledby="dryrun-heading"]');
  await expect(dryRun.getByText(/1 decision\(s\) evaluated/)).toBeVisible();
  await expect(dryRun.getByText("Changed decisions (1)")).toBeVisible();

  // Save an edited draft: the diff shows the changed action line.
  const edited = JSON.stringify(
    {
      id: POLICY_ID,
      name: "E2E refund deny",
      when: 'decision.type == "claim_denial"',
      then: { action: "allow", reason: "e2e_relaxed" },
      fail_mode: "closed",
    },
    null,
    2,
  );
  await page.getByLabel("Policy document (YAML or JSON)").fill(edited);
  await page.getByRole("button", { name: "Save as new version" }).click();
  await expect(page.getByRole("cell", { name: "v2" })).toBeVisible();
  const diff = page.locator('section[aria-labelledby="diff-heading"]');
  await expect(diff.getByText(/"action": "allow"/)).toBeVisible();

  // Two-person rule: the author cannot activate their own draft.
  await page.getByRole("button", { name: "Activate v2" }).click();
  await expect(page.getByRole("alert")).toContainText("two-person");

  const axe = await new AxeBuilder({ page }).analyze();
  expect(summarize(axe.violations)).toEqual([]);
});
