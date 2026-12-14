import { test } from "@playwright/test";
import { signIn } from "./helpers";

/** Visual evidence at 390/768/1440. Opt-in: SCREENSHOTS=1 (writes to ../../docs/screenshots). */
const OUT = "../../docs/screenshots";
const WIDTHS = [390, 768, 1440];
test.skip(!process.env.SCREENSHOTS, "set SCREENSHOTS=1 to capture");
test.describe.configure({ mode: "serial" });

async function shoot(page: import("@playwright/test").Page, name: string) {
  for (const w of WIDTHS) {
    await page.setViewportSize({ width: w, height: w === 390 ? 844 : w === 768 ? 1024 : 900 });
    await page.waitForTimeout(300);
    await page.screenshot({ path: `${OUT}/${name}-${w}.png`, fullPage: false });
  }
}

test("public pages", async ({ page }) => {
  for (const [p, n] of [["/", "home"], ["/pathashala", "pathashala"], ["/kalashala", "kalashala"], ["/login", "login"]] as const) {
    await page.goto(p);
    await page.waitForLoadState("networkidle");
    await shoot(page, n);
  }
});

test("institution app", async ({ page }) => {
  await signIn(page, "owner@school-a.example");
  await page.waitForURL(/\/app/);
  await page.waitForLoadState("networkidle");
  await shoot(page, "app-home");
  await page.goto("/app/students");
  await page.waitForLoadState("networkidle");
  await shoot(page, "app-students");
});

test("control centre", async ({ page }) => {
  await signIn(page, "owner@manima.example", { platform: true });
  await page.waitForURL(/\/platform/);
  await page.waitForLoadState("networkidle");
  await shoot(page, "platform-overview");
  await page.goto("/platform/tenants");
  await page.getByRole("link", { name: /School A/ }).click();
  await page.getByRole("tab", { name: "Entitlements" }).click();
  await page.waitForLoadState("networkidle");
  await shoot(page, "platform-entitlements");
});

/** V4-03 acceptance personas beyond admin: cashier, faculty and parent (non-privileged roles sign in without MFA). */
for (const [email, start, name] of [
  ["cashier@school-a.example", "/app/receipts", "cashier-receipts"],
  ["cashier@school-a.example", "/app/fees", "cashier-fees"],
  ["teacher@school-a.example", "/app/attendance", "faculty-attendance"],
  ["parent@school-a.example", "/parent", "parent-home"],
] as const) {
  test(`persona ${name}`, async ({ page }) => {
    await signIn(page, email, { mfa: false });
    await page.waitForURL(/\/(app|parent)/);
    await page.goto(start);
    await page.waitForLoadState("networkidle");
    await shoot(page, name);
  });
}
