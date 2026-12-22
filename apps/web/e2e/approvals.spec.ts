import AxeBuilder from "@axe-core/playwright";
import { expect, test } from "@playwright/test";

const PASSWORD = "correct horse battery staple";
const REASON = "Reviewed the evidence and approved for release.";

function summarize(violations: Array<{ id: string; nodes: Array<{ target: unknown }> }>) {
  return violations.map((violation) => ({
    id: violation.id,
    targets: violation.nodes.map((node) => node.target),
  }));
}

function unique(prefix: string): string {
  return `${prefix}-${Date.now()}-${Math.random().toString(16).slice(2, 8)}`;
}

test("approvals: inbox, evidence, reason validation, conflict and decide", async ({
  page,
  request,
  context,
}) => {
  const email = `${unique("e2e-approval")}@example.test`;

  // --- Arrange through the API ---
  const register = await request.post("/v1/auth/register", {
    data: { email, password: PASSWORD, name: "E2E Approval User", org_name: unique("E2E Approval Org") },
  });
  expect(register.status()).toBe(201);
  const csrf = (await request.storageState()).cookies.find(
    (cookie) => cookie.name === "vl_csrf",
  )?.value;
  expect(csrf).toBeTruthy();

  const keyResponse = await request.post("/v1/api-keys", {
    headers: { "X-VL-CSRF": csrf ?? "" },
    data: { name: "e2e approval ingest", scopes: ["ingest"] },
  });
  expect(keyResponse.status()).toBe(201);
  const { key } = (await keyResponse.json()) as { key: string };

  const now = new Date();
  const ingest = await request.post("/v1/ingest", {
    headers: { Authorization: `Bearer ${key}`, "Idempotency-Key": unique("idem") },
    data: {
      agent: { name: unique("approval-agent"), version: "1.0.0", framework: "e2e", risk_class: "high" },
      environment: "production",
      trace: {
        trace_id: unique("trace").replaceAll("-", ""),
        name: "e2e approval trace",
        status: "ok",
        started_at: now.toISOString(),
        ended_at: new Date(now.getTime() + 500).toISOString(),
      },
      decisions: [
        {
          decision_type: "claim_denial",
          outcome: "deny",
          risk: "high",
          summary: "E2E approval decision.",
          attributes: { amount_usd: 4200 },
        },
      ],
    },
  });
  expect(ingest.status()).toBe(201);
  const decisions = await request.get("/v1/decisions");
  expect(decisions.status()).toBe(200);
  const decisionId = ((await decisions.json()) as { items: Array<{ decision_id: string }> }).items[0]
    ?.decision_id;
  expect(decisionId).toBeTruthy();

  async function createApproval(data: Record<string, unknown>): Promise<{ id: string }> {
    const response = await request.post("/v1/approvals", {
      headers: { "X-VL-CSRF": csrf ?? "" },
      data: { required_role: "approver", sla_minutes: 30, ...data },
    });
    expect(response.status()).toBe(201);
    return (await response.json()) as { id: string };
  }

  const linkedTitle = `Linked approval ${unique("a")}`;
  await createApproval({ title: linkedTitle, decision_id: decisionId });
  const conflictTitle = `Conflict approval ${unique("b")}`;
  await createApproval({
    title: conflictTitle,
    required_approvals: 2,
    require_separate_requester: false,
  });
  const decideTitle = `Decide approval ${unique("c")}`;
  await createApproval({ title: decideTitle, require_separate_requester: false });

  // --- UI with a clean browser session ---
  await context.clearCookies();
  await page.goto("/login");
  await page.getByLabel("Work email").fill(email);
  await page.getByLabel("Password").fill(PASSWORD);
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page).toHaveURL(/\/$/);

  await page.getByRole("link", { name: "Approvals" }).first().click();
  await expect(page.getByRole("heading", { name: "Approvals", level: 1 })).toBeVisible();
  await expect(page.getByText(linkedTitle)).toBeVisible();
  await expect(page.getByText("Due in ", { exact: false }).first()).toBeVisible();

  let axe = await new AxeBuilder({ page }).analyze();
  expect(summarize(axe.violations)).toEqual([]);

  // --- Linked approval: evidence preview, reason validation, self-approval, withdrawal ---
  await page.getByRole("link", { name: new RegExp(linkedTitle) }).click();
  await expect(page.getByRole("heading", { name: linkedTitle })).toBeVisible();
  await expect(page.getByRole("heading", { name: "Evidence preview" })).toBeVisible();
  await expect(page.getByText("E2E approval decision.")).toBeVisible();

  await page.getByRole("button", { name: "Approve", exact: true }).click();
  await expect(page.getByRole("alert")).toContainText("at least 10 characters");

  await page.getByLabel(/Reason \(required/).fill(REASON);
  await page.getByRole("button", { name: "Approve", exact: true }).click();
  await expect(page.getByRole("alert")).toContainText("separation of duties");

  axe = await new AxeBuilder({ page }).analyze();
  expect(summarize(axe.violations)).toEqual([]);

  await page.getByRole("button", { name: "Withdraw request" }).click();
  await page.getByLabel(/Withdrawal reason/).fill("Duplicate request, withdrawing it.");
  await page.getByRole("button", { name: "Withdraw approval request" }).click();
  await expect(page.getByText("cancelled", { exact: true }).first()).toBeVisible();
  await expect(page.getByRole("button", { name: "Approve", exact: true })).toHaveCount(0);

  // --- Conflict: a second vote by the same person is a 409 ---
  await page.goto("/approvals");
  await page.getByRole("link", { name: new RegExp(conflictTitle) }).click();
  await page.getByLabel(/Reason \(required/).fill(REASON);
  await page.getByRole("button", { name: "Approve", exact: true }).click();
  await expect(page.getByText("1/2 approvals")).toBeVisible();
  await page.getByLabel(/Reason \(required/).fill(REASON);
  await page.getByRole("button", { name: "Approve", exact: true }).click();
  await expect(page.getByRole("alert")).toContainText("already approved");

  // --- Successful decision ---
  await page.goto("/approvals");
  await page.getByRole("link", { name: new RegExp(decideTitle) }).click();
  await page.getByLabel(/Reason \(required/).fill(REASON);
  await page.getByRole("button", { name: "Approve", exact: true }).click();
  await expect(page.getByText("approved", { exact: true }).first()).toBeVisible();
  await expect(page.getByRole("cell", { name: "approved", exact: true })).toBeVisible();
  await expect(page.getByText(/user:/).first()).toBeVisible();

  axe = await new AxeBuilder({ page }).analyze();
  expect(summarize(axe.violations)).toEqual([]);

  // --- Decision detail Human review tab lists the linked approval ---
  await page.goto(`/decisions/${decisionId ?? ""}`);
  await page.getByRole("tab", { name: "Human review" }).click();
  await expect(page.getByText(linkedTitle)).toBeVisible();

  axe = await new AxeBuilder({ page }).analyze();
  expect(summarize(axe.violations)).toEqual([]);
});
