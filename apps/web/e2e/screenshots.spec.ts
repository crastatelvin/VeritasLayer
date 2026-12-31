import fs from "node:fs";
import path from "node:path";

import { expect, test, type Page } from "@playwright/test";

const enabled = process.env.VERITAS_SCREENSHOTS === "1";
const OUTPUT_DIR = path.resolve(process.cwd(), "../../docs/screenshots");

async function shoot(page: Page, fileName: string, route: string): Promise<void> {
  await page.goto(route);
  await page.waitForLoadState("domcontentloaded");
  await page.waitForTimeout(1_600);
  await page.screenshot({ path: path.join(OUTPUT_DIR, fileName), fullPage: true });
}

test("capture current seeded Community Edition UI", async ({ page }) => {
  test.skip(!enabled, "Manual screenshot generation only; use scripts/screenshots/capture.sh");

  fs.mkdirSync(OUTPUT_DIR, { recursive: true });
  await page.setViewportSize({ width: 1440, height: 1000 });

  await page.goto("/login");
  await page.getByLabel("Work email").fill("demo@veritaslayer.local");
  await page.getByLabel("Password").fill("demo-password-123");
  await page.getByRole("button", { name: "Sign in", exact: true }).click();
  await expect(page).toHaveURL(/\/$/);
  await page.waitForLoadState("domcontentloaded");
  await page.waitForTimeout(1_200);

  // The seeded owner predates the onboarding-completion flag; mark the demo
  // workspace complete through the real API so marketing shots show the steady
  // state rather than the first-run banner.
  const csrf = (await page.context().cookies()).find((cookie) => cookie.name === "vl_csrf")?.value;
  await page.request.post("/v1/onboarding/complete", {
    headers: { "X-VL-CSRF": csrf ?? "" },
  });

  await shoot(page, "01-overview.png", "/");
  await shoot(page, "02-decisions.png", "/decisions");

  await page.goto("/decisions");
  await page.waitForTimeout(1_600);
  const firstDecision = page.locator('a[href^="/decisions/"]').first();
  await firstDecision.waitFor({ state: "visible", timeout: 30_000 });
  await firstDecision.click();
  await page.waitForURL(/\/decisions\//);
  await page.waitForTimeout(1_800);
  await page.screenshot({ path: path.join(OUTPUT_DIR, "03-decision-detail.png"), fullPage: true });

  await shoot(page, "04-policies.png", "/policies");
  await shoot(page, "05-approvals.png", "/approvals");
  await shoot(page, "06-incidents.png", "/incidents");
  await shoot(page, "07-compliance.png", "/compliance");
  await shoot(page, "08-data-lifecycle.png", "/data");
  await shoot(page, "09-exports.png", "/exports");
  await shoot(page, "10-audit-log.png", "/audit");
  await shoot(page, "11-search.png", "/search?q=CLM");
  await shoot(page, "12-live-tail.png", "/live");
  await shoot(page, "13-usage.png", "/usage");
  await shoot(page, "14-integrity.png", "/integrity");
});
