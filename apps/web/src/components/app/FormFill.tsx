"use client";

import { type FormEvent, useState } from "react";
import { ApiErrorView, EmptyState, LoadingState } from "@/design/states";
import { api, apiUpload } from "@/lib/api";
import { humanize } from "@/lib/format";
import { useApi } from "@/lib/useApi";

type Opt = string | { value: string; label?: Record<string, string> | string };
type FieldSpec = { key: string; type: string; label: Record<string, string>; required?: boolean; options?: Opt[]; help?: Record<string, string> };
type PortalForm = { key: string; name: string; purpose: string; version_no: number; schema: { fields: FieldSpec[] }; answered: boolean };

const optValue = (o: Opt) => (typeof o === "string" ? o : o.value);
const optLabel = (o: Opt) => (typeof o === "string" ? o : typeof o.label === "string" ? o.label : o.label?.en ?? o.value);

/** Surveys and feedback forms for families and students: answer once; staff-only fields never reach the portal. */
export function PortalForms() {
  const list = useApi<PortalForm[]>("/studio/my-forms");
  const [open, setOpen] = useState<string | null>(null);
  if (list.loading) return <LoadingState />;
  if (list.error) return <ApiErrorView error={list.error} onRetry={list.reload} />;
  if (!list.data?.length) return <EmptyState title="No surveys right now">Surveys and feedback forms from the school appear here.</EmptyState>;
  return (
    <ul className="item-list">{list.data.map((f) => (
      <li key={f.key}>
        <strong>{f.name}</strong> <span className="badge badge-info">{humanize(f.purpose)}</span>
        {f.answered ? <span className="meta"> · You have answered this</span> : open === f.key ? <FillForm f={f} onDone={() => { setOpen(null); list.reload(); }} /> : <div className="btn-row"><button type="button" className="btn btn-primary btn-sm" onClick={() => setOpen(f.key)}>Answer</button></div>}
      </li>))}
    </ul>
  );
}

function FillForm({ f, onDone }: { f: PortalForm; onDone: () => void }) {
  const [data, setData] = useState<Record<string, unknown>>({});
  const [err, setErr] = useState<unknown>(null);
  const [key] = useState(() => crypto.randomUUID());
  const set = (k: string, v: unknown) => setData((d) => ({ ...d, [k]: v }));
  async function submit(e: FormEvent) {
    e.preventDefault(); setErr(null);
    try { await api(`/studio/forms/${f.key}/submissions`, { headers: { "Idempotency-Key": key }, body: { data } }); onDone(); } catch (x) { setErr(x); }
  }
  return (
    <form className="stack" onSubmit={submit} aria-label={f.name} style={{ marginTop: 8 }}>
      {f.schema.fields.map((x) => {
        const id = `pf-${f.key}-${x.key}`;
        const label = <>{x.label?.en ?? x.key}{x.required && <span className="req" aria-hidden="true"> *</span>}</>;
        if (x.type === "checkbox" || x.type === "consent") return <label key={x.key} className="check"><input type="checkbox" checked={!!data[x.key]} onChange={(e) => set(x.key, e.target.checked)} /> {label}</label>;
        if (x.type === "dropdown") return <div key={x.key} className="field"><label htmlFor={id}>{label}</label><select id={id} className="select" required={x.required} value={(data[x.key] as string) ?? ""} onChange={(e) => set(x.key, e.target.value || undefined)}><option value="">Choose</option>{(x.options ?? []).map((o) => <option key={optValue(o)} value={optValue(o)}>{optLabel(o)}</option>)}</select></div>;
        if (x.type === "multiselect") {
          const arr = (data[x.key] as string[]) ?? [];
          return <fieldset key={x.key} className="stack"><legend>{label}</legend>{(x.options ?? []).map((o) => <label key={optValue(o)} className="check"><input type="checkbox" checked={arr.includes(optValue(o))} onChange={(e) => set(x.key, e.target.checked ? [...arr, optValue(o)] : arr.filter((v) => v !== optValue(o)))} /> {optLabel(o)}</label>)}</fieldset>;
        }
        if (x.type === "textarea" || x.type === "address") return <div key={x.key} className="field"><label htmlFor={id}>{label}</label><textarea id={id} className="input" rows={3} required={x.required} value={(data[x.key] as string) ?? ""} onChange={(e) => set(x.key, e.target.value)} /></div>;
        if (x.type === "file") return <div key={x.key} className="field"><label htmlFor={id}>{label}</label>
          <input id={id} type="file" accept="application/pdf,image/png,image/jpeg" required={x.required && !data[x.key]} onChange={async (e) => {
            const file = e.target.files?.[0]; if (!file) return; setErr(null);
            const fd = new FormData(); fd.append("file", file);
            try { const r = await apiUpload<{ file_id: string }>("/studio/forms/uploads", fd); set(x.key, r.file_id); } catch (y) { setErr(y); set(x.key, undefined); }
          }} />{data[x.key] ? <span className="meta">Uploaded and checked.</span> : <span className="meta">PDF, PNG or JPEG, up to 5 MB.</span>}</div>;
        if (x.type === "repeatable_group" || x.type === "lookup") return null;
        const type = x.type === "numeric" ? "number" : x.type === "date" ? "date" : x.type === "email" ? "email" : x.type === "phone" ? "tel" : "text";
        return <div key={x.key} className="field"><label htmlFor={id}>{label}</label><input id={id} className="input" type={type} required={x.required} value={(data[x.key] as string) ?? ""} onChange={(e) => set(x.key, x.type === "numeric" ? (e.target.value === "" ? undefined : Number(e.target.value)) : e.target.value)} /></div>;
      })}
      {err ? <ApiErrorView error={err} /> : null}
      <div className="btn-row"><button type="submit" className="btn btn-primary btn-sm">Send answers</button></div>
    </form>
  );
}

type Summary = { responses: number; fields: { key: string; label: string; counts: Record<string, number> }[] };

/** Staff: response count and a tally for each choice question. */
export function FormSummary({ formId }: { formId: string }) {
  const s = useApi<Summary>(`/studio/forms/${formId}/summary`);
  if (s.loading) return <LoadingState />;
  if (s.error) return <ApiErrorView error={s.error} onRetry={s.reload} />;
  const d = s.data!;
  return (
    <div className="stack">
      <p className="meta">{d.responses} response{d.responses === 1 ? "" : "s"}.</p>
      {d.fields.map((x) => {
        const total = Object.values(x.counts).reduce((a, b) => a + b, 0) || 1;
        return (
          <div key={x.key} className="stack">
            <strong>{x.label}</strong>
            {!Object.keys(x.counts).length ? <span className="meta">No answers yet.</span> : Object.entries(x.counts).sort((a, b) => b[1] - a[1]).map(([k, n]) => (
              <div key={k}><span>{k} · {n} ({Math.round((n * 100) / total)}%)</span>
                <div className="progress" role="img" aria-label={`${k}: ${n} of ${total}`}><span style={{ width: `${(n * 100) / total}%` }} /></div></div>))}
          </div>
        );
      })}
    </div>
  );
}
