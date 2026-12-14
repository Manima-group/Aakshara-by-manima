import AxeBuilder from "@axe-core/playwright";
import { expect, test } from "@playwright/test";

const SCHOOL = "Aakshara Pathashala by Manima — School Management System";
const COLLEGE = "Aakshara Kalashala by Manima — College Management System";

test("home offers the School/College choice with exact product names", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByText(SCHOOL, { exact: true }).first()).toBeVisible();
  await expect(page.getByText(COLLEGE, { exact: true }).first()).toBeVisible();
  await page.getByRole("link", { name: "Explore Pathashala" }).click();
  await expect(page).toHaveURL(/\/pathashala$/);
  await expect(page.getByRole("heading", { level: 1 })).toContainText("Aakshara Pathashala by Manima");
});

test("product page demo form validates, then submits to the public API", async ({ page }) => {
  await page.goto("/kalashala");
  await page.getByRole("button", { name: "Request demo" }).click();
  await expect(page.locator(".error-summary, .err").first()).toBeVisible();
  await page.getByLabel("College name").fill("E2E Synthetic College");
  await page.getByLabel("Your name").fill("Test Person");
  await page.getByLabel("Email").fill(`e2e+${Date.now()}@example.com`);
  await page.getByLabel(/I agree that Manima may contact me/).check();
  await page.getByLabel(/I am a person/).check();
  const resp = page.waitForResponse((r) => r.url().includes("/api/v1/public/demo-enquiries") && r.request().method() === "POST");
  await page.getByRole("button", { name: "Request demo" }).click();
  const r = await resp;
  expect([200, 201, 202]).toContain(r.status());
  await expect(page.getByText(/received your request/)).toBeVisible();
});

test("unknown verification token shows a graceful not-found, never fake success", async ({ page }) => {
  await page.goto("/verify/does-not-exist-123");
  await expect(page.getByRole("alert").filter({ hasText: /No document matches|temporarily unavailable/ })).toBeVisible();
  await expect(page.locator("dl")).toHaveCount(0);
});

for (const path of ["/", "/pathashala", "/login"]) {
  test(`axe: ${path} has no serious or critical violations`, async ({ page }) => {
    await page.goto(path);
    await page.waitForLoadState("networkidle");
    const res = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"]).analyze();
    const bad = res.violations.filter((v) => v.impact === "serious" || v.impact === "critical");
    expect(bad.map((v) => `${v.id}: ${v.nodes.map((n) => n.target.join(" ")).join(", ")}`)).toEqual([]);
  });
}

test("security headers are present (SEC-18)", async ({ request }) => {
  const r = await request.get("/login");
  const h = r.headers();
  expect(h["content-security-policy"]).toContain("frame-ancestors 'none'");
  expect(h["content-security-policy"]).toMatch(/script-src 'self' 'nonce-/);
  expect(h["x-content-type-options"]).toBe("nosniff");
  expect(h["referrer-policy"]).toBeTruthy();
  expect(h["permissions-policy"]).toContain("camera=()");
});
