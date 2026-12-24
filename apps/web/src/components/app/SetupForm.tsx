"use client";

import { useState, type FormEvent } from "react";
import { Field } from "@/design/components";
import { ApiErrorView } from "@/design/states";
import { api } from "@/lib/api";
import { fieldErrors } from "@/lib/useApi";

/** One input in a setup form. `money` is typed in rupees and sent as integer paise. */
export type SetupField = {
  name: string;
  label: string;
  kind?: "text" | "number" | "date" | "time" | "money" | "select" | "checkbox" | "list";
  required?: boolean;
  options?: { value: string; label: string }[];
  hint?: string;
  placeholder?: string;
  defaultValue?: string | number | boolean;
  /** Upper-case the value as the user types (codes). */
  upper?: boolean;
};

/** Rows of a repeated group (fee lines, bus stops, salary components). */
export type RowGroup = { name: string; label: string; addLabel: string; fields: SetupField[]; min?: number };

type Values = Record<string, string | boolean>;

function initial(fields: SetupField[]): Values {
  const v: Values = {};
  for (const f of fields) v[f.name] = f.defaultValue !== undefined ? (typeof f.defaultValue === "boolean" ? f.defaultValue : String(f.defaultValue)) : f.kind === "checkbox" ? false : f.kind === "select" && f.required ? (f.options?.[0]?.value ?? "") : "";
  return v;
}

function convert(f: SetupField, raw: string | boolean): unknown {
  if (f.kind === "checkbox") return !!raw;
  const s = String(raw ?? "").trim();
  if (s === "") return f.required ? s : null;
  if (f.kind === "number") return Number(s);
  if (f.kind === "money") return Math.round(Number(s) * 100);
  if (f.kind === "list") return s.split(",").map((x) => x.trim()).filter(Boolean);
  return s;
}

export function toPayload(fields: SetupField[], v: Values): Record<string, unknown> {
  const out: Record<string, unknown> = {};
  for (const f of fields) {
    const c = convert(f, v[f.name]);
    if (c !== null) out[f.name] = c;
  }
  return out;
}

function Input({ f, id, value, onChange, a11y }: { f: SetupField; id: string; value: string | boolean; onChange: (v: string | boolean) => void; a11y: object }) {
  if (f.kind === "select")
    return <select {...a11y} className="select" value={String(value)} onChange={(e) => onChange(e.target.value)}>
      {!f.required && <option value="">—</option>}
      {(f.options ?? []).map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
    </select>;
  if (f.kind === "checkbox")
    return <input {...a11y} id={id} type="checkbox" checked={!!value} onChange={(e) => onChange(e.target.checked)} />;
  const type = f.kind === "number" || f.kind === "money" ? "number" : f.kind === "date" ? "date" : f.kind === "time" ? "time" : "text";
  return <input {...a11y} className="input" type={type} step={f.kind === "money" ? "0.01" : undefined} placeholder={f.placeholder}
    value={String(value)} onChange={(e) => onChange(f.upper ? e.target.value.toUpperCase() : e.target.value)} />;
}

/**
 * A small create form used by the setup guide. It posts to `endpoint` and calls `onDone` with the response.
 * Validation messages from the API are shown next to the matching field.
 */
export function SetupForm({ id, title, endpoint, fields, rows, submitLabel = "Add", extra, onDone }: {
  id: string; title: string; endpoint: string; fields: SetupField[]; rows?: RowGroup; submitLabel?: string;
  extra?: Record<string, unknown>; onDone?: (res: unknown) => void;
}) {
  const [v, setV] = useState<Values>(() => initial(fields));
  const [lines, setLines] = useState<Values[]>(() => rows ? Array.from({ length: Math.max(rows.min ?? 1, 1) }, () => initial(rows.fields)) : []);
  const [err, setErr] = useState<unknown>(null);
  const [fe, setFe] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState("");
  async function submit(e: FormEvent) {
    e.preventDefault();
    setErr(null); setFe({}); setMsg(""); setBusy(true);
    const body: Record<string, unknown> = { ...toPayload(fields, v), ...(extra ?? {}) };
    if (rows) body[rows.name] = lines.map((l) => toPayload(rows.fields, l));
    try {
      const res = await api(endpoint, { body });
      setV(initial(fields));
      if (rows) setLines(Array.from({ length: Math.max(rows.min ?? 1, 1) }, () => initial(rows.fields)));
      setMsg("Saved.");
      onDone?.(res);
    } catch (x) { setErr(x); setFe(fieldErrors(x)); } finally { setBusy(false); }
  }
  return (
    <form className="stack setup-form" onSubmit={submit} aria-labelledby={`${id}-title`} noValidate>
      <h3 className="h4" id={`${id}-title`}>{title}</h3>
      {err ? <ApiErrorView error={err} /> : null}
      {msg && <p role="status" className="small">{msg}</p>}
      <div className="form-grid">
        {fields.map((f) => (
          <Field key={f.name} id={`${id}-${f.name}`} label={f.label} required={f.required} hint={f.hint} error={fe[f.name]}>
            {(a) => <Input f={f} id={`${id}-${f.name}`} a11y={a} value={v[f.name]} onChange={(x) => setV({ ...v, [f.name]: x })} />}
          </Field>
        ))}
      </div>
      {rows && (
        <fieldset className="stack">
          <legend className="small">{rows.label}</legend>
          {lines.map((l, i) => (
            <div key={i} className="form-grid row-group">
              {rows.fields.map((f) => (
                <Field key={f.name} id={`${id}-${rows.name}-${i}-${f.name}`} label={f.label} required={f.required} error={fe[`${rows.name}.${i}.${f.name}`]}>
                  {(a) => <Input f={f} id={`${id}-${rows.name}-${i}-${f.name}`} a11y={a} value={l[f.name]}
                    onChange={(x) => setLines(lines.map((y, j) => (j === i ? { ...y, [f.name]: x } : y)))} />}
                </Field>
              ))}
              {lines.length > (rows.min ?? 0) && (
                <button type="button" className="btn btn-ghost btn-sm" onClick={() => setLines(lines.filter((_, j) => j !== i))}>Remove</button>
              )}
            </div>
          ))}
          <button type="button" className="btn btn-ghost btn-sm" onClick={() => setLines([...lines, initial(rows.fields)])}>{rows.addLabel}</button>
        </fieldset>
      )}
      <div className="btn-row"><button type="submit" className="btn btn-primary btn-sm" disabled={busy}>{busy ? "Saving…" : submitLabel}</button></div>
    </form>
  );
}
