import AxeBuilder from "@axe-core/playwright";
import { expect, test, type APIRequestContext, type BrowserContext, type Page } from "@playwright/test";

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

async function seedWorkspace(
  request: APIRequestContext,
  context: BrowserContext,
  options: { decisionCount?: number } = {},
): Promise<{ email: string; summary: string }> {
  const email = `${unique("polish")}@example.test`;
  const agent = unique("polish-agent");
  const summary = `Polish decision ${unique("summary")}`;

  const register = await request.post("/v1/auth/register", {
    data: { email, password: PASSWORD, name: "Polish User", org_name: unique("Polish Org") },
  });
  expect(register.status()).toBe(201);
  const csrf = (await request.storageState()).cookies.find((cookie) => cookie.name === "vl_csrf")?.value;
  expect(csrf).toBeTruthy();

  const keyResponse = await request.post("/v1/api-keys", {
    headers: { "X-VL-CSRF": csrf ?? "" },
    data: { name: "polish ingest", scopes: ["ingest"] },
  });
  expect(keyResponse.status()).toBe(201);
  const { key } = (await keyResponse.json()) as { key: string };

  const now = new Date();
  const decisions = Array.from({ length: options.decisionCount ?? 1 }, (_, index) => ({
    decision_type: index === 0 ? "polish_decision" : `polish_decision_${index}`,
    outcome: "approve",
    risk: index === 0 ? "high" : "low",
    summary: index === 0 ? summary : `${summary} #${index + 1}`,
    rationale: "Synthetic decision for the web polish suite.",
  }));

  const ingest = await request.post("/v1/ingest", {
    headers: { Authorization: `Bearer ${key}`, "Idempotency-Key": unique("idem") },
    data: {
      agent: { name: agent, version: "1.0.0", framework: "playwright" },
      environment: "production",
      decisions,
    },
  });
  expect(ingest.status()).toBe(201);

  // Start the UI from a clean browser session.
  await context.clearCookies();
  return { email, summary };
}

async function signIn(page: Page, email: string) {
  await page.goto("/login");
  await page.getByLabel("Work email").fill(email);
  await page.getByLabel("Password").fill(PASSWORD);
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByRole("heading", { level: 1, name: "Overview" })).toBeVisible();
}

test("command palette, shortcut map, j/k rows and / search", async ({ page, request, context }) => {
  const { email, summary } = await seedWorkspace(request, context, { decisionCount: 3 });
  await signIn(page, email);

  // Cmd/Ctrl+K opens the command palette with focus in its combobox.
  await page.keyboard.press("Control+k");
  const palette = page.getByRole("dialog", { name: "Command palette" });
  await expect(palette).toBeVisible();
  const paletteInput = page.getByRole("combobox", { name: "Search commands" });
  await expect(paletteInput).toBeFocused();
  expect(
    summarize((await new AxeBuilder({ page }).analyze()).violations),
  ).toEqual([]);

  // Filter, arrow to the navigation result and Enter to navigate.
  await paletteInput.fill("integ");
  await expect(page.getByRole("option", { name: /Integrity/ })).toBeVisible();
  await page.keyboard.press("ArrowDown");
  await page.keyboard.press("Enter");
  await expect(palette).not.toBeVisible();
  await expect(page).toHaveURL(/\/integrity$/);
  await expect(page.getByRole("heading", { level: 1, name: "Integrity" })).toBeVisible();

  // ? opens the shortcut map; Esc closes it and restores focus.
  await page.keyboard.press("Shift+Slash");
  const shortcutDialog = page.getByRole("dialog", { name: "Keyboard shortcuts" });
  await expect(shortcutDialog).toBeVisible();
  await expect(shortcutDialog.getByText("Focus search", { exact: false })).toBeVisible();
  expect(
    summarize((await new AxeBuilder({ page }).analyze()).violations),
  ).toEqual([]);
  await page.keyboard.press("Escape");
  await expect(shortcutDialog).not.toBeVisible();

  // g then d navigates to Decisions.
  await page.keyboard.press("g");
  await page.keyboard.press("d");
  await expect(page).toHaveURL(/\/decisions$/);
  await expect(page.getByRole("heading", { level: 1, name: "Decisions" })).toBeVisible();
  await expect(page.getByText(summary, { exact: true })).toBeVisible();

  // j/k move the highlighted row and Enter opens it.
  const feed = page.getByRole("list", { name: "Decision feed" });
  const rows = feed.getByRole("link");
  await expect(rows.nth(0)).toBeVisible();
  await page.keyboard.press("j");
  await expect(rows.nth(0)).toHaveAttribute("aria-current", "true");
  await page.keyboard.press("j");
  await expect(rows.nth(1)).toHaveAttribute("aria-current", "true");
  await page.keyboard.press("k");
  await expect(rows.nth(0)).toHaveAttribute("aria-current", "true");
  await page.keyboard.press("Enter");
  await expect(page).toHaveURL(/\/decisions\/dec_/);
  await expect(page.getByRole("heading", { level: 1 })).toBeVisible();

  // / moves to search and focuses the search field.
  await page.keyboard.press("g");
  await page.keyboard.press("d");
  await expect(page).toHaveURL(/\/decisions$/);
  await page.keyboard.press("/");
  await expect(page).toHaveURL(/\/search/);
  await expect(page.locator("#ledger-search-input")).toBeFocused();
});

test("density and theme preferences persist across reloads and stay axe-clean", async ({
  page,
  request,
  context,
}) => {
  const { email } = await seedWorkspace(request, context);
  await signIn(page, email);

  // Density: compact, persisted, then back to comfortable.
  await page.getByRole("button", { name: "Switch to compact density" }).click();
  await expect(page.locator("html")).toHaveAttribute("data-density", "compact");
  expect(await page.evaluate(() => window.localStorage.getItem("vl-density"))).toBe("compact");
  await page.reload();
  await expect(page.getByRole("heading", { level: 1, name: "Overview" })).toBeVisible();
  await expect(page.locator("html")).toHaveAttribute("data-density", "compact");
  await expect(page.getByRole("button", { name: "Switch to comfortable density" })).toBeVisible();
  await page.getByRole("button", { name: "Switch to comfortable density" }).click();
  await expect(page.locator("html")).toHaveAttribute("data-density", "comfortable");

  // Theme: dark, persisted, and axe-clean in dark mode on core data screens.
  await page.getByRole("button", { name: "Switch to dark theme" }).click();
  await expect(page.locator("html")).toHaveClass(/dark/);
  expect(await page.evaluate(() => window.localStorage.getItem("vl-theme"))).toBe("dark");
  await page.reload();
  await expect(page.getByRole("heading", { level: 1, name: "Overview" })).toBeVisible();
  await expect(page.locator("html")).toHaveClass(/dark/);

  await page.goto("/decisions");
  await expect(page.getByRole("heading", { level: 1, name: "Decisions" })).toBeVisible();
  expect(
    summarize((await new AxeBuilder({ page }).analyze()).violations),
  ).toEqual([]);
  await page.goto("/audit");
  await expect(page.getByRole("heading", { level: 1, name: "Audit log" })).toBeVisible();
  expect(
    summarize((await new AxeBuilder({ page }).analyze()).violations),
  ).toEqual([]);
});

test("tablet layout collapses navigation and core pages stay axe-clean without overflow", async ({
  page,
  request,
  context,
}) => {
  const { email } = await seedWorkspace(request, context);
  await page.setViewportSize({ width: 820, height: 1180 });
  await signIn(page, email);

  // Tablet navigation: sidebar collapses into a focusable drawer.
  const sidebar = page.locator("#app-sidebar");
  await expect(sidebar).not.toBeVisible();
  await page.getByRole("button", { name: "Open navigation" }).click();
  await expect(sidebar).toBeVisible();
  await sidebar.getByRole("link", { name: "Decisions" }).click();
  await expect(page.getByRole("heading", { level: 1, name: "Decisions" })).toBeVisible();
  await expect(sidebar).not.toBeVisible();

  const pages = [
    { path: "/", title: "Overview" },
    { path: "/decisions", title: "Decisions" },
    { path: "/search", title: "Search" },
    { path: "/approvals", title: "Approvals" },
    { path: "/incidents", title: "Incidents" },
    { path: "/policies", title: "Policies" },
    { path: "/compliance", title: "Compliance" },
    { path: "/integrity", title: "Integrity" },
    { path: "/data", title: "Data lifecycle" },
    { path: "/exports", title: "Exports" },
    { path: "/audit", title: "Audit log" },
    { path: "/usage", title: "Usage" },
    { path: "/sso", title: "Single sign-on" },
  ];

  for (const entry of pages) {
    await page.goto(entry.path);
    await expect(page.getByRole("heading", { level: 1, name: entry.title })).toBeVisible();
    await page.waitForLoadState("networkidle");
    const overflow = await page.evaluate(
      () => document.documentElement.scrollWidth - window.innerWidth,
    );
    expect(overflow, `page-level horizontal overflow on ${entry.path}`).toBeLessThanOrEqual(1);
    expect(
      summarize((await new AxeBuilder({ page }).analyze()).violations),
      `axe violations on ${entry.path}`,
    ).toEqual([]);
  }

  // Wide tables are scrollable regions reachable by keyboard on tablet.
  await page.goto("/audit");
  await expect(page.getByRole("heading", { level: 1, name: "Audit log" })).toBeVisible();
  const auditRegion = page.getByRole("region", { name: "Audit events" });
  await expect(auditRegion).toHaveAttribute("tabindex", "0");
});
