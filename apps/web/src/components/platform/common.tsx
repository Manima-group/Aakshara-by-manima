"use client";

import { useState, type ReactNode } from "react";
import { ConfirmDialog, Field } from "@/design/components";
import { ApiErrorView } from "@/design/states";
import { api } from "@/lib/api";

export type Tenant = { id: string; slug: string; name: string; edition: string; lifecycle: string; is_demo: boolean; config_version: number };
export type PlanVersion = { id: string; version_no: number; status: string; price_minor: number; currency: string; billing_unit: string; period: string; features: string[] };
export type Plan = { id: string; code: string; name: string; edition: string; versions: PlanVersion[] };

export const PCRUMB = { href: "/platform", label: "Control Centre" };

/** Reason-gated platform action: confirm dialog + mandatory reason (≥5 chars, mirrors the API). */
export function ReasonAction({ label, title, danger, onSubmit, children, requireReason = true }: {
  label: string; title: string; danger?: boolean; requireReason?: boolean; onSubmit: (reason: string) => Promise<unknown>; children?: ReactNode;
}) {
  const [open, setOpen] = useState(false);
  const [reason, setReason] = useState("");
  const [err, setErr] = useState<unknown>(null);
  const [done, setDone] = useState("");
  const [reasonErr, setReasonErr] = useState("");
  return (
    <>
      <button type="button" className={`btn btn-sm ${danger ? "btn-danger" : "btn-secondary"}`} onClick={() => { setOpen(true); setDone(""); setErr(null); }}>{label}</button>
      {done && <span role="status" className="badge badge-ok">{done}</span>}
      {err ? <ApiErrorView error={err} /> : null}
      <ConfirmDialog open={open} title={title} confirmLabel={label} destructive={danger}
        onCancel={() => setOpen(false)}
        onConfirm={async () => {
          if (requireReason && reason.trim().length < 5) { setReasonErr("Enter a reason of at least 5 characters"); return; }
          try { await onSubmit(reason.trim()); setDone("Saved"); } catch (e) { setErr(e); }
          setOpen(false); setReason(""); setReasonErr("");
        }}>
        {children}
        {requireReason && <Field id={`reason-${label.replace(/\W+/g, "-")}`} label="Reason (recorded in audit)" required error={reasonErr} hint="At least 5 characters.">
          {(a) => <textarea {...a} className="textarea" value={reason} onChange={(e) => setReason(e.target.value)} />}
        </Field>}
      </ConfirmDialog>
    </>
  );
}

export const post = (path: string, body: unknown) => api(path, { body });
