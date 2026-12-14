"use client";

import { useEffect, useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import Link from "next/link";
import QRCode from "qrcode";
import { ApiError, api, setCsrf } from "@/lib/api";
import { Field } from "@/design/components";
import type { Me } from "@/lib/types";

type LoginOut = {
  mfa_required: boolean; mfa_enrolment_required: boolean; csrf_token: string;
  tenant: { slug: string; name: string; edition: string } | null;
  memberships: { tenant_slug: string; tenant_name: string; edition: string; roles: string[] }[];
};

function safeNext(n: string | null, platform: boolean): string {
  if (n && n.startsWith("/") && !n.startsWith("//")) return n;
  return platform ? "/platform" : "/app";
}

export function LoginFlow() {
  const router = useRouter();
  const sp = useSearchParams();
  const [portal, setPortal] = useState<"institution" | "platform">("institution");
  const [step, setStep] = useState<"credentials" | "tenant" | "mfa">(sp.get("step") === "mfa" ? "mfa" : "credentials");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [code, setCode] = useState("");
  const [memberships, setMemberships] = useState<LoginOut["memberships"]>([]);
  const [tenantSlug, setTenantSlug] = useState<string | null>(null);
  const [enrol, setEnrol] = useState<{ qr: string; secret: string } | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (step !== "mfa") return;
    // Recover session state (CSRF + whether enrolment is needed) when arriving via redirect.
    api<Me>("/me").then((m) => {
      setCsrf(m.csrf_token);
      setPortal(m.is_platform ? "platform" : "institution");
      if (!m.mfa_enabled) startEnrol();
      if (m.mfa_verified) router.replace(safeNext(sp.get("next"), m.is_platform));
    }).catch(() => setStep("credentials"));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [step]);

  async function startEnrol() {
    try {
      const r = await api<{ secret: string; otpauth_uri: string }>("/auth/mfa/enrol", { method: "POST" });
      setEnrol({ secret: r.secret, qr: await QRCode.toDataURL(r.otpauth_uri, { margin: 1, width: 200 }) });
    } catch (e) {
      if (!(e instanceof ApiError && e.code === "mfa_already_enrolled")) setError((e as Error).message);
    }
  }

  async function doLogin(slug?: string) {
    setBusy(true);
    setError(null);
    try {
      const r = await api<LoginOut>("/auth/login", { body: { email, password, portal, tenant_slug: slug ?? null } });
      setCsrf(r.csrf_token);
      if (portal === "institution" && !slug && r.memberships.length > 1) {
        setMemberships(r.memberships);
        setTenantSlug(r.tenant?.slug ?? r.memberships[0].tenant_slug);
        setStep("tenant");
        return;
      }
      if (r.mfa_required) {
        setStep("mfa");
        if (r.mfa_enrolment_required) await startEnrol();
        return;
      }
      router.replace(safeNext(sp.get("next"), portal === "platform"));
    } catch (e) {
      setError(e instanceof ApiError && e.code === "rate_limited" ? "Too many attempts. Please wait a few minutes and try again." : e instanceof ApiError ? e.message : "Sign-in failed");
    } finally {
      setBusy(false);
    }
  }

  async function verify(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await api("/auth/mfa/verify", { body: { code: code.trim() } });
      router.replace(safeNext(sp.get("next"), portal === "platform"));
    } catch (err) {
      setError(err instanceof ApiError && err.code === "rate_limited" ? "Too many attempts. Please wait." : "That code did not work. Check your authenticator app and try again.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="auth-card">
      <Link href="/" className="brand" style={{ marginBottom: 16 }}>
        {/* eslint-disable-next-line @next/next/no-img-element */}
        <img src="/icons/aakshara.svg" alt="" width={36} height={36} />
        <span>Aakshara <span className="brand-sub">by Manima</span></span>
      </Link>
      <h1>{step === "mfa" ? "Verify it’s you" : step === "tenant" ? "Choose institution" : "Sign in"}</h1>
      {error && <div className="error-summary" role="alert">{error}</div>}

      {step === "credentials" && (
        <form onSubmit={(e) => { e.preventDefault(); doLogin(); }}>
          <div className="seg" role="group" aria-label="Portal">
            <button type="button" aria-pressed={portal === "institution"} onClick={() => setPortal("institution")}>Institution</button>
            <button type="button" aria-pressed={portal === "platform"} onClick={() => setPortal("platform")}>Manima Control Centre</button>
          </div>
          <Field id="email" label="Email" required>
            {(a) => <input className="input" type="email" autoComplete="username" {...a} value={email} onChange={(e) => setEmail(e.target.value)} />}
          </Field>
          <Field id="password" label="Password" required>
            {(a) => <input className="input" type="password" autoComplete="current-password" {...a} value={password} onChange={(e) => setPassword(e.target.value)} />}
          </Field>
          <button className="btn btn-primary" style={{ width: "100%" }} disabled={busy || !email || !password} type="submit">{busy ? "Signing in…" : "Sign in"}</button>
          <p className="meta" style={{ marginTop: 12 }}>Privileged accounts require an authenticator app code after your password.</p>
        </form>
      )}

      {step === "tenant" && (
        <form onSubmit={(e) => { e.preventDefault(); if (tenantSlug) doLogin(tenantSlug); }}>
          <fieldset style={{ border: 0, padding: 0 }}>
            <legend className="label">You belong to more than one institution</legend>
            {memberships.map((m) => (
              <label key={m.tenant_slug} className="check">
                <input type="radio" name="tenant" checked={tenantSlug === m.tenant_slug} onChange={() => setTenantSlug(m.tenant_slug)} />
                <span>{m.tenant_name} <span className="meta">({m.edition}, {m.roles.join(", ")})</span></span>
              </label>
            ))}
          </fieldset>
          <button className="btn btn-primary" type="submit" disabled={busy}>Continue</button>
        </form>
      )}

      {step === "mfa" && (
        <form onSubmit={verify}>
          {enrol && (
            <div className="card" style={{ marginBottom: 12 }}>
              <p><strong>Set up your authenticator app.</strong> Scan this QR code, then enter the 6-digit code.</p>
              {/* eslint-disable-next-line @next/next/no-img-element */}
              <img src={enrol.qr} alt="QR code for authenticator app enrolment" width={200} height={200} />
              <p className="meta">Can’t scan? Enter this key: <code>{enrol.secret}</code></p>
            </div>
          )}
          <Field id="code" label="6-digit code" required hint="From your authenticator app">
            {(a) => <input className="input num" inputMode="numeric" autoComplete="one-time-code" pattern="\d{6,8}" maxLength={8} {...a} value={code} onChange={(e) => setCode(e.target.value.replace(/\D/g, ""))} />}
          </Field>
          <button className="btn btn-primary" style={{ width: "100%" }} disabled={busy || code.length < 6} type="submit">{busy ? "Verifying…" : "Verify"}</button>
        </form>
      )}
    </div>
  );
}
