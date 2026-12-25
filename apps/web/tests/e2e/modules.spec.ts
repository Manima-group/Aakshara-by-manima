import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";
import { signIn } from "./helpers";

/**
 * Module sweep: as each seeded owner, open every module the capability-driven nav offers and check that
 * the page renders without API 5xx/4xx errors and without serious/critical axe violations.
 */
test.describe.configure({ mode: "serial" });
// One test opens every module page (about 70 per institution and growing), each with an axe scan.
test.setTimeout(240_000);

async function sweep(page: Page, tenant: string) {
  const bad: string[] = [];
  page.on("response", (r) => {
    const u = new URL(r.url());
    if (u.pathname.startsWith("/api/v1/") && r.status() >= 400 && r.status() !== 401) bad.push(`${r.status()} ${u.pathname}`);
  });
  await signIn(page, `owner@${tenant}.example`);
  await expect(page).toHaveURL(/\/app/);
  const nav = page.getByRole("navigation", { name: /main|primary|modules/i });
  await expect(nav.getByRole("link", { name: "Students" })).toBeVisible();
  const hrefs = await nav.getByRole("link").evaluateAll((els) => els.map((e) => (e as HTMLAnchorElement).getAttribute("href") || ""));
  const modules = [...new Set(hrefs.filter((h) => h.startsWith("/app/")))];
  expect(modules.length).toBeGreaterThan(5);
  for (const href of modules) {
    await page.goto(href);
    await page.waitForLoadState("networkidle");
    await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
    await expect(page.getByText("Request failed")).toHaveCount(0);
    const axe = await new AxeBuilder({ page }).analyze();
    const serious = axe.violations.filter((v) => v.impact === "serious" || v.impact === "critical");
    expect(serious.map((v) => `${href}: ${v.id}`)).toEqual([]);
  }
  expect(bad).toEqual([]);
  return modules;
}

test("school-a owner can open every entitled module without API errors", async ({ page }) => {
  const m = await sweep(page, "school-a");
  expect(m).toContain("/app/transport");
  expect(m).toContain("/app/inbox");
});

test("college-c owner can open every entitled module without API errors", async ({ page }) => {
  await page.waitForTimeout(1000);
  const m = await sweep(page, "college-c");
  expect(m.some((h) => h === "/app/placements" || h === "/app/research")).toBeTruthy();
});
