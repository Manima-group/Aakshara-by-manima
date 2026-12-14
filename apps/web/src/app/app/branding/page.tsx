"use client";

import { useState, type FormEvent } from "react";
import { ModuleGate } from "@/components/app/ModuleGate";
import { ConfirmDialog, ErrorSummary, Field, PageHead } from "@/design/components";
import { ApiErrorView } from "@/design/states";
import { api } from "@/lib/api";
import { useSession } from "@/lib/session";
import { fieldErrors } from "@/lib/useApi";

/** WCAG relative-luminance contrast against white (same rule the API enforces). */
function contrast(hex: string): number {
  if (!/^#[0-9a-f]{6}$/i.test(hex)) return 0;
  const ch = (i: number) => { const c = parseInt(hex.slice(i, i + 2), 16) / 255; return c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4; };
  const L = 0.2126 * ch(1) + 0.7152 * ch(3) + 0.0722 * ch(5);
  return 1.05 / (L + 0.05);
}

function Branding() {
  const { me, caps, refresh } = useSession();
  const b = me.tenant?.branding ?? {};
  const canPublish = !!caps?.permissions.includes("tenancy.branding.publish");
  const [f, setF] = useState({ institution_name: b.institution_name ?? me.tenant?.name ?? "", primary_color: b.primary_color ?? "#10234B", accent_color: b.accent_color ?? "#2154D8", receipt_footer: b.receipt_footer ?? "" });
  const [errs, setErrs] = useState<Record<string, string>>({});
  const [err, setErr] = useState<unknown>(null);
  const [draft, setDraft] = useState<number | null>(null);
  const [confirm, setConfirm] = useState(false);
  const [msg, setMsg] = useState("");
  const ratio = contrast(f.primary_color);

  async function save(e: FormEvent) {
    e.preventDefault();
    const v: Record<string, string> = {};
    if (f.institution_name.trim().length < 2) v.b_name = "Enter the institution name";
    if (ratio < 4.5) v.b_primary = `Primary colour contrast is ${ratio.toFixed(2)}:1; it must be at least 4.5:1 against white`;
    if (!/^#[0-9a-f]{6}$/i.test(f.accent_color)) v.b_accent = "Use a 6-digit hex colour";
    setErrs(v);
    if (Object.keys(v).length) return;
    setErr(null);
    try {
      const r = await api<{ version_no: number }>("/institution/branding/drafts", { body: { ...f, receipt_footer: f.receipt_footer || null } });
      setDraft(r.version_no);
      setMsg(`Draft version ${r.version_no} saved. Preview below, then publish.`);
    } catch (x) {
      const fe = fieldErrors(x); if (Object.keys(fe).length) setErrs(fe); else setErr(x);
    }
  }
  async function publish() {
    setConfirm(false);
    try { await api(`/institution/branding/${draft}/publish`, { body: {} }); setMsg(`Version ${draft} published.`); setDraft(null); await refresh(); } catch (x) { setErr(x); }
  }
  return (
    <>
      <PageHead title="Branding" crumbs={[{ href: "/app", label: "Home" }, { label: "Settings" }, { label: "Branding" }]}>
        <p className="muted">Branding applies to documents, receipts and portals. Changes are versioned: save a draft, preview, then publish.</p>
      </PageHead>
      {err ? <ApiErrorView error={err} /> : null}
      {msg && <p role="status" className="badge badge-ok">{msg}</p>}
      <div className="grid-2">
        <form className="card" onSubmit={save} noValidate aria-labelledby="bd">
          <h2 id="bd" className="h3">Draft</h2>
          <ErrorSummary errors={errs} />
          <Field id="b_name" label="Institution name" required error={errs.b_name}>{(a) => <input {...a} className="input" value={f.institution_name} onChange={(e) => setF({ ...f, institution_name: e.target.value })} />}</Field>
          <Field id="b_primary" label="Primary colour" required error={errs.b_primary} hint={`Contrast against white: ${ratio.toFixed(2)}:1 (minimum 4.5:1)`}>
            {(a) => <input {...a} className="input" value={f.primary_color} onChange={(e) => setF({ ...f, primary_color: e.target.value })} pattern="#[0-9A-Fa-f]{6}" />}
          </Field>
          <Field id="b_accent" label="Accent colour" required error={errs.b_accent}>{(a) => <input {...a} className="input" value={f.accent_color} onChange={(e) => setF({ ...f, accent_color: e.target.value })} />}</Field>
          <Field id="b_footer" label="Receipt footer">{(a) => <textarea {...a} className="textarea" maxLength={300} value={f.receipt_footer} onChange={(e) => setF({ ...f, receipt_footer: e.target.value })} />}</Field>
          <div className="btn-row">
            <button className="btn btn-secondary" type="submit">Save draft</button>
            {canPublish && draft !== null && <button className="btn btn-primary" type="button" onClick={() => setConfirm(true)}>Publish version {draft}</button>}
          </div>
        </form>
        <div className="card" aria-labelledby="bp">
          <h2 id="bp" className="h3">Preview</h2>
          <div style={{ border: "1px solid var(--line)", borderRadius: 12, overflow: "hidden" }}>
            <div style={{ background: /^#[0-9a-f]{6}$/i.test(f.primary_color) ? f.primary_color : "#10234B", color: "#fff", padding: 16, fontWeight: 700 }}>{f.institution_name || "Institution name"}</div>
            <div style={{ padding: 16 }}>
              <p>Receipt no. R-0001 · Sample only</p>
              <p style={{ borderTop: `3px solid ${/^#[0-9a-f]{6}$/i.test(f.accent_color) ? f.accent_color : "#2154D8"}`, paddingTop: 8 }} className="small">{f.receipt_footer || "Receipt footer text"}</p>
            </div>
          </div>
        </div>
      </div>
      <ConfirmDialog open={confirm} title={`Publish branding version ${draft}?`} confirmLabel="Publish" onCancel={() => setConfirm(false)} onConfirm={publish}
        body="New documents will use this branding. Documents already issued keep the branding they were issued with." />
    </>
  );
}

export default function Page() {
  return <ModuleGate slug="branding"><Branding /></ModuleGate>;
}
