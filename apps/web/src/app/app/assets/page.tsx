"use client";

import { type FormEvent, useState } from "react";
import { ModuleGate } from "@/components/app/ModuleGate";
import { Field, MoneyText, PageHead, StatusBadge } from "@/design/components";
import { ApiErrorView, EmptyState, LoadingState } from "@/design/states";
import { api } from "@/lib/api";
import { formatDate, formatDateTime, humanize } from "@/lib/format";
import { useSession } from "@/lib/session";
import { useApi } from "@/lib/useApi";

type Asset = { id: string; tag: string; name: string; category: string; location: string | null; custodian: string | null; serial_no: string | null; vendor: string | null;
  purchase_date: string | null; cost_minor: number; useful_life_months: number; warranty_until: string | null; under_warranty: boolean; status: string;
  disposed_on: string | null; disposal_note: string | null; disposal_pending: boolean; months_used: number; accumulated_minor: number; book_value_minor: number;
  history?: { kind: string; from: string | null; to: string | null; custodian: string | null; note: string | null; at: string }[] };

const rupeesToMinor = (v: string) => Math.round(Number(v || "0") * 100);

function Assets() {
  const { caps } = useSession();
  const can = (p: string) => !!caps?.permissions.includes(p);
  const [q, setQ] = useState("");
  const [term, setTerm] = useState("");
  const [status, setStatus] = useState("");
  const [sel, setSel] = useState<string | null>(null);
  const list = useApi<{ items: Asset[]; totals: { count: number; cost_minor: number; book_value_minor: number } }>(`/campus/assets?${new URLSearchParams({ ...(term ? { q: term } : {}), ...(status ? { status } : {}) })}`);
  return (
    <>
      <PageHead title="Asset register" crumbs={[{ href: "/app", label: "Home" }, { label: "Asset register" }]}>
        <p className="muted">Tagged equipment and furniture: where it is, who holds it and what it is worth today (straight-line depreciation). Writing an asset off needs a second person.</p>
      </PageHead>
      {list.data && (
        <div className="s360-kpis">
          <div className="s360-kpi"><div className="meta">Assets in use</div><strong>{list.data.totals.count}</strong></div>
          <div className="s360-kpi"><div className="meta">Purchase cost</div><strong><MoneyText minor={list.data.totals.cost_minor} /></strong></div>
          <div className="s360-kpi"><div className="meta">Book value today</div><strong><MoneyText minor={list.data.totals.book_value_minor} /></strong></div>
        </div>
      )}
      <div className="grid-2">
        <section className="card stack" aria-labelledby="as-list">
          <h2 id="as-list" className="h3">Assets</h2>
          <form className="filter-bar" role="search" onSubmit={(e) => { e.preventDefault(); setTerm(q.trim()); }}>
            <label htmlFor="as-q">Find</label>
            <input id="as-q" className="input" style={{ maxWidth: 260 }} placeholder="Tag, name, room or holder" value={q} onChange={(e) => setQ(e.target.value)} />
            <button type="submit" className="btn btn-primary btn-sm">Search</button>
            <label htmlFor="as-st">Status</label>
            <select id="as-st" className="select" value={status} onChange={(e) => setStatus(e.target.value)}>
              <option value="">Any</option>{["in_use", "in_store", "repair", "lost", "disposed"].map((s) => <option key={s} value={s}>{s.replace("_", " ")}</option>)}
            </select>
          </form>
          {list.loading ? <LoadingState /> : list.error ? <ApiErrorView error={list.error} onRetry={list.reload} /> : !list.data?.items.length ? <EmptyState title="No assets found" /> : (
            <div className="table-wrap" tabIndex={0}><table className="data"><caption className="sr-only">Assets</caption>
              <thead><tr><th scope="col">Tag</th><th scope="col">Name</th><th scope="col">Where</th><th scope="col">Book value</th><th scope="col">Status</th></tr></thead>
              <tbody>{list.data.items.map((a) => (
                <tr key={a.id} aria-selected={sel === a.id}>
                  <td><button type="button" className="link-button" onClick={() => setSel(a.id)}>{a.tag}</button></td>
                  <td>{a.name}<div className="meta">{a.category}</div></td>
                  <td>{a.location ?? "—"}<div className="meta">{a.custodian ?? ""}</div></td>
                  <td><MoneyText minor={a.book_value_minor} /></td>
                  <td><StatusBadge status={a.disposal_pending ? "disposal_pending" : a.status} /></td>
                </tr>))}
              </tbody>
            </table></div>
          )}
        </section>
        {sel ? <Detail key={sel} id={sel} can={can} onChanged={list.reload} onClose={() => setSel(null)} /> : can("campus.inventory.administer") ? <Register onSaved={list.reload} /> : null}
      </div>
    </>
  );
}

function Register({ onSaved }: { onSaved: () => void }) {
  const [f, setF] = useState({ tag: "", name: "", category: "", location: "", custodian: "", serial_no: "", vendor: "", purchase_date: "", cost: "", life: "60", warranty_until: "" });
  const [err, setErr] = useState<unknown>(null);
  const [msg, setMsg] = useState("");
  async function save(e: FormEvent) {
    e.preventDefault(); setErr(null); setMsg("");
    try {
      const a = await api<Asset>("/campus/assets", { body: { tag: f.tag, name: f.name, category: f.category, location: f.location || null, custodian: f.custodian || null,
        serial_no: f.serial_no || null, vendor: f.vendor || null, purchase_date: f.purchase_date || null, cost_minor: rupeesToMinor(f.cost),
        useful_life_months: Number(f.life), warranty_until: f.warranty_until || null } });
      setMsg(`Registered ${a.tag}.`); setF({ ...f, tag: "", name: "", serial_no: "" }); onSaved();
    } catch (x) { setErr(x); }
  }
  const set = (k: keyof typeof f) => (e: { target: { value: string } }) => setF({ ...f, [k]: e.target.value });
  return (
    <form className="card stack" aria-labelledby="as-new" onSubmit={save}>
      <h2 id="as-new" className="h3">Register an asset</h2>
      <div className="form-grid">
        <Field id="as-tag" label="Asset tag" required hint="Letters, numbers, - / _">{(a) => <input {...a} className="input" value={f.tag} onChange={set("tag")} />}</Field>
        <Field id="as-name" label="Name" required>{(a) => <input {...a} className="input" value={f.name} onChange={set("name")} />}</Field>
        <Field id="as-cat" label="Category" required hint="For example Furniture, IT, Lab equipment">{(a) => <input {...a} className="input" value={f.category} onChange={set("category")} />}</Field>
        <Field id="as-loc" label="Room or location">{(a) => <input {...a} className="input" value={f.location} onChange={set("location")} />}</Field>
        <Field id="as-cus" label="Held by">{(a) => <input {...a} className="input" value={f.custodian} onChange={set("custodian")} />}</Field>
        <Field id="as-ser" label="Serial number">{(a) => <input {...a} className="input" value={f.serial_no} onChange={set("serial_no")} />}</Field>
        <Field id="as-ven" label="Supplier">{(a) => <input {...a} className="input" value={f.vendor} onChange={set("vendor")} />}</Field>
        <Field id="as-pd" label="Bought on">{(a) => <input {...a} className="input" type="date" value={f.purchase_date} onChange={set("purchase_date")} />}</Field>
        <Field id="as-cost" label="Cost (₹)">{(a) => <input {...a} className="input" type="number" min={0} step="0.01" value={f.cost} onChange={set("cost")} />}</Field>
        <Field id="as-life" label="Useful life (months)">{(a) => <input {...a} className="input" type="number" min={1} max={600} value={f.life} onChange={set("life")} />}</Field>
        <Field id="as-war" label="Warranty until">{(a) => <input {...a} className="input" type="date" value={f.warranty_until} onChange={set("warranty_until")} />}</Field>
      </div>
      {err ? <ApiErrorView error={err} /> : null}
      {msg && <p role="status" className="next-step">{msg}</p>}
      <div className="btn-row"><button type="submit" className="btn btn-primary" disabled={f.tag.length < 2 || f.name.length < 2 || f.category.length < 2}>Register</button></div>
    </form>
  );
}

function Detail({ id, can, onChanged, onClose }: { id: string; can: (p: string) => boolean; onChanged: () => void; onClose: () => void }) {
  const a = useApi<Asset>(`/campus/assets/${id}`);
  const [mv, setMv] = useState({ kind: "moved", to_location: "", custodian: "", note: "" });
  const [reason, setReason] = useState("");
  const [err, setErr] = useState<unknown>(null);
  async function run(path: string, body: unknown) {
    setErr(null);
    try { await api(`/campus/assets/${id}/${path}`, { body }); a.reload(); onChanged(); } catch (x) { setErr(x); }
  }
  if (a.loading) return <LoadingState />;
  if (a.error) return <ApiErrorView error={a.error} onRetry={a.reload} />;
  const x = a.data!;
  return (
    <section className="card stack" aria-labelledby="as-det">
      <div className="btn-row" style={{ justifyContent: "space-between" }}><h2 id="as-det" className="h3">{x.tag} · {x.name}</h2><button type="button" className="btn btn-ghost btn-sm" onClick={onClose}>Close</button></div>
      <dl className="dl">
        <dt>Status</dt><dd><StatusBadge status={x.status} /></dd>
        <dt>Where</dt><dd>{x.location ?? "—"}{x.custodian ? ` · held by ${x.custodian}` : ""}</dd>
        {x.serial_no && <><dt>Serial</dt><dd>{x.serial_no}</dd></>}
        <dt>Bought</dt><dd>{x.purchase_date ? formatDate(`${x.purchase_date}T00:00:00`) : "—"}{x.vendor ? ` from ${x.vendor}` : ""}</dd>
        <dt>Cost</dt><dd><MoneyText minor={x.cost_minor} /></dd>
        <dt>Depreciation</dt><dd><MoneyText minor={x.accumulated_minor} /> over {x.months_used} of {x.useful_life_months} months</dd>
        <dt>Book value</dt><dd><strong><MoneyText minor={x.book_value_minor} /></strong></dd>
        {x.warranty_until && <><dt>Warranty</dt><dd>{x.under_warranty ? "Until" : "Ended"} {formatDate(`${x.warranty_until}T00:00:00`)}</dd></>}
        {x.disposal_note && <><dt>{x.status === "disposed" ? "Written off" : "Write-off requested"}</dt><dd>{x.disposal_note}</dd></>}
      </dl>
      {err ? <ApiErrorView error={err} /> : null}
      {x.status !== "disposed" && can("campus.inventory.operate") && (
        <form className="stack setup-form" onSubmit={(e) => { e.preventDefault(); run("movements", { kind: mv.kind, to_location: mv.to_location || null, custodian: mv.custodian || null, note: mv.note || null }); setMv({ ...mv, to_location: "", custodian: "", note: "" }); }}>
          <h3 className="h4">Record a change</h3>
          <div className="form-grid">
            <Field id="mv-k" label="What happened">{(p) => (
              <select {...p} className="select" value={mv.kind} onChange={(e) => setMv({ ...mv, kind: e.target.value })}>
                <option value="moved">Moved or reassigned</option><option value="repair">Sent for repair</option><option value="returned">Returned to store</option><option value="lost">Reported lost</option><option value="verified">Checked in stock audit</option>
              </select>)}</Field>
            <Field id="mv-to" label="New location">{(p) => <input {...p} className="input" value={mv.to_location} onChange={(e) => setMv({ ...mv, to_location: e.target.value })} />}</Field>
            <Field id="mv-cu" label="New holder">{(p) => <input {...p} className="input" value={mv.custodian} onChange={(e) => setMv({ ...mv, custodian: e.target.value })} />}</Field>
            <Field id="mv-no" label="Note">{(p) => <input {...p} className="input" value={mv.note} onChange={(e) => setMv({ ...mv, note: e.target.value })} />}</Field>
          </div>
          <div className="btn-row"><button type="submit" className="btn btn-ghost btn-sm">Save</button></div>
        </form>
      )}
      {x.status !== "disposed" && (
        <div className="stack setup-form">
          <h3 className="h4">Write off</h3>
          {!x.disposal_pending ? can("campus.inventory.operate") && (
            <>
              <label htmlFor="dp-r">Reason</label>
              <input id="dp-r" className="input" value={reason} onChange={(e) => setReason(e.target.value)} placeholder="For example: damaged beyond repair" />
              <div className="btn-row"><button type="button" className="btn btn-ghost btn-sm" disabled={reason.trim().length < 5} onClick={() => run("dispose-request", { reason })}>Ask to write off</button></div>
            </>
          ) : can("campus.inventory.approve") ? (
            <div className="btn-row">
              <button type="button" className="btn btn-danger btn-sm" onClick={() => run("dispose", { approve: true })}>Confirm write-off</button>
              <button type="button" className="btn btn-ghost btn-sm" onClick={() => run("dispose", { approve: false })}>Reject request</button>
            </div>
          ) : <p className="meta">Waiting for a second person to confirm.</p>}
        </div>
      )}
      <h3 className="h4">History</h3>
      <ul className="item-list">{(x.history ?? []).map((h, i) => (
        <li key={i}><div><strong>{humanize(h.kind)}</strong> <span className="meta">· {formatDateTime(h.at)}</span><div className="meta">{[h.from && h.to && h.from !== h.to ? `${h.from} → ${h.to}` : h.to, h.custodian, h.note].filter(Boolean).join(" · ")}</div></div></li>))}
      </ul>
    </section>
  );
}

export default function Page() {
  return <ModuleGate slug="assets"><Assets /></ModuleGate>;
}
