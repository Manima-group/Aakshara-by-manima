"use client";

import { useState } from "react";
import { ModuleGate } from "@/components/app/ModuleGate";
import { Field, PageHead, StatusBadge } from "@/design/components";
import { ApiErrorView, EmptyState, LoadingState } from "@/design/states";
import { api } from "@/lib/api";
import { formatDateTime, humanize } from "@/lib/format";
import { useSession } from "@/lib/session";
import { useApi } from "@/lib/useApi";

type Block = { type: string; text?: string; label?: string; path?: string; paths?: string[]; rows_path?: string; caption?: string };
type Schema = { page?: string; theme?: Record<string, string>; blocks: Block[] };
type Version = { id: string; version_no: number; status: string; schema: Schema; author?: string | null; approver?: string | null; authored_by_me?: boolean; created_at: string | null; published_at: string | null };
type Template = { id: string; doc_type: string; doc_type_label: string; name: string; page_size: string; live_version: number | null; versions: Version[] };
type Vocab = { doc_types: { code: string; label: string }[]; page_sizes: string[]; block_types: string[]; field_paths: string[] };

const BLOCK_LABEL: Record<string, string> = {
  heading: "Heading", text: "Fixed text", field: "One labelled field", fields: "Row of fields", table: "Fee lines table",
  total: "Total amount", words: "Amount in words", qr: "Verification QR code", signature: "Signature line", line: "Divider line", spacer: "Blank space",
};
const pathLabel = (p: string) => humanize(p.replace(".", " "));

function describe(b: Block): string {
  if (b.text) return `“${b.text}”`;
  if (b.path) return `${b.label ? `${b.label}: ` : ""}${pathLabel(b.path)}`;
  if (b.paths) return b.paths.map(pathLabel).join(", ");
  if (b.label) return b.label;
  if (b.caption) return b.caption;
  return "";
}

function Studio() {
  const { caps } = useSession();
  const can = (p: string) => !!caps?.permissions.includes(p);
  const list = useApi<Template[]>("/documents/templates");
  const vocab = useApi<Vocab>("/documents/template-vocabulary");
  const [sel, setSel] = useState<string | null>(null);
  const [adding, setAdding] = useState(false);
  const t = list.data?.find((x) => x.id === sel) ?? null;
  return (
    <>
      <PageHead title="Document Studio" crumbs={[{ href: "/app", label: "Home" }, { label: "Document Studio" }]}
        actions={can("documents.template.author") && !adding ? <button type="button" className="btn btn-primary btn-sm" onClick={() => setAdding(true)}>New template</button> : undefined}>
        <p className="muted">Design how receipts, certificates and other documents look. A change becomes a draft; someone other than its author approves it, and only then can it be published. Documents already issued keep the design they were issued with.</p>
      </PageHead>
      {adding && vocab.data && <NewTemplate vocab={vocab.data} onDone={(id) => { setAdding(false); setSel(id); list.reload(); }} onCancel={() => setAdding(false)} />}
      <div className="card">
        {list.loading ? <LoadingState /> : list.error ? <ApiErrorView error={list.error} onRetry={list.reload} /> : !list.data?.length ? <EmptyState title="No templates yet" /> : (
          <div className="table-wrap" tabIndex={0}><table className="data"><caption className="sr-only">Templates</caption>
            <thead><tr><th scope="col">Template</th><th scope="col">Document</th><th scope="col">Page</th><th scope="col">In use</th><th scope="col">Waiting</th></tr></thead>
            <tbody>{list.data.map((x) => {
              const pending = x.versions.filter((v) => v.status === "draft" || v.status === "approved");
              return (
                <tr key={x.id}>
                  <td><button type="button" className="linklike" aria-expanded={sel === x.id} onClick={() => setSel(sel === x.id ? null : x.id)}>{x.name}</button></td>
                  <td>{x.doc_type_label}</td><td>{x.page_size}</td>
                  <td>{x.live_version ? `Version ${x.live_version}` : <span className="meta">Not published</span>}</td>
                  <td>{pending.length ? pending.map((v) => <StatusBadge key={v.id} status={v.status} />) : "—"}</td>
                </tr>);
            })}</tbody>
          </table></div>
        )}
      </div>
      {t && vocab.data && <TemplateDetail key={t.id} t={t} vocab={vocab.data} onChange={list.reload} />}
    </>
  );
}

function NewTemplate({ vocab, onDone, onCancel }: { vocab: Vocab; onDone: (id: string) => void; onCancel: () => void }) {
  const [f, setF] = useState({ name: "", doc_type: "bonafide", page_size: "A4" });
  const [err, setErr] = useState<unknown>(null);
  async function submit(e: React.FormEvent) {
    e.preventDefault(); setErr(null);
    const schema: Schema = { page: f.page_size, blocks: [{ type: "heading", path: "institution.name" }, { type: "heading", path: "document.title" }, { type: "fields", paths: ["document.number", "document.date"] }, { type: "qr", caption: "Scan to verify" }, { type: "signature", label: "Authorised signatory" }] };
    try { const v = await api<Version & { template_id: string }>("/documents/templates", { body: { ...f, schema } }); onDone(v.template_id); } catch (x) { setErr(x); }
  }
  return (
    <form className="card stack" onSubmit={submit} aria-labelledby="nt-h">
      <h2 id="nt-h" style={{ fontSize: 16 }}>New template</h2>
      <p className="meta">It starts with a heading, number and date, a QR code and a signature line. Add or change parts after creating it.</p>
      <div className="grid-2">
        <Field id="nt-name" label="Template name" required>{(a) => <input {...a} className="input" minLength={2} maxLength={120} value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} />}</Field>
        <Field id="nt-type" label="Document">{(a) => <select {...a} className="input" value={f.doc_type} onChange={(e) => setF({ ...f, doc_type: e.target.value })}>{vocab.doc_types.map((d) => <option key={d.code} value={d.code}>{d.label}</option>)}</select>}</Field>
        <Field id="nt-page" label="Paper size">{(a) => <select {...a} className="input" value={f.page_size} onChange={(e) => setF({ ...f, page_size: e.target.value })}>{vocab.page_sizes.map((p) => <option key={p} value={p}>{p}</option>)}</select>}</Field>
      </div>
      {err ? <ApiErrorView error={err} /> : null}
      <div className="btn-row"><button type="submit" className="btn btn-primary btn-sm">Create draft</button><button type="button" className="btn btn-ghost btn-sm" onClick={onCancel}>Cancel</button></div>
    </form>
  );
}

function TemplateDetail({ t, vocab, onChange }: { t: Template; vocab: Vocab; onChange: () => void }) {
  const { caps } = useSession();
  const can = (p: string) => !!caps?.permissions.includes(p);
  const [msg, setMsg] = useState<string | null>(null);
  const [err, setErr] = useState<unknown>(null);
  const [editing, setEditing] = useState(false);
  const latest = t.versions[t.versions.length - 1];
  const act = async (path: string, done: string) => { setErr(null); setMsg(null); try { await api(path, { body: {} }); setMsg(done); onChange(); } catch (x) { setErr(x); } };
  return (
    <section className="card stack" aria-labelledby="td-h">
      <div className="filter-bar"><h2 id="td-h" style={{ fontSize: 18, margin: 0, flex: 1 }}>{t.name}</h2>
        {can("documents.template.author") && !editing && <button type="button" className="btn btn-ghost btn-sm" onClick={() => setEditing(true)}>Edit design</button>}</div>
      {msg && <p role="status" className="card next-step">{msg}</p>}
      {err ? <ApiErrorView error={err} /> : null}
      {editing && <BlockEditor t={t} base={latest.schema} vocab={vocab} onDone={(m) => { setEditing(false); setMsg(m); onChange(); }} onCancel={() => setEditing(false)} />}
      <h3 style={{ fontSize: 15, margin: 0 }}>Versions</h3>
      <ul className="item-list">{[...t.versions].reverse().map((v) => (
        <li key={v.id}>
          <div style={{ flex: 1, minWidth: 240 }}><strong>Version {v.version_no}</strong> <StatusBadge status={v.status} />
            <div className="meta">{v.author ? `By ${v.author}` : ""}{v.created_at ? ` · ${formatDateTime(v.created_at)}` : ""}{v.approver ? ` · approved by ${v.approver}` : ""}{v.published_at ? ` · published ${formatDateTime(v.published_at)}` : ""}</div>
            <div className="meta">{v.schema.blocks.length} parts · {v.schema.page ?? t.page_size}</div></div>
          <a className="btn btn-ghost btn-sm" href={`/api/v1/documents/template-versions/${v.id}/preview`} target="_blank" rel="noopener">Preview PDF<span className="sr-only"> of version {v.version_no}</span></a>
          {v.status === "draft" && can("documents.template.approve") && (v.authored_by_me
            ? <span className="meta">Needs another person to approve</span>
            : <button type="button" className="btn btn-primary btn-sm" onClick={() => act(`/documents/template-versions/${v.id}/approve`, `Version ${v.version_no} approved. Publish it to start using it.`)}>Approve</button>)}
          {v.status === "approved" && can("documents.template.publish") && <button type="button" className="btn btn-primary btn-sm" onClick={() => act(`/documents/template-versions/${v.id}/publish`, `Version ${v.version_no} is now used for new documents.`)}>Publish</button>}
          {(v.status === "draft" || v.status === "approved") && can("documents.template.publish") && <button type="button" className="btn btn-ghost btn-sm" onClick={() => act(`/documents/template-versions/${v.id}/retire`, `Version ${v.version_no} set aside.`)}>Discard</button>}
        </li>))}
      </ul>
    </section>
  );
}

function BlockEditor({ t, base, vocab, onDone, onCancel }: { t: Template; base: Schema; vocab: Vocab; onDone: (m: string) => void; onCancel: () => void }) {
  const [blocks, setBlocks] = useState<Block[]>(base.blocks);
  const [colour, setColour] = useState(base.theme?.primary ?? "#1E3A8A");
  const [nb, setNb] = useState<{ type: string; text: string; label: string; path: string; paths: string[] }>({ type: "text", text: "", label: "", path: vocab.field_paths[0], paths: [] });
  const [err, setErr] = useState<unknown>(null);
  const move = (i: number, d: number) => { const b = [...blocks]; const j = i + d; if (j < 0 || j >= b.length) return; [b[i], b[j]] = [b[j], b[i]]; setBlocks(b); };
  function addBlock(e: React.FormEvent) {
    e.preventDefault();
    const b: Block = { type: nb.type };
    if (nb.type === "text") b.text = nb.text;
    if (nb.type === "heading") { if (nb.text) b.text = nb.text; else b.path = nb.path; }
    if (nb.type === "field") { b.path = nb.path; if (nb.label) b.label = nb.label; }
    if (nb.type === "fields") b.paths = nb.paths.length ? nb.paths : [nb.path];
    if (nb.type === "table") b.rows_path = "lines";
    if (["total", "signature"].includes(nb.type) && nb.label) b.label = nb.label;
    if (nb.type === "qr" && nb.label) b.caption = nb.label;
    setBlocks([...blocks, b]); setNb({ ...nb, text: "", label: "", paths: [] });
  }
  async function save() {
    setErr(null);
    try {
      const v = await api<Version>(`/documents/templates/${t.id}/versions`, { body: { schema: { page: base.page ?? t.page_size, theme: { ...(base.theme ?? {}), primary: colour }, blocks } } });
      onDone(`Saved as draft version ${v.version_no}. Preview it, then ask someone else to approve it.`);
    } catch (x) { setErr(x); }
  }
  const needsText = nb.type === "text" || nb.type === "heading";
  const needsPath = nb.type === "field" || (nb.type === "heading" && !nb.text);
  const needsLabel = ["field", "total", "signature", "qr"].includes(nb.type);
  return (
    <div className="card stack" aria-labelledby="be-h">
      <h3 id="be-h" style={{ fontSize: 15, margin: 0 }}>Edit design (saves as a new draft)</h3>
      <ol className="item-list" aria-label="Parts, top to bottom">{blocks.map((b, i) => (
        <li key={i}><span style={{ flex: 1 }}><strong>{BLOCK_LABEL[b.type] ?? humanize(b.type)}</strong> <span className="meta">{describe(b)}</span></span>
          <button type="button" className="btn btn-ghost btn-sm" disabled={i === 0} onClick={() => move(i, -1)} aria-label={`Move part ${i + 1} up`}>↑</button>
          <button type="button" className="btn btn-ghost btn-sm" disabled={i === blocks.length - 1} onClick={() => move(i, 1)} aria-label={`Move part ${i + 1} down`}>↓</button>
          <button type="button" className="btn btn-ghost btn-sm" onClick={() => setBlocks(blocks.filter((_, j) => j !== i))} aria-label={`Remove part ${i + 1}`}>Remove</button></li>))}
      </ol>
      <form className="stack" onSubmit={addBlock} aria-label="Add a part">
        <div className="grid-2">
          <Field id="nb-type" label="Add a part">{(a) => <select {...a} className="input" value={nb.type} onChange={(e) => setNb({ ...nb, type: e.target.value })}>{vocab.block_types.map((x) => <option key={x} value={x}>{BLOCK_LABEL[x] ?? humanize(x)}</option>)}</select>}</Field>
          {needsText && <Field id="nb-text" label={nb.type === "heading" ? "Heading text (leave empty to use a field)" : "Text"} required={nb.type === "text"} hint="Plain words only, up to 300 characters.">{(a) => <input {...a} className="input" maxLength={300} value={nb.text} onChange={(e) => setNb({ ...nb, text: e.target.value })} />}</Field>}
          {needsPath && <Field id="nb-path" label="Field">{(a) => <select {...a} className="input" value={nb.path} onChange={(e) => setNb({ ...nb, path: e.target.value })}>{vocab.field_paths.map((p) => <option key={p} value={p}>{pathLabel(p)}</option>)}</select>}</Field>}
          {needsLabel && <Field id="nb-label" label={nb.type === "qr" ? "Caption" : "Label"}>{(a) => <input {...a} className="input" maxLength={300} value={nb.label} onChange={(e) => setNb({ ...nb, label: e.target.value })} />}</Field>}
        </div>
        {nb.type === "fields" && (
          <fieldset className="stack"><legend>Fields in this row</legend>
            <div className="radio-row" style={{ flexWrap: "wrap" }}>{vocab.field_paths.map((p) => (
              <label key={p}><input type="checkbox" checked={nb.paths.includes(p)} onChange={(e) => setNb({ ...nb, paths: e.target.checked ? [...nb.paths, p] : nb.paths.filter((x) => x !== p) })} /> {pathLabel(p)}</label>))}
            </div>
          </fieldset>
        )}
        <div><button type="submit" className="btn btn-ghost btn-sm">Add part</button></div>
      </form>
      <Field id="be-colour" label="Accent colour">{(a) => <input {...a} type="color" value={colour} onChange={(e) => setColour(e.target.value.toUpperCase())} />}</Field>
      {err ? <ApiErrorView error={err} /> : null}
      <div className="btn-row"><button type="button" className="btn btn-primary btn-sm" disabled={!blocks.length} onClick={save}>Save as draft</button><button type="button" className="btn btn-ghost btn-sm" onClick={onCancel}>Cancel</button></div>
    </div>
  );
}

export default function Page() {
  return <ModuleGate slug="documents"><Studio /></ModuleGate>;
}
