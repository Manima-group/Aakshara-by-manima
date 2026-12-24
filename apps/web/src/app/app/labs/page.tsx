"use client";

import { type FormEvent, useState } from "react";
import { ModuleGate } from "@/components/app/ModuleGate";
import { StudentFinder } from "@/components/app/StudentFinder";
import { Field, PageHead, StatusBadge, Tabs } from "@/design/components";
import { ApiErrorView, EmptyState, LoadingState } from "@/design/states";
import { api } from "@/lib/api";
import { formatDate, formatDateTime, humanize } from "@/lib/format";
import { useApi } from "@/lib/useApi";

type Lab = { id: string; name: string; kind: string; room: string | null; capacity: number; in_charge: string | null; safety_note: string | null; active: boolean; low_stock: number };
type Item = { id: string; name: string; kind: string; unit: string; quantity: number; min_level: number; hazard: string | null; asset_tag: string | null; low: boolean; version: number };
type Booking = { id: string; section: string | null; on_date: string; start_period: number; end_period: number; purpose: string; status: string; cancel_reason: string | null; mine: boolean };
type Move = { id: string; item: string; unit: string; kind: string; delta: number; balance: number; note: string | null; student: string | null; admission_no: string | null; at: string };

const KINDS = ["physics", "chemistry", "biology", "computer", "language", "robotics", "other"];
const periods = (b: { start_period: number; end_period: number }) => b.start_period === b.end_period ? `Period ${b.start_period}` : `Periods ${b.start_period}–${b.end_period}`;

function Labs() {
  const list = useApi<{ items: Lab[]; can_administer: boolean; can_operate: boolean }>("/campus/labs");
  const [sel, setSel] = useState<string | null>(null);
  const [adding, setAdding] = useState(false);
  const labs = list.data?.items ?? [];
  const current = sel ?? labs[0]?.id ?? null;
  return (
    <>
      <PageHead title="Labs" crumbs={[{ href: "/app", label: "Home" }, { label: "Labs" }]}>
        <p className="muted">Book a lab for your class, record what a practical used and report breakage. Lab staff add equipment, restock and record stock counts. Stock never goes below zero.</p>
      </PageHead>
      {list.loading ? <LoadingState /> : list.error ? <ApiErrorView error={list.error} onRetry={list.reload} /> : (
        <>
          <div className="btn-row">
            {labs.map((l) => (
              <button key={l.id} type="button" className={`btn btn-sm ${current === l.id ? "btn-primary" : "btn-ghost"}`} aria-pressed={current === l.id} onClick={() => { setSel(l.id); setAdding(false); }}>
                {l.name}{l.low_stock ? ` · ${l.low_stock} low` : ""}
              </button>
            ))}
            {list.data?.can_administer && <button type="button" className="btn btn-ghost btn-sm" onClick={() => setAdding(true)}>Add a lab</button>}
          </div>
          {adding ? <NewLab onSaved={(id) => { setAdding(false); setSel(id); list.reload(); }} onCancel={() => setAdding(false)} />
            : !current ? <EmptyState title="No labs yet">{list.data?.can_administer ? "Add your first lab to start." : "Lab staff have not added any labs yet."}</EmptyState>
            : <LabView key={current} lab={labs.find((l) => l.id === current)!} admin={!!list.data?.can_administer} operate={!!list.data?.can_operate} onChanged={list.reload} />}
        </>
      )}
    </>
  );
}

function NewLab({ onSaved, onCancel }: { onSaved: (id: string) => void; onCancel: () => void }) {
  const [f, setF] = useState({ name: "", kind: "chemistry", room: "", capacity: "30", in_charge: "", safety_note: "" });
  const [err, setErr] = useState<unknown>(null);
  async function save(e: FormEvent) {
    e.preventDefault(); setErr(null);
    try {
      const l = await api<Lab>("/campus/labs", { body: { name: f.name, kind: f.kind, room: f.room || null, capacity: Number(f.capacity), in_charge: f.in_charge || null, safety_note: f.safety_note || null } });
      onSaved(l.id);
    } catch (x) { setErr(x); }
  }
  const set = (k: keyof typeof f) => (e: { target: { value: string } }) => setF({ ...f, [k]: e.target.value });
  return (
    <form className="card stack" aria-labelledby="lab-new" onSubmit={save}>
      <h2 id="lab-new" className="h3">Add a lab</h2>
      <div className="form-grid">
        <Field id="lb-n" label="Name" required>{(a) => <input {...a} className="input" value={f.name} onChange={set("name")} placeholder="Chemistry Lab" />}</Field>
        <Field id="lb-k" label="Type">{(a) => <select {...a} className="select" value={f.kind} onChange={set("kind")}>{KINDS.map((k) => <option key={k} value={k}>{humanize(k)}</option>)}</select>}</Field>
        <Field id="lb-r" label="Room">{(a) => <input {...a} className="input" value={f.room} onChange={set("room")} />}</Field>
        <Field id="lb-c" label="Seats">{(a) => <input {...a} className="input" type="number" min={1} max={500} value={f.capacity} onChange={set("capacity")} />}</Field>
        <Field id="lb-i" label="In charge">{(a) => <input {...a} className="input" value={f.in_charge} onChange={set("in_charge")} />}</Field>
        <Field id="lb-s" label="Safety rules">{(a) => <input {...a} className="input" value={f.safety_note} onChange={set("safety_note")} placeholder="Goggles and aprons at all times" />}</Field>
      </div>
      {err ? <ApiErrorView error={err} /> : null}
      <div className="btn-row"><button type="submit" className="btn btn-primary" disabled={f.name.trim().length < 2}>Save lab</button><button type="button" className="btn btn-ghost" onClick={onCancel}>Cancel</button></div>
    </form>
  );
}

function LabView({ lab, admin, operate, onChanged }: { lab: Lab; admin: boolean; operate: boolean; onChanged: () => void }) {
  const [tab, setTab] = useState("stock");
  return (
    <section className="card stack" aria-labelledby="lab-h">
      <h2 id="lab-h" className="h3">{lab.name}</h2>
      <p className="meta">{[humanize(lab.kind), lab.room && `Room ${lab.room}`, `${lab.capacity} seats`, lab.in_charge && `In charge: ${lab.in_charge}`].filter(Boolean).join(" · ")}</p>
      {lab.safety_note && <p className="next-step">Safety: {lab.safety_note}</p>}
      <Tabs tabs={[{ id: "stock", label: "Equipment and stock" }, { id: "bookings", label: "Bookings" }, { id: "history", label: "Stock history" }]} active={tab} onChange={setTab} label="Lab sections" />
      <div role="tabpanel" id={`panel-${tab}`} aria-labelledby={`tab-${tab}`}>
        {tab === "stock" && <Stock lab={lab} admin={admin} operate={operate} onChanged={onChanged} />}
        {tab === "bookings" && <Bookings lab={lab} operate={operate} admin={admin} />}
        {tab === "history" && <History lab={lab} />}
      </div>
    </section>
  );
}

function Stock({ lab, admin, operate, onChanged }: { lab: Lab; admin: boolean; operate: boolean; onChanged: () => void }) {
  const items = useApi<{ items: Item[] }>(`/campus/labs/${lab.id}/items`);
  const [pick, setPick] = useState<Item | null>(null);
  const [mv, setMv] = useState({ kind: "used", quantity: "1", note: "" });
  const [student, setStudent] = useState<string | null>(null);
  const [err, setErr] = useState<unknown>(null);
  const [msg, setMsg] = useState("");
  const [nf, setNf] = useState({ name: "", kind: "equipment", unit: "pcs", quantity: "0", min_level: "0", hazard: "" });
  async function record(e: FormEvent) {
    e.preventDefault(); if (!pick) return; setErr(null); setMsg("");
    try {
      const r = await api<{ item: Item }>(`/campus/labs/items/${pick.id}/movements`, { body: { kind: mv.kind, quantity: Number(mv.quantity), note: mv.note || null, student_id: mv.kind === "broken" ? student : null, version: pick.version } });
      setMsg(`${r.item.name}: ${r.item.quantity} ${r.item.unit} on the shelf.`); setPick(null); setStudent(null); setMv({ kind: "used", quantity: "1", note: "" }); items.reload(); onChanged();
    } catch (x) { setErr(x); }
  }
  async function addItem(e: FormEvent) {
    e.preventDefault(); setErr(null); setMsg("");
    try {
      await api(`/campus/labs/${lab.id}/items`, { body: { name: nf.name, kind: nf.kind, unit: nf.unit, quantity: Number(nf.quantity), min_level: Number(nf.min_level), hazard: nf.hazard || null } });
      setMsg(`Added ${nf.name}.`); setNf({ ...nf, name: "", quantity: "0", hazard: "" }); items.reload(); onChanged();
    } catch (x) { setErr(x); }
  }
  if (items.loading) return <LoadingState />;
  if (items.error) return <ApiErrorView error={items.error} onRetry={items.reload} />;
  const kinds = admin ? ["used", "broken", "restocked", "counted"] : ["used", "broken"];
  return (
    <div className="stack" style={{ paddingTop: 12 }}>
      {!items.data?.items.length ? <EmptyState title="No equipment recorded" /> : (
        <div className="table-wrap" tabIndex={0}><table className="data"><caption className="sr-only">Equipment and stock in {lab.name}</caption>
          <thead><tr><th scope="col">Item</th><th scope="col">Type</th><th scope="col">On the shelf</th><th scope="col">Reorder at</th>{operate && <th scope="col"><span className="sr-only">Action</span></th>}</tr></thead>
          <tbody>{items.data.items.map((i) => (
            <tr key={i.id}>
              <td>{i.name}{i.hazard && <div className="meta">Hazard: {i.hazard}</div>}</td>
              <td>{humanize(i.kind)}</td>
              <td>{i.quantity} {i.unit} {i.low && <StatusBadge status="low_stock" />}</td>
              <td>{i.min_level ? `${i.min_level} ${i.unit}` : "—"}</td>
              {operate && <td><button type="button" className="btn btn-ghost btn-sm" onClick={() => { setPick(i); setErr(null); }}>Record</button></td>}
            </tr>))}
          </tbody>
        </table></div>
      )}
      {msg && <p role="status" className="next-step">{msg}</p>}
      {err ? <ApiErrorView error={err} /> : null}
      {pick && (
        <form className="stack setup-form" onSubmit={record} aria-labelledby="mv-h">
          <h3 id="mv-h" className="h4">{pick.name} · {pick.quantity} {pick.unit} on the shelf</h3>
          <div className="form-grid">
            <Field id="mv-k" label="What happened">{(a) => <select {...a} className="select" value={mv.kind} onChange={(e) => setMv({ ...mv, kind: e.target.value })}>
              {kinds.map((k) => <option key={k} value={k}>{{ used: "Used in a practical", broken: "Broken or damaged", restocked: "Restocked", counted: "Stock count (what is on the shelf)" }[k]}</option>)}</select>}</Field>
            <Field id="mv-q" label={mv.kind === "counted" ? `Counted (${pick.unit})` : `How many (${pick.unit})`}>{(a) => <input {...a} className="input" type="number" min={0} value={mv.quantity} onChange={(e) => setMv({ ...mv, quantity: e.target.value })} />}</Field>
            <Field id="mv-n" label="Note" hint={mv.kind === "counted" ? "Needed when the count differs" : undefined}>{(a) => <input {...a} className="input" value={mv.note} onChange={(e) => setMv({ ...mv, note: e.target.value })} />}</Field>
          </div>
          {mv.kind === "broken" && (<div className="stack"><p className="meta">Optionally name the student. This is a record only; any charge is raised through fees.</p><StudentFinder selected={student} onPick={setStudent} /></div>)}
          <div className="btn-row"><button type="submit" className="btn btn-primary btn-sm">Save</button><button type="button" className="btn btn-ghost btn-sm" onClick={() => setPick(null)}>Cancel</button></div>
        </form>
      )}
      {admin && !pick && (
        <form className="stack setup-form" onSubmit={addItem} aria-labelledby="ni-h">
          <h3 id="ni-h" className="h4">Add equipment or a consumable</h3>
          <div className="form-grid">
            <Field id="ni-n" label="Name" required>{(a) => <input {...a} className="input" value={nf.name} onChange={(e) => setNf({ ...nf, name: e.target.value })} />}</Field>
            <Field id="ni-k" label="Type">{(a) => <select {...a} className="select" value={nf.kind} onChange={(e) => setNf({ ...nf, kind: e.target.value })}><option value="equipment">Equipment</option><option value="consumable">Consumable</option><option value="chemical">Chemical</option></select>}</Field>
            <Field id="ni-u" label="Unit">{(a) => <input {...a} className="input" value={nf.unit} onChange={(e) => setNf({ ...nf, unit: e.target.value })} />}</Field>
            <Field id="ni-q" label="Opening stock">{(a) => <input {...a} className="input" type="number" min={0} value={nf.quantity} onChange={(e) => setNf({ ...nf, quantity: e.target.value })} />}</Field>
            <Field id="ni-m" label="Reorder at">{(a) => <input {...a} className="input" type="number" min={0} value={nf.min_level} onChange={(e) => setNf({ ...nf, min_level: e.target.value })} />}</Field>
            <Field id="ni-h2" label="Hazard">{(a) => <input {...a} className="input" value={nf.hazard} onChange={(e) => setNf({ ...nf, hazard: e.target.value })} placeholder="corrosive, flammable…" />}</Field>
          </div>
          <div className="btn-row"><button type="submit" className="btn btn-ghost btn-sm" disabled={nf.name.trim().length < 2}>Add</button></div>
        </form>
      )}
    </div>
  );
}

function Bookings({ lab, operate, admin }: { lab: Lab; operate: boolean; admin: boolean }) {
  const list = useApi<{ items: Booking[]; from: string; to: string }>(`/campus/labs/${lab.id}/bookings?days=14`);
  const secs = useApi<{ id: string; name: string }[]>(operate ? "/campus/labs/sections" : null);
  const [f, setF] = useState({ section_id: "", on_date: "", start_period: "1", end_period: "1", purpose: "" });
  const [err, setErr] = useState<unknown>(null);
  const [msg, setMsg] = useState("");
  async function book(e: FormEvent) {
    e.preventDefault(); setErr(null); setMsg("");
    try {
      await api(`/campus/labs/${lab.id}/bookings`, { body: { section_id: f.section_id || null, on_date: f.on_date, start_period: Number(f.start_period), end_period: Number(f.end_period), purpose: f.purpose } });
      setMsg("Booked."); setF({ ...f, purpose: "" }); list.reload();
    } catch (x) { setErr(x); }
  }
  async function cancel(id: string) {
    const reason = window.prompt("Why are you cancelling?");
    if (!reason || reason.trim().length < 3) return;
    setErr(null);
    try { await api(`/campus/lab-bookings/${id}/cancel`, { body: { reason } }); list.reload(); } catch (x) { setErr(x); }
  }
  return (
    <div className="stack" style={{ paddingTop: 12 }}>
      {list.loading ? <LoadingState /> : list.error ? <ApiErrorView error={list.error} onRetry={list.reload} /> : !list.data?.items.length ? <EmptyState title="No bookings in the next two weeks" /> : (
        <ul className="item-list">{list.data.items.map((b) => (
          <li key={b.id}><div><strong>{formatDate(`${b.on_date}T00:00:00`)} · {periods(b)}</strong> {b.status !== "booked" && <StatusBadge status={b.status} />}
            <div className="meta">{[b.section, b.purpose, b.cancel_reason && `Cancelled: ${b.cancel_reason}`].filter(Boolean).join(" · ")}</div></div>
            {b.status === "booked" && (b.mine || admin) && <button type="button" className="btn btn-ghost btn-sm" onClick={() => cancel(b.id)}>Cancel</button>}
          </li>))}
        </ul>
      )}
      {err ? <ApiErrorView error={err} /> : null}
      {msg && <p role="status" className="next-step">{msg}</p>}
      {operate && lab.active && (
        <form className="stack setup-form" onSubmit={book} aria-labelledby="bk-h">
          <h3 id="bk-h" className="h4">Book this lab</h3>
          <div className="form-grid">
            <Field id="bk-s" label="Class">{(a) => <select {...a} className="select" value={f.section_id} onChange={(e) => setF({ ...f, section_id: e.target.value })}><option value="">No class (lab use)</option>{(secs.data ?? []).map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}</select>}</Field>
            <Field id="bk-d" label="Day" required>{(a) => <input {...a} className="input" type="date" value={f.on_date} onChange={(e) => setF({ ...f, on_date: e.target.value })} />}</Field>
            <Field id="bk-a" label="From period">{(a) => <input {...a} className="input" type="number" min={0} max={12} value={f.start_period} onChange={(e) => setF({ ...f, start_period: e.target.value })} />}</Field>
            <Field id="bk-b" label="To period">{(a) => <input {...a} className="input" type="number" min={0} max={12} value={f.end_period} onChange={(e) => setF({ ...f, end_period: e.target.value })} />}</Field>
            <Field id="bk-p" label="Practical" required>{(a) => <input {...a} className="input" value={f.purpose} onChange={(e) => setF({ ...f, purpose: e.target.value })} placeholder="Titration of acids and bases" />}</Field>
          </div>
          <div className="btn-row"><button type="submit" className="btn btn-primary btn-sm" disabled={!f.on_date || f.purpose.trim().length < 3}>Book</button></div>
        </form>
      )}
    </div>
  );
}

function History({ lab }: { lab: Lab }) {
  const h = useApi<{ items: Move[] }>(`/campus/labs/${lab.id}/movements`);
  if (h.loading) return <LoadingState />;
  if (h.error) return <ApiErrorView error={h.error} onRetry={h.reload} />;
  if (!h.data?.items.length) return <EmptyState title="No stock changes yet" />;
  return (
    <div className="table-wrap" tabIndex={0} style={{ marginTop: 12 }}><table className="data"><caption className="sr-only">Stock history</caption>
      <thead><tr><th scope="col">When</th><th scope="col">Item</th><th scope="col">What</th><th scope="col">Change</th><th scope="col">Left</th><th scope="col">Note</th></tr></thead>
      <tbody>{h.data.items.map((m) => (
        <tr key={m.id}><td>{formatDateTime(m.at)}</td><td>{m.item}</td><td>{humanize(m.kind)}</td><td>{m.delta > 0 ? `+${m.delta}` : m.delta} {m.unit}</td><td>{m.balance}</td>
          <td>{[m.student && `${m.student} (${m.admission_no})`, m.note].filter(Boolean).join(" · ") || "—"}</td></tr>))}
      </tbody>
    </table></div>
  );
}

export default function Page() {
  return <ModuleGate slug="labs"><Labs /></ModuleGate>;
}
