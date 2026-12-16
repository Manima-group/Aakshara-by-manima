"use client";

import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { useState, type FormEvent } from "react";
import { Field } from "@/design/components";
import { api, ApiError } from "@/lib/api";

/** One-time guardian activation: the school sends this link to the email on the application. */
export function ActivateFlow() {
  const sp = useSearchParams();
  const tenant = sp.get("t") ?? "";
  const token = sp.get("token") ?? "";
  const [pw, setPw] = useState("");
  const [pw2, setPw2] = useState("");
  const [error, setError] = useState("");
  const [done, setDone] = useState<{ email: string; links_verified: number } | null>(null);
  const [busy, setBusy] = useState(false);
  async function submit(e: FormEvent) {
    e.preventDefault(); setError("");
    if (pw.length < 10) return setError("Use at least 10 characters for your password.");
    if (pw !== pw2) return setError("The two passwords do not match.");
    setBusy(true);
    try {
      setDone(await api("/auth/activate", { body: { tenant_slug: tenant, token, new_password: pw } }));
    } catch (x) {
      setError(x instanceof ApiError ? x.message : "Activation failed. Please try again.");
    } finally { setBusy(false); }
  }
  return (
    <div className="auth-card">
      <Link href="/" className="brand" style={{ marginBottom: 16 }}>
        {/* eslint-disable-next-line @next/next/no-img-element */}
        <img src="/icons/aakshara.svg" alt="" width={36} height={36} />
        <span>Aakshara <span className="brand-sub">by Manima</span></span>
      </Link>
      <h1>{done ? "Your account is ready" : "Activate your parent account"}</h1>
      {!tenant || !token ? (
        <div className="error-summary" role="alert">This activation link is incomplete. Open the full link from the school&apos;s message, or ask the school to send a new one.</div>
      ) : done ? (
        <>
          <p role="status">You can now sign in as <strong>{done.email}</strong>. {done.links_verified ? `Your link to ${done.links_verified === 1 ? "your child" : `${done.links_verified} children`} is verified.` : ""}</p>
          <Link href="/login" className="btn btn-primary">Go to sign in</Link>
        </>
      ) : (
        <form onSubmit={submit} noValidate>
          <p className="muted">Choose a password for the parent portal. You will see your child&apos;s attendance, results and fees, and can pay online.</p>
          {error && <div className="error-summary" role="alert">{error}</div>}
          <Field id="act_pw" label="New password" required hint="At least 10 characters">{(a) => <input {...a} type="password" autoComplete="new-password" className="input" value={pw} onChange={(e) => setPw(e.target.value)} />}</Field>
          <Field id="act_pw2" label="Repeat password" required>{(a) => <input {...a} type="password" autoComplete="new-password" className="input" value={pw2} onChange={(e) => setPw2(e.target.value)} />}</Field>
          <button className="btn btn-primary" type="submit" disabled={busy}>{busy ? "Activating…" : "Activate account"}</button>
        </form>
      )}
    </div>
  );
}
