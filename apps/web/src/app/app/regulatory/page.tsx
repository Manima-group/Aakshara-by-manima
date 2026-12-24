"use client";

import { type FormEvent, useState } from "react";
import { ModuleGate } from "@/components/app/ModuleGate";
import { Field, PageHead, StatusBadge } from "@/design/components";
import { ApiErrorView, EmptyState, LoadingState } from "@/design/states";
import { api } from "@/lib/api";
import { formatDateTime } from "@/lib/format";
import { useSession } from "@/lib/session";
import { useApi } from "@/lib/useApi";

type Map = { field: string; source: string; required?: boolean };
type Template = { id: string; scheme: string; version_no: number; mapping: Map[]; created_at: string };
type Export = { id: string; scheme: string | null; template_version: number | null; rows: number; missing: number; status: string; created_at: string };
type Gen = { id: string; rows: number; missing: { admission_no: string; field: string }[] };

const SCHEMES = ["UDISE", "APAAR", "AISHE"];

function Regulatory() {
  const { caps } = useSession();
  const can = (p: string) => !!caps?.permissions.includes(p);
  const tpls = useApi<Template[]>("/regulatory/templates");
  const exps = useApi<Export[]>(can("regulatory.export.read") ? "/regulatory/exports" : null);
  const [err, setErr] = useState<unknown>(null);
  const [gen, setGen] = useState<Gen | null>(null);
  async function generate(t: Template) {
    setErr(null); setGen(null);
    try { setGen(await api<Gen>("/regulatory/exports", { body: { template_id: t.id } })); exps.reload(); } catch (x) { setErr(x); }
  }
  async function download(e: Export) {
    setErr(null);
    try { const r = await api<{ url: string }>(`/regulatory/exports/${e.id}/download`); window.open(r.url, "_blank", "noopener"); } catch (x) { setErr(x); }
  }
  const latest = SCHEMES.map((s) => tpls.data?.find((t) => t.scheme === s)).filter(Boolean) as Template[];
  return (
    <>
      <PageHead title="Government returns" crumbs={[{ href: "/app", label: "Home" }, { label: "Government returns" }]}>
        <p className="muted">Prepare UDISE+, APAAR and AISHE files from your student records. Aakshara makes the file; your office checks it and uploads it on the government portal. Nothing is sent automatically.</p>
      </PageHead>
      {err ? <ApiErrorView error={err} /> : null}
      {gen && (
        <section className="card next-step" role="status">
          <p><strong>File ready with {gen.rows} rows.</strong> {gen.missing.length ? `${gen.missing.length} required values are missing; fix them in the student records and generate again.` : "No required values are missing."}</p>
          {gen.missing.length > 0 && <ul>{gen.missing.slice(0, 10).map((m, i) => <li key={i}>{m.admission_no}: {m.field}</li>)}{gen.missing.length > 10 && <li>and {gen.missing.length - 10} more</li>}</ul>}
        </section>
      )}
      <div className="grid-2">
        <section className="card stack" aria-labelledby="rg-t">
          <h2 id="rg-t" className="h3">Templates</h2>
          {tpls.loading ? <LoadingState /> : tpls.error ? <ApiErrorView error={tpls.error} onRetry={tpls.reload} /> : !latest.length ? <EmptyState title="No templates yet">Set up the columns for each return below.</EmptyState> : (
            <ul className="item-list">{latest.map((t) => (
              <li key={t.id}><strong>{t.scheme}</strong> <span className="meta">version {t.version_no} · {t.mapping.length} columns</span>
                {can("regulatory.export.generate") && <div className="btn-row"><button type="button" className="btn btn-primary btn-sm" onClick={() => generate(t)}>Generate file</button></div>}</li>))}
            </ul>
          )}
          {can("regulatory.template.administer") && <NewTemplate onDone={tpls.reload} />}
        </section>
        <section className="card" aria-labelledby="rg-e">
          <h2 id="rg-e" className="h3">Files generated</h2>
          {!exps.data ? (exps.error ? <ApiErrorView error={exps.error} /> : exps.loading ? <LoadingState /> : null) : !exps.data.length ? <p className="meta">No files yet.</p> : (
            <div className="table-wrap" tabIndex={0}><table className="data"><caption className="sr-only">Generated files</caption>
              <thead><tr><th scope="col">Return</th><th scope="col">When</th><th scope="col" className="num">Rows</th><th scope="col" className="num">Missing</th><th scope="col">Status</th><th scope="col"><span className="sr-only">Action</span></th></tr></thead>
              <tbody>{exps.data.map((e) => <tr key={e.id}><td>{e.scheme} v{e.template_version}</td><td>{formatDateTime(e.created_at)}</td><td className="num">{e.rows}</td><td className="num">{e.missing}</td><td><StatusBadge status={e.status} /></td>
                <td>{can("regulatory.export.generate") && <button type="button" className="btn btn-ghost btn-sm" onClick={() => download(e)}>Download</button>}</td></tr>)}</tbody>
            </table></div>
          )}
        </section>
      </div>
    </>
  );
}

function NewTemplate({ onDone }: { onDone: () => void }) {
  const sources = useApi<string[]>("/regulatory/sources");
  const [scheme, setScheme] = useState("UDISE");
  const [rows, setRows] = useState<Map[]>([{ field: "", source: "", required: true }]);
  const [err, setErr] = useState<unknown>(null);
  const [msg, setMsg] = useState("");
  async function save(e: FormEvent) {
    e.preventDefault(); setErr(null); setMsg("");
    try { const r = await api<{ version_no: number }>("/regulatory/templates", { body: { scheme, mapping: rows.filter((r) => r.field.trim() && r.source) } }); setMsg(`${scheme} template saved as version ${r.version_no}.`); onDone(); } catch (x) { setErr(x); }
  }
  const upd = (i: number, p: Partial<Map>) => setRows(rows.map((r, j) => (j === i ? { ...r, ...p } : r)));
  return (
    <form className="stack" aria-labelledby="rg-n" onSubmit={save}>
      <h3 id="rg-n" className="h4">New template version</h3>
      <Field id="rg-scheme" label="Return" required>{(a) => <select {...a} className="select" value={scheme} onChange={(e) => setScheme(e.target.value)}>{SCHEMES.map((s) => <option key={s} value={s}>{s}</option>)}</select>}</Field>
      {rows.map((r, i) => (
        <fieldset key={i} className="row-group"><legend>Column {i + 1}</legend>
          <div className="form-grid">
            <Field id={`rg-f-${i}`} label="Column name" required>{(a) => <input {...a} className="input" maxLength={80} value={r.field} onChange={(e) => upd(i, { field: e.target.value })} />}</Field>
            <Field id={`rg-s-${i}`} label="Comes from" required>{(a) => <select {...a} className="select" value={r.source} onChange={(e) => upd(i, { source: e.target.value })}><option value="">Choose</option>{(sources.data ?? []).map((s) => <option key={s} value={s}>{s}</option>)}</select>}</Field>
          </div>
          <label className="check"><input type="checkbox" checked={!!r.required} onChange={(e) => upd(i, { required: e.target.checked })} /> Required</label>
          {rows.length > 1 && <button type="button" className="btn btn-ghost btn-sm" onClick={() => setRows(rows.filter((_, j) => j !== i))}>Remove column</button>}
        </fieldset>
      ))}
      <div className="btn-row"><button type="button" className="btn btn-ghost btn-sm" onClick={() => setRows([...rows, { field: "", source: "", required: false }])}>Add column</button>
        <button type="submit" className="btn btn-primary btn-sm" disabled={!rows.some((r) => r.field.trim() && r.source)}>Save template</button></div>
      {err ? <ApiErrorView error={err} /> : null}
      {msg && <p role="status">{msg}</p>}
    </form>
  );
}

export default function Page() {
  return <ModuleGate slug="regulatory"><Regulatory /></ModuleGate>;
}
