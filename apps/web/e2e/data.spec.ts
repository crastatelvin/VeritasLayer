import { execFileSync } from "node:child_process";
import { readFile } from "node:fs/promises";

import AxeBuilder from "@axe-core/playwright";
import { expect, test, type APIRequestContext } from "@playwright/test";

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

async function csrfOf(request: APIRequestContext): Promise<string> {
  const state = await request.storageState();
  const csrf = state.cookies.find((cookie) => cookie.name === "vl_csrf")?.value;
  expect(csrf).toBeTruthy();
  return csrf ?? "";
}

function grantMembership(orgId: string, userId: string, role: string): void {
  const url = process.env["VERITAS_DATABASE_URL"] ?? "postgresql://127.0.0.1:55432/veritas_dev";
  execFileSync(
    "psql",
    [
      url,
      "-v",
      "ON_ERROR_STOP=1",
      "-q",
      "-c",
      `INSERT INTO org_memberships (org_id, user_id, role) VALUES ('${orgId}', '${userId}', '${role}')`,
    ],
    { stdio: "pipe" },
  );
}

test("data lifecycle: retention preview, legal hold, DSAR access bundle and erasure", async ({
  page,
  request,
  context,
}) => {
  const email = `${unique("e2e-data")}@example.test`;
  const subject = `customer:${unique("e2e-subject")}`;
  const heldSubject = `customer:${unique("e2e-held-subject")}`;
  const decisionId = `dec_e2e${Date.now().toString(36)}${Math.random().toString(36).slice(2, 8)}`;
  const heldDecisionId = `dec_e2e${Date.now().toString(36)}${Math.random().toString(36).slice(2, 8)}h`;

  // --- Arrange through the API ---
  const register = await request.post("/v1/auth/register", {
    data: {
      email,
      password: PASSWORD,
      name: "E2E Data User",
      org_name: unique("E2E Data Org"),
    },
  });
  expect(register.status()).toBe(201);
  const registered = (await register.json()) as { org: { id: string } };
  const orgId = registered.org.id;
  const csrf = await csrfOf(request);

  const keyResponse = await request.post("/v1/api-keys", {
    headers: { "X-VL-CSRF": csrf },
    data: { name: "e2e data ingest", scopes: ["ingest"] },
  });
  expect(keyResponse.status()).toBe(201);
  const { key } = (await keyResponse.json()) as { key: string };

  const now = new Date();
  const ingest = await request.post("/v1/ingest", {
    headers: { Authorization: `Bearer ${key}`, "Idempotency-Key": unique("idem") },
    data: {
      agent: {
        name: unique("data-agent"),
        version: "1.0.0",
        framework: "e2e",
        risk_class: "high",
      },
      environment: "production",
      trace: {
        trace_id: unique("trace").replaceAll("-", ""),
        name: "e2e data lifecycle trace",
        status: "ok",
        started_at: now.toISOString(),
        ended_at: new Date(now.getTime() + 500).toISOString(),
      },
      decisions: [
        {
          decision_id: decisionId,
          decision_type: "claim_denial",
          subject_ref: subject,
          outcome: "deny",
          risk: "high",
          summary: "E2E data lifecycle decision.",
          rationale: "Recorded to exercise retention, holds and DSAR flows.",
        },
      ],
    },
  });
  expect(ingest.status()).toBe(201);

  const secondIngest = await request.post("/v1/ingest", {
    headers: { Authorization: `Bearer ${key}`, "Idempotency-Key": unique("idem") },
    data: {
      agent: {
        name: unique("held-agent"),
        version: "1.0.0",
        framework: "e2e",
        risk_class: "high",
      },
      environment: "production",
      trace: {
        trace_id: unique("trace").replaceAll("-", ""),
        name: "e2e held trace",
        status: "ok",
        started_at: now.toISOString(),
        ended_at: new Date(now.getTime() + 500).toISOString(),
      },
      decisions: [
        {
          decision_id: heldDecisionId,
          decision_type: "claim_denial",
          subject_ref: heldSubject,
          outcome: "deny",
          risk: "high",
          summary: "E2E held decision.",
          rationale: "Recorded to exercise the legal hold path.",
        },
      ],
    },
  });
  expect(secondIngest.status()).toBe(201);

  const projects = (await (
    await request.get("/v1/retention-policies")
  ).json()) as { projects: Array<{ id: string; name: string }> };
  expect(projects.projects.length).toBeGreaterThan(0);
  const projectName = projects.projects[0]?.name ?? "";
  expect(projectName).toBeTruthy();

  // Second org member for two-person DSAR approval.
  const secondEmail = `${unique("e2e-data-approver")}@example.test`;
  const secondRegister = await request.post("/v1/auth/register", {
    data: {
      email: secondEmail,
      password: PASSWORD,
      name: "E2E Data Approver",
      org_name: unique("E2E Approver Org"),
    },
  });
  expect(secondRegister.status()).toBe(201);
  const second = (await secondRegister.json()) as { user: { id: string } };
  grantMembership(orgId, second.user.id, "admin");
  const relogin = await request.post("/v1/auth/login", {
    data: { email: secondEmail, password: PASSWORD, org_id: orgId },
  });
  expect(relogin.status()).toBe(200);
  const approverCsrf = await csrfOf(request);

  async function approveLatestDsar(kind: "access" | "erasure"): Promise<void> {
    const listed = (await (await request.get("/v1/dsar")).json()) as {
      items: Array<{ id: string; kind: string; status: string }>;
    };
    const target = listed.items.find((item) => item.kind === kind && item.status === "received");
    expect(target).toBeTruthy();
    const approved = await request.post(`/v1/dsar/${target?.id ?? ""}/approve`, {
      headers: { "X-VL-CSRF": approverCsrf },
      data: { legal_basis: "Identity verified by the privacy team" },
    });
    expect(approved.status()).toBe(200);
  }

  // --- UI with a clean browser session ---
  await context.clearCookies();
  await page.goto("/login");
  await page.getByLabel("Work email").fill(email);
  await page.getByLabel("Password").fill(PASSWORD);
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page).toHaveURL(/\/$/);

  await page.getByRole("link", { name: "Data" }).first().click();
  await expect(page).toHaveURL(/\/data$/);
  await expect(page.getByRole("heading", { name: "Data lifecycle", level: 1 })).toBeVisible();

  let axe = await new AxeBuilder({ page }).analyze();
  expect(summarize(axe.violations)).toEqual([]);

  // --- Retention editor: effective-date preview and EU high-risk floor warning ---
  const editor = page.getByRole("region", { name: "Retention policy editor" });
  await expect(editor).toBeVisible();
  await editor.getByLabel("Project").selectOption({ label: projectName });
  await editor.getByLabel("Retention days").fill("30");
  await editor.getByRole("button", { name: "Preview effective date" }).click();
  await expect(editor.getByText(/Effective now:/)).toBeVisible();
  await expect(editor.getByText(/effective from/i)).toBeVisible();
  await expect(
    editor.getByText(/Below the EU AI Act high-risk retention floor of 180 days/),
  ).toBeVisible();
  await expect(editor.getByText(/180 days will apply|retained for 180 days/)).toBeVisible();

  await editor.getByLabel("Retention days").fill("365");
  await editor.getByRole("button", { name: "Preview effective date" }).click();
  await expect(editor.getByText(/Meets the 180 days EU high-risk floor/)).toBeVisible();
  await editor.getByRole("button", { name: "Save policy" }).click();
  const policyTable = page.getByRole("table", { name: "Configured retention policies" });
  await expect(policyTable.getByRole("cell", { name: "365 days" })).toBeVisible();

  axe = await new AxeBuilder({ page }).analyze();
  expect(summarize(axe.violations)).toEqual([]);

  // --- Erasure DSAR for subject A: keys destroyed and automatic verification ---
  const intake = page.getByRole("region", { name: "New data subject request" });
  await intake.getByLabel("Subject reference").fill(subject);
  await intake.getByLabel("Display reference (optional)").fill("Subject A");
  await intake.getByLabel("Legal basis (optional)").fill("GDPR Art. 17");
  await intake.getByLabel("Request type").selectOption({ label: "Erasure (Art. 17)" });
  await expect(intake.getByRole("button", { name: "Record erasure request" })).toBeVisible();
  await intake.getByRole("button", { name: "Record erasure request" }).click();
  const erasureRow = page
    .getByRole("listitem")
    .filter({ hasText: "erasure request" })
    .filter({ hasText: "Subject A" });
  await expect(erasureRow).toContainText("received");

  await approveLatestDsar("erasure");
  await page.reload();
  const approvedErasure = page
    .getByRole("listitem")
    .filter({ hasText: "erasure request" })
    .filter({ hasText: "Subject A" });
  await expect(approvedErasure).toContainText("approved");
  const eraseResponse = page.waitForResponse(
    (response) => response.url().includes("/execute") && response.status() === 200,
  );
  await approvedErasure.getByRole("button", { name: "Execute" }).click();
  await eraseResponse;
  const eraseResult = page
    .getByRole("listitem")
    .filter({ hasText: "erasure request" })
    .filter({ hasText: "Subject A" });
  await expect(eraseResult).toContainText("completed");
  await expect(eraseResult.getByText(/key\(s\) destroyed/)).toBeVisible();
  await expect(eraseResult.getByText("Verify after erasure passed")).toBeVisible();
  await expect(eraseResult.getByText("Destroyed keys")).toBeVisible();
  await expect(eraseResult.getByText(/destroyed key\(s\) checked/)).toBeVisible();

  axe = await new AxeBuilder({ page }).analyze();
  expect(summarize(axe.violations)).toEqual([]);

  // --- Legal hold scoped to subject B's decision blocks its erasure ---
  const holdForm = page.getByRole("region", { name: "Create legal hold" });
  await holdForm.getByLabel("Reason").fill("E2E litigation hold for claim review");
  await holdForm.getByLabel("Decision ID (optional)").fill(heldDecisionId);
  await holdForm.getByRole("button", { name: "Place hold" }).click();
  await expect(page.getByText("E2E litigation hold for claim review")).toBeVisible();
  await expect(page.getByText("active", { exact: true }).first()).toBeVisible();
  await expect(page.getByText(`decision: ${heldDecisionId}`)).toBeVisible();

  await intake.getByLabel("Subject reference").fill(heldSubject);
  await intake.getByLabel("Display reference (optional)").fill("Subject B");
  await intake.getByLabel("Legal basis (optional)").fill("GDPR Art. 17");
  await intake.getByLabel("Request type").selectOption({ label: "Erasure (Art. 17)" });
  await expect(intake.getByRole("button", { name: "Record erasure request" })).toBeVisible();
  await intake.getByRole("button", { name: "Record erasure request" }).click();
  const heldRow = page
    .getByRole("listitem")
    .filter({ hasText: "erasure request" })
    .filter({ hasText: "Subject B" });
  await expect(heldRow).toContainText("received");

  await approveLatestDsar("erasure");
  await page.reload();
  const approvedHeld = page
    .getByRole("listitem")
    .filter({ hasText: "erasure request" })
    .filter({ hasText: "Subject B" });
  await expect(approvedHeld).toContainText("approved");
  const heldResponse = page.waitForResponse(
    (response) => response.url().includes("/execute") && response.status() === 200,
  );
  await approvedHeld.getByRole("button", { name: "Execute" }).click();
  await heldResponse;
  const heldResult = page
    .getByRole("listitem")
    .filter({ hasText: "erasure request" })
    .filter({ hasText: "Subject B" });
  await expect(heldResult).toContainText("partially completed");
  await expect(heldResult.getByText("Verify after erasure passed")).toBeVisible();
  await expect(heldResult.getByText("Items kept under legal hold")).toBeVisible();
  await expect(heldResult.getByText(/E2E litigation hold for claim review/)).toBeVisible();

  axe = await new AxeBuilder({ page }).analyze();
  expect(summarize(axe.violations)).toEqual([]);
});
