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

test("sso: configure an OIDC provider, toggle it and delete it", async ({
  page,
  request,
  context,
}) => {
  const email = `${unique("e2e-sso")}@example.test`;

  // --- Arrange through the API ---
  const register = await request.post("/v1/auth/register", {
    data: {
      email,
      password: PASSWORD,
      name: "E2E SSO User",
      org_name: unique("E2E SSO Org"),
    },
  });
  expect(register.status()).toBe(201);

  // --- UI with a clean browser session ---
  await context.clearCookies();
  await page.goto("/login");
  await expect(page.getByRole("heading", { name: "Sign in" })).toBeVisible();
  await expect(page.getByLabel("Organization slug")).toBeVisible();
  await page.getByLabel("Work email").fill(email);
  await page.getByLabel("Password").fill(PASSWORD);
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page).toHaveURL(/\/$/);

  await page.getByRole("link", { name: "SSO" }).first().click();
  await expect(page).toHaveURL(/\/sso$/);
  await expect(page.getByRole("heading", { name: "Single sign-on", level: 1 })).toBeVisible();
  await expect(page.getByText("No SSO provider configured")).toBeVisible();

  let axe = await new AxeBuilder({ page }).analyze();
  expect(summarize(axe.violations)).toEqual([]);

  const form = page.getByRole("region", { name: "Add SSO provider" });
  await form.getByLabel("Issuer URL").fill("https://idp.example.test");
  await form.getByLabel("Client ID").fill("vl-e2e-client");
  await form.getByLabel("Client secret").fill("e2e-secret-value");
  await form.getByLabel("Allowed email domains").fill("example.test");
  await form.getByLabel("Default JIT role").selectOption("auditor");
  await form.getByLabel("Group → role map").fill("engineering=developer\nsecurity=admin");
  await form.getByRole("button", { name: "Add provider" }).click();

  const row = page.getByRole("listitem").filter({ hasText: "https://idp.example.test" });
  await expect(row).toContainText("enabled");
  await expect(row).toContainText("default auditor");
  await expect(row).toContainText("example.test");
  await expect(row).toContainText("engineering→developer");

  await row.getByRole("button", { name: "Disable" }).click();
  await expect(
    page.getByRole("listitem").filter({ hasText: "https://idp.example.test" }),
  ).toContainText("disabled");

  axe = await new AxeBuilder({ page }).analyze();
  expect(summarize(axe.violations)).toEqual([]);

  await page
    .getByRole("listitem")
    .filter({ hasText: "https://idp.example.test" })
    .getByRole("button", { name: "Delete" })
    .click();
  await expect(page.getByText("No SSO provider configured")).toBeVisible();
});
