import { createHmac } from "node:crypto";
import { expect, type Page } from "@playwright/test";

/** Synthetic demo credentials only (seeded data). The TOTP secret is overridable for differently seeded DBs. */
export const PASSWORD = process.env.E2E_PASSWORD ?? "Demo@Aakshara2026";
export const TOTP_SECRET = process.env.E2E_TOTP_SECRET ?? "JBSWY3DPEHPK3PXPJBSWY3DPEHPK3PXP";

function base32(s: string): Buffer {
  const A = "ABCDEFGHIJKLMNOPQRSTUVWXYZ234567";
  let bits = "";
  for (const ch of s.replace(/=+$/, "").toUpperCase()) bits += A.indexOf(ch).toString(2).padStart(5, "0");
  const out: number[] = [];
  for (let i = 0; i + 8 <= bits.length; i += 8) out.push(parseInt(bits.slice(i, i + 8), 2));
  return Buffer.from(out);
}

export function totp(secret = TOTP_SECRET, at = Date.now()): string {
  const counter = Buffer.alloc(8);
  counter.writeBigUInt64BE(BigInt(Math.floor(at / 1000 / 30)));
  const h = createHmac("sha1", base32(secret)).update(counter).digest();
  const o = h[h.length - 1] & 0xf;
  const n = ((h[o] & 0x7f) << 24) | (h[o + 1] << 16) | (h[o + 2] << 8) | h[o + 3];
  return String(n % 1_000_000).padStart(6, "0");
}

/** Sign in through the real UI, including the MFA step when the account is privileged. */
export async function signIn(page: Page, email: string, opts: { platform?: boolean; mfa?: boolean } = {}) {
  await page.goto("/login");
  if (opts.platform) await page.getByRole("button", { name: "Manima Control Centre" }).click();
  await page.getByLabel("Email").fill(email);
  await page.getByLabel("Password").fill(PASSWORD);
  await page.getByRole("button", { name: "Sign in" }).click();
  if (opts.mfa !== false) {
    await expect(page.getByRole("heading", { name: /Verify it/ })).toBeVisible();
    // Avoid reusing a code across tests within the same 30s window if the API enforces replay protection.
    await page.getByLabel("6-digit code").fill(totp());
    await page.getByRole("button", { name: "Verify" }).click();
  }
}
