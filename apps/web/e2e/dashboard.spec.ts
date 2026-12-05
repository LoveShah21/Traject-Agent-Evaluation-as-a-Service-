import { expect, test } from "@playwright/test";
import path from "path";

const SCREENSHOTS_DIR = path.resolve(__dirname, "../../../docs/screenshots");

test.describe("Traject Dashboard & Proxy Security", () => {
  test("anonymous requests cannot read or write through proxy", async ({ request }) => {
    const anonRead = await request.get("/api/v1/projects");
    expect(anonRead.status()).toBe(401);

    const anonWrite = await request.post("/api/v1/datasets", {
      data: { project_id: "00000000-0000-0000-0000-000000000001", name: "evil" },
    });
    expect(anonWrite.status()).toBe(401);

    const badMethod = await request.put("/api/v1/projects");
    expect(badMethod.status()).toBe(405);
  });

  test("authenticated user sees real data across all dashboard views and screenshots are captured", async ({ page, request }) => {
    await page.goto("/");
    await expect(page.getByRole("heading", { name: "Traject Dashboard" })).toBeVisible();

    // Sign in with dashboard passcode
    await page.getByLabel("Dashboard Passcode").fill(process.env.TRAJECT_DASHBOARD_PASSCODE || "traject-demo");
    await page.getByRole("button", { name: "Sign In" }).click();

    // Wait for real project selector to load
    await expect(page.locator("select").first()).toContainText("Default Project", { timeout: 15_000 });

    // Verify allowlisted vs disallowed proxy path once authenticated
    const disallowed = await page.request.get("/api/v1/unknown-admin-route");
    expect(disallowed.status()).toBe(403);

    // 1. Overview
    await page.waitForTimeout(500);
    await page.screenshot({ path: path.join(SCREENSHOTS_DIR, "01_overview.png"), fullPage: true });

    // 2. Sessions Explorer
    await page.getByRole("button", { name: /Session Explorer/i }).click();
    await page.waitForTimeout(400);
    await page.screenshot({ path: path.join(SCREENSHOTS_DIR, "02_sessions.png"), fullPage: true });

    // 3. Run Comparison
    await page.getByRole("button", { name: /Run Comparison/i }).click();
    await page.waitForTimeout(400);
    await page.screenshot({ path: path.join(SCREENSHOTS_DIR, "03_comparison.png"), fullPage: true });

    // 4. Regressions & Alerts
    await page.getByRole("button", { name: /Regression & SPC/i }).click();
    await page.waitForTimeout(400);
    await page.screenshot({ path: path.join(SCREENSHOTS_DIR, "04_regressions.png"), fullPage: true });

    // 5. Datasets
    await page.getByRole("button", { name: /Golden Datasets/i }).click();
    await page.waitForTimeout(400);
    await page.screenshot({ path: path.join(SCREENSHOTS_DIR, "05_datasets.png"), fullPage: true });

    // 6. Evaluators
    await page.getByRole("button", { name: /Evaluators Registry/i }).click();
    await expect(page.getByText("Trajectory Matcher")).toBeVisible({ timeout: 10_000 });
    await page.screenshot({ path: path.join(SCREENSHOTS_DIR, "06_evaluators.png"), fullPage: true });

    // Confirm no API key string appears in page HTML or scripts
    const html = await page.content();
    expect(html).not.toContain("traject_dev_engineer_key");
    void request;
  });
});
