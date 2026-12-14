import AxeBuilder from "@axe-core/playwright";
import { expect, test } from "@playwright/test";
import { signIn } from "./helpers";

/**
 * V4-01 outcome: parents can pay and retrieve institution-branded receipts (web/PWA).
 * Sandbox only: the checkout is labelled and no real money moves. On a DB where this child has no dues left
 * (re-runs against the same seed), the test verifies the paid-up state and receipt download instead.
 */
test("parent sees dues, pays through sandbox checkout and downloads the issued receipt", async ({ page }) => {
  await signIn(page, "parent@school-a.example", { mfa: false });
  await page.waitForURL(/\/parent/);
  const fees = page.getByRole("region", { name: "Fees & receipts" });
  await expect(fees).toBeVisible({ timeout: 20_000 });
  const axe = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag22aa"]).analyze();
  expect(axe.violations.filter((v) => v.impact === "serious" || v.impact === "critical")).toEqual([]);

  const receiptRows = fees.getByRole("table", { name: "Receipts" }).getByRole("row");
  const before = (await fees.getByRole("table", { name: "Receipts" }).count()) ? await receiptRows.count() : 1;
  const pay = fees.getByRole("button", { name: "Pay online" });
  if (await pay.count()) {
    await pay.click();
    await expect(fees.getByText("Sandbox checkout (no real money moves).")).toBeVisible();
    await fees.getByRole("button", { name: "Complete sandbox payment" }).click();
    await expect(fees.getByText(/Sandbox payment recorded/)).toBeVisible();
    // receipt is issued by the outbox worker (dispatch every 10 s); the panel reloads itself after 12 s
    await expect.poll(async () => receiptRows.count(), { timeout: 45_000, intervals: [3_000] }).toBeGreaterThan(before);
  } else {
    await expect(fees.getByText("Due now")).toBeVisible();
  }
  // The PDF opens through a short-lived signed link (SEC-13); assert the browser actually fetched it.
  const [req] = await Promise.all([
    page.context().waitForEvent("request", (r) => r.url().includes("/api/v1/files/blob?t=")),
    fees.getByRole("button", { name: /Download receipt .* as PDF/ }).first().click(),
  ]);
  const res = await req.response();
  expect(res?.status()).toBe(200);
  expect(res?.headers()["content-type"]).toContain("application/pdf");
});
