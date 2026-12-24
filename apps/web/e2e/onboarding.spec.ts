import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";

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

async function expectNoAxeViolations(page: Page): Promise<void> {
  const axe = await new AxeBuilder({ page }).analyze();
  expect(summarize(axe.violations)).toEqual([]);
}

async function fillPasswords(page: Page, passwordLabel: string, confirmLabel: string) {
  await page.getByLabel(passwordLabel, { exact: true }).fill(PASSWORD);
  await page.getByLabel(confirmLabel, { exact: true }).fill(PASSWORD);
}

test("register → onboarding → first event → verify → invite → finish", async ({
  page,
  context,
}) => {
  await context.grantPermissions(["clipboard-read", "clipboard-write"]);
  const email = `${unique("onboarding")}@example.test`;
  const orgName = unique("Onboarding Org");
  const teammate = `${unique("teammate")}@example.test`;

  // --- Register through the UI ---
  await page.goto("/register");
  await expect(
    page.getByRole("heading", { name: "Start recording verifiable decisions" }),
  ).toBeVisible();
  await page.getByLabel("Work email").fill(email);
  await page.getByLabel("Full name").fill("Ada Lovelace");
  await page.getByLabel("Organization name").fill(orgName);
  await fillPasswords(page, "Password", "Confirm password");
  await expectNoAxeViolations(page);
  await page.getByRole("button", { name: "Create workspace" }).click();

  // --- Step 1: workspace summary ---
  await expect(page).toHaveURL(/\/onboarding$/);
  await expect(
    page.getByRole("heading", { name: "Record your first verifiable decision" }),
  ).toBeVisible();
  await expect(page.getByText(orgName, { exact: false }).first()).toBeVisible();
  await expectNoAxeViolations(page);

  // --- Step 2: sample, key, snippet and first event ---
  await page.getByRole("button", { name: "Continue to connect agent" }).click();
  await expect(page.getByRole("heading", { name: "Connect your agent" })).toBeVisible();

  await page.getByLabel("Sample agent").selectOption("refund_approval");
  await expect(
    page.getByText("Approves a small refund under the automatic approval limit."),
  ).toBeVisible();

  await page.getByRole("button", { name: "Create API key", exact: true }).click();
  await expect(
    page.getByText("Copy this key now — it is shown once", { exact: true }),
  ).toBeVisible();
  const key = (
    await page.getByRole("button", { name: "Copy API key" }).locator("..").locator("code").innerText()
  ).trim();
  expect(key.length).toBeGreaterThan(12);

  const snippet = page.getByRole("tabpanel").locator("pre");
  await expect(snippet).toContainText("from veritaslayer import AuditTrace, Config, VeritasClient");
  await expect(snippet).toContainText('base_url="http://127.0.0.1:8000"');
  await expect(snippet).toContainText(key);
  await expect(snippet).toContainText("Order total $42.50");

  await page.getByRole("tab", { name: "Python async" }).click();
  await expect(snippet).toContainText("async def run_agent");
  await expect(snippet).toContainText("await vl.async_flush()");

  await page.getByRole("tab", { name: "Raw HTTP" }).click();
  await expect(snippet).toContainText("curl --request POST");
  await expect(snippet).toContainText("/v1/ingest");
  await expect(snippet).toContainText(key);
  await expect(snippet).toContainText('"decision_type": "refund"');

  await page.getByRole("tab", { name: "Python sync" }).click();
  const tab = page.getByRole("tab", { name: "Python sync" });
  await tab.focus();
  await page.keyboard.press("ArrowRight");
  await expect(page.getByRole("tab", { name: "Python async" })).toBeFocused();
  await page.keyboard.press("End");
  await expect(page.getByRole("tab", { name: "Raw HTTP" })).toBeFocused();
  await page.getByRole("tab", { name: "Python sync" }).click();

  await page.getByRole("button", { name: "Copy snippet" }).click();
  await expect(page.getByText("Snippet copied to clipboard")).toBeVisible();

  await expect(page.getByText("Waiting for first event…")).toBeVisible();
  await page.getByRole("button", { name: "Send sample decision" }).click();
  await expect(page.getByText("Sample decision accepted")).toBeVisible();
  await expect(page.getByText("First decision received")).toBeVisible();
  await expect(page.getByText("refund · outcome approve · risk low", { exact: false })).toBeVisible();

  // Record a second decision in the same stream so the checkpoint proof has a
  // non-empty audit path (two leaves) instead of a trivial single-leaf root.
  const secondIngest = page.waitForResponse(
    (response) =>
      response.url().endsWith("/v1/ingest") && response.request().method() === "POST",
  );
  await page.getByRole("button", { name: "Send sample decision" }).click();
  expect((await secondIngest).status()).toBe(201);
  await expect(page.getByText("Sample decision accepted")).toBeVisible();
  await expectNoAxeViolations(page);

  // --- Step 3: event hash + signed checkpoint + Merkle proof ---
  await page.getByRole("button", { name: "Continue to verify first event" }).click();
  await expect(page.getByRole("heading", { name: "Verify the first event" })).toBeVisible();
  await expect(page.getByText("Refund approved for order ORD-1042", { exact: false })).toBeVisible();

  await page.getByRole("button", { name: "Run integrity check" }).click();
  await expect(page.getByText("Event hash verified", { exact: true })).toBeVisible();
  const recordedHash = (
    await page
      .getByRole("button", { name: "Copy recorded event hash" })
      .locator("..")
      .locator("code")
      .innerText()
  ).trim();
  const recomputedHash = (
    await page
      .getByRole("button", { name: "Copy recomputed event hash" })
      .locator("..")
      .locator("code")
      .innerText()
  ).trim();
  expect(recordedHash).toMatch(/^sha256:[0-9a-f]{64}$/);
  expect(recomputedHash).toBe(recordedHash);

  await expect(
    page.getByText("No signed checkpoint covers this event yet.", { exact: true }),
  ).toBeVisible();
  await page.getByRole("button", { name: "Request signed checkpoint" }).click();
  await expect(page.getByText("Event covered by signed checkpoint")).toBeVisible();
  await expect(
    page.getByText("Merkle inclusion verified in your browser", { exact: false }),
  ).toBeVisible();
  await expect(page.getByText("leaf 1 of 2", { exact: false })).toBeVisible();
  await expect(page.getByText("Checkpoint signed", { exact: true })).toBeVisible();
  await expectNoAxeViolations(page);

  // --- Step 4: invitation + finish ---
  await page.getByRole("button", { name: "Continue to invite team" }).click();
  await expect(page.getByRole("heading", { name: "Invite your team" })).toBeVisible();
  await page.getByLabel("Teammate email").fill(teammate);
  await page.getByLabel("Role", { exact: true }).selectOption("auditor");
  await page.getByRole("button", { name: "Send invitation" }).click();
  await expect(page.getByText("Invitation sent", { exact: true })).toBeVisible();
  await expect(page.getByText("Invitation sent to", { exact: false })).toContainText(teammate);
  const invitationItem = page.getByRole("listitem").filter({ hasText: teammate });
  await expect(invitationItem).toContainText("auditor");
  await expectNoAxeViolations(page);

  await page.getByRole("button", { name: "Finish setup" }).click();
  await expect(
    page.getByRole("heading", { name: "Workspace setup complete" }),
  ).toBeVisible();
  await expect(page.getByText("You are ready to record decisions")).toBeVisible();
  await expect(page.getByText("Signed checkpoint", { exact: true })).toBeVisible();
  await expectNoAxeViolations(page);

  await page.getByRole("link", { name: "Open overview" }).click();
  await expect(page).toHaveURL(/\/$/);
  await expect(page.getByRole("heading", { name: "Overview" })).toBeVisible();
  await expect(page.getByText("Finish workspace onboarding")).toHaveCount(0);
});

test("public auth pages: forgot, reset and invite states are accessible", async ({ page }) => {
  const email = `${unique("auth-page")}@example.test`;

  await page.goto("/forgot-password");
  await expect(page.getByRole("heading", { name: "Reset your password" })).toBeVisible();
  await page.getByLabel("Work email").fill(email);
  await expectNoAxeViolations(page);
  await page.getByRole("button", { name: "Send reset link" }).click();
  await expect(page.getByText("Check your inbox")).toBeVisible();
  await expect(page.getByText(email, { exact: false })).toBeVisible();
  await expectNoAxeViolations(page);

  await page.goto("/reset-password");
  await expect(page.getByText("Missing reset link")).toBeVisible();
  await expect(page.getByRole("link", { name: "Request a new link" })).toBeVisible();
  await expectNoAxeViolations(page);

  await page.goto("/reset-password?token=invalid-token");
  await expect(page.getByRole("heading", { name: "Choose a new password" })).toBeVisible();
  await fillPasswords(page, "New password", "Confirm new password");
  await page.getByRole("button", { name: "Set new password" }).click();
  await expect(page.getByRole("alert")).toBeVisible();
  await expectNoAxeViolations(page);

  await page.goto("/accept-invite");
  await expect(page.getByText("Missing invitation link")).toBeVisible();
  await expect(page.getByRole("link", { name: "Back to sign in" })).toBeVisible();
  await expectNoAxeViolations(page);

  await page.goto("/accept-invite?token=invalid-token");
  await expect(page.getByRole("heading", { name: "Join your workspace" })).toBeVisible();
  await page.getByLabel("Full name").fill("Grace Hopper");
  await fillPasswords(page, "Password", "Confirm password");
  await page.getByRole("button", { name: "Accept invitation" }).click();
  await expect(page.getByRole("alert")).toBeVisible();
  await expectNoAxeViolations(page);

  await page.goto("/login");
  await expect(page.getByRole("heading", { name: "Sign in" })).toBeVisible();
  await expect(page.getByRole("link", { name: "Create a workspace" })).toBeVisible();
  await expect(page.getByRole("link", { name: "Forgot password?" })).toBeVisible();
  await expectNoAxeViolations(page);
});
