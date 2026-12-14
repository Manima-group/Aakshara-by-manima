"use client";

import { useEffect, useRef, useState } from "react";
import { ApiError, api } from "@/lib/api";
import { ErrorSummary, Field } from "@/design/components";

declare global {
  interface Window {
    turnstile?: { render: (el: HTMLElement, opts: { sitekey: string; callback: (t: string) => void; "expired-callback"?: () => void }) => string };
  }
}

const SITE_KEY = process.env.NEXT_PUBLIC_TURNSTILE_SITE_KEY;

type Values = {
  institution_name: string; contact_name: string; contact_email: string; contact_phone: string; city: string;
  size_students: string; message: string; consent_contact: boolean; website: string;
};
const EMPTY: Values = { institution_name: "", contact_name: "", contact_email: "", contact_phone: "", city: "", size_students: "", message: "", consent_contact: false, website: "" };

function validate(v: Values, captcha: string | null): Record<string, string> {
  const e: Record<string, string> = {};
  if (v.institution_name.trim().length < 2) e.institution_name = "Enter your institution’s name";
  if (v.contact_name.trim().length < 2) e.contact_name = "Enter your name";
  if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(v.contact_email)) e.contact_email = "Enter a valid email address";
  if (v.contact_phone && !/^\+?[0-9 ]{7,20}$/.test(v.contact_phone)) e.contact_phone = "Use digits only, e.g. +91 90000 00000";
  if (v.size_students && !(Number(v.size_students) >= 1 && Number(v.size_students) <= 200000)) e.size_students = "Enter a number of students between 1 and 200,000";
  if (!v.consent_contact) e.consent_contact = "Please agree to be contacted about your demo";
  if (!captcha) e.captcha = "Complete the verification";
  return e;
}

export function DemoForm({ edition }: { edition: "school" | "college" }) {
  const [v, setV] = useState<Values>(EMPTY);
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [captcha, setCaptcha] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState<string | null>(null);
  const [serverErr, setServerErr] = useState<string | null>(null);
  const tsRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!SITE_KEY || !tsRef.current) return;
    const el = tsRef.current;
    const render = () => window.turnstile?.render(el, { sitekey: SITE_KEY, callback: setCaptcha, "expired-callback": () => setCaptcha(null) });
    if (window.turnstile) { render(); return; }
    const s = document.createElement("script");
    s.src = "https://challenges.cloudflare.com/turnstile/v0/api.js?render=explicit";
    s.async = true;
    s.onload = render;
    document.head.appendChild(s);
  }, []);

  const set = (k: keyof Values) => (e: React.ChangeEvent<HTMLInputElement | HTMLTextAreaElement>) =>
    setV({ ...v, [k]: e.target.type === "checkbox" ? (e.target as HTMLInputElement).checked : e.target.value });

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setServerErr(null);
    const errs = validate(v, captcha);
    setErrors(errs);
    if (Object.keys(errs).length) return;
    setBusy(true);
    try {
      const res = await api<{ status: string; reference?: string }>("/public/demo-enquiries", {
        body: {
          edition, institution_name: v.institution_name.trim(), contact_name: v.contact_name.trim(), contact_email: v.contact_email.trim(),
          contact_phone: v.contact_phone || null, city: v.city || null, size_students: v.size_students ? Number(v.size_students) : null,
          message: v.message || null, consent_contact: v.consent_contact, captcha_token: captcha, website: v.website || null,
        },
      });
      setDone(res.reference ?? "received");
    } catch (err) {
      if (err instanceof ApiError && err.code === "validation_failed" && Array.isArray(err.details)) {
        const fe: Record<string, string> = {};
        for (const d of err.details as { field: string; message: string }[]) fe[d.field] = d.message;
        setErrors(fe);
      } else if (err instanceof ApiError && err.code === "rate_limited") {
        setServerErr("Too many requests from this network. Please try again in a few minutes.");
      } else if (err instanceof ApiError && err.code === "captcha_failed") {
        setCaptcha(null);
        setErrors({ captcha: "Verification failed — please try again" });
      } else {
        setServerErr(`We could not send your request. ${err instanceof ApiError && err.requestId ? `Reference ${err.requestId}.` : ""}`);
      }
    } finally {
      setBusy(false);
    }
  }

  if (done)
    return (
      <div role="status" aria-live="polite">
        <h3>Thank you — we’ve received your request</h3>
        <p>Your reference is <strong>{done}</strong>. A Manima specialist will contact you to schedule a walkthrough.</p>
      </div>
    );

  return (
    <form onSubmit={submit} noValidate aria-describedby="demo-note">
      <ErrorSummary errors={errors} />
      {serverErr && <div className="error-summary" role="alert">{serverErr}</div>}
      <p id="demo-note" className="hint">Fields marked * are required. We only use these details to arrange your demo.</p>
      <div className="form-grid">
        <Field id="institution_name" label={edition === "school" ? "School name" : "College name"} required error={errors.institution_name}>
          {(a) => <input className="input" {...a} value={v.institution_name} onChange={set("institution_name")} maxLength={200} autoComplete="organization" />}
        </Field>
        <Field id="contact_name" label="Your name" required error={errors.contact_name}>
          {(a) => <input className="input" {...a} value={v.contact_name} onChange={set("contact_name")} maxLength={200} autoComplete="name" />}
        </Field>
        <Field id="contact_email" label="Email" required error={errors.contact_email}>
          {(a) => <input className="input" type="email" {...a} value={v.contact_email} onChange={set("contact_email")} autoComplete="email" />}
        </Field>
        <Field id="contact_phone" label="Phone" error={errors.contact_phone}>
          {(a) => <input className="input" type="tel" {...a} value={v.contact_phone} onChange={set("contact_phone")} autoComplete="tel" />}
        </Field>
        <Field id="city" label="City" error={errors.city}>
          {(a) => <input className="input" {...a} value={v.city} onChange={set("city")} maxLength={100} autoComplete="address-level2" />}
        </Field>
        <Field id="size_students" label="Number of students" error={errors.size_students}>
          {(a) => <input className="input" inputMode="numeric" {...a} value={v.size_students} onChange={set("size_students")} />}
        </Field>
      </div>
      <Field id="message" label="What would you like to see?" error={errors.message}>
        {(a) => <textarea className="textarea" {...a} value={v.message} onChange={set("message")} maxLength={2000} />}
      </Field>
      <div className="honeypot" aria-hidden="true">
        <label htmlFor="website">Website</label>
        <input id="website" tabIndex={-1} autoComplete="off" value={v.website} onChange={set("website")} />
      </div>
      <div className="field">
        <label className="check" htmlFor="consent_contact">
          <input id="consent_contact" type="checkbox" checked={v.consent_contact} onChange={set("consent_contact")} aria-invalid={!!errors.consent_contact} aria-describedby={errors.consent_contact ? "consent_contact-err" : undefined} />
          <span>I agree that Manima may contact me about this demo request. <span className="req" aria-hidden="true">*</span></span>
        </label>
        {errors.consent_contact && <span id="consent_contact-err" className="err">{errors.consent_contact}</span>}
      </div>
      <div className="field" id="captcha">
        {SITE_KEY ? (
          <>
            <span className="label">Verification</span>
            <div ref={tsRef} />
          </>
        ) : (
          <fieldset style={{ border: "1px dashed var(--line-2)", borderRadius: 10, padding: 12 }}>
            <legend className="sandbox-label">Sandbox verification (development only)</legend>
            <label className="check" htmlFor="sandbox-captcha">
              <input id="sandbox-captcha" type="checkbox" checked={captcha === "sandbox-pass"} onChange={(e) => setCaptcha(e.target.checked ? "sandbox-pass" : null)} />
              <span>I am a person (sandbox challenge; production uses a real CAPTCHA provider)</span>
            </label>
          </fieldset>
        )}
        {errors.captcha && <span className="err" role="alert">{errors.captcha}</span>}
      </div>
      <button className="btn btn-primary" type="submit" disabled={busy}>{busy ? "Sending…" : "Request demo"}</button>
    </form>
  );
}
