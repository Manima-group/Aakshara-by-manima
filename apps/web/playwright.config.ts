import { defineConfig, devices } from "@playwright/test";

/**
 * E2E runs against an already-running web server (WEB_ORIGIN, default http://localhost:3006) that proxies
 * to a seeded API. Start them first, e.g.:
 *   API_ORIGIN=http://localhost:8006 npm run build && API_ORIGIN=http://localhost:8006 npx next start -p 3006
 * CHROMIUM_PATH lets CI or sandboxes point at a preinstalled Chromium.
 */
export default defineConfig({
  testDir: "tests/e2e",
  timeout: 60_000,
  fullyParallel: false,
  workers: 1,
  retries: 0,
  reporter: [["list"]],
  use: {
    baseURL: process.env.WEB_ORIGIN ?? "http://localhost:3006",
    trace: "off",
    launchOptions: process.env.CHROMIUM_PATH ? { executablePath: process.env.CHROMIUM_PATH } : {},
  },
  projects: [{ name: "chromium", use: { ...devices["Desktop Chrome"] } }],
});
