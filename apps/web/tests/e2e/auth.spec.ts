import { expect, test } from "@playwright/test";
import { signIn } from "./helpers";

// MFA codes are single-window; run serially and space logins so each gets a fresh TOTP window when needed.
test.describe.configure({ mode: "serial" });

test("school-a owner: login + MFA, nav built from capabilities includes Transport", async ({ page }) => {
  await signIn(page, "owner@school-a.example");
  await expect(page).toHaveURL(/\/app/);
  const nav = page.getByRole("navigation", { name: /main|primary|modules/i });
  await expect(nav.getByRole("link", { name: "Transport" })).toBeVisible();
  await expect(nav.getByRole("link", { name: "Students" })).toBeVisible();
});

test("school-b owner: Transport is not in the nav and the deep link is denied", async ({ page }) => {
  await signIn(page, "owner@school-b.example");
  await expect(page).toHaveURL(/\/app/);
  const nav = page.getByRole("navigation", { name: /main|primary|modules/i });
  await expect(nav.getByRole("link", { name: "Students" })).toBeVisible();
  await expect(nav.getByRole("link", { name: "Transport" })).toHaveCount(0);
  await page.goto("/app/transport");
  await expect(page.getByText(/not enabled|not available|don.t have access/i).first()).toBeVisible();
});

test("platform owner: Control Centre entitlements screen with preview gate", async ({ page }) => {
  await signIn(page, "owner@manima.example", { platform: true });
  await expect(page).toHaveURL(/\/platform/);
  await page.getByRole("link", { name: /^(Tenants|Institutions)$/ }).first().click();
  await page.getByRole("link", { name: /School A/ }).click();
  await page.getByRole("tab", { name: "Entitlements" }).click();
  await expect(page.getByRole("tabpanel")).toContainText(/Transport|campus\.transport/);
  await expect(page.getByRole("button", { name: /Preview/ })).toBeVisible();
});
