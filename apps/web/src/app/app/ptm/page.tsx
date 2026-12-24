"use client";

import { type FormEvent, useState } from "react";
import { ModuleGate } from "@/components/app/ModuleGate";
import { Field, PageHead } from "@/design/components";
import { ApiErrorView, EmptyState, LoadingState } from "@/design/states";
import { api } from "@/lib/api";
import { formatDateTime } from "@/lib/format";
import { useApi } from "@/lib/useApi";

type Sec = { id: string; name: string; class_teacher: boolean };
type Slot = { id: string; starts_at: string; ends_at: string; booked: boolean; version: number; teacher: string | null; mine: boolean; student?: string | null; confidential_notes?: string | null };

const time = (iso: string) => new Date(iso).toLocaleTimeString("en-IN", { hour: "numeric", minute: "2-digit" });

function Ptm() {
  const secs = useApi<Sec[]>("/academics/ptm/sections");
  const [section, setSection] = useState("");
  const sel = secs.data?.find((s) => s.id === section) ?? secs.data?.[0];
  if (secs.loading) return <LoadingState />;
  if (secs.error) return <ApiErrorView error={secs.error} onRetry={secs.reload} />;
  return (
    <>
      <PageHead title="Parent-teacher meetings" crumbs={[{ href: "/app", label: "Home" }, { label: "Parent-teacher meetings" }]}>
        <p className="muted">Open meeting slots for a class. Parents book one slot per child from their portal. Your meeting notes are seen only by you and the principal.</p>
      </PageHead>
      {!secs.data?.length ? <EmptyState title="No classes">You can open slots for classes you teach.</EmptyState> : sel && (
        <>
          <div className="filter-bar">
            <label htmlFor="ptm-sec">Class</label>
            <select id="ptm-sec" className="select" value={sel.id} onChange={(e) => setSection(e.target.value)}>
              {secs.data.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}
            </select>
          </div>
          <Slots key={sel.id} sec={sel} />
        </>
      )}
    </>
  );
}

function Slots({ sec }: { sec: Sec }) {
  const list = useApi<Slot[]>(`/academics/ptm/slots?section_id=${sec.id}`);
  const [f, setF] = useState({ start: "", minutes: "10", count: "6" });
  const [err, setErr] = useState<unknown>(null);
  const [msg, setMsg] = useState("");
  const [notes, setNotes] = useState<Record<string, string>>({});
  async function create(e: FormEvent) {
    e.preventDefault(); setErr(null); setMsg("");
    try {
      const r = await api<{ ids: string[] }>("/academics/ptm/slots", { body: { section_id: sec.id, starts_at: `${f.start}:00+05:30`, slot_minutes: Number(f.minutes), count: Number(f.count) } });
      setMsg(`${r.ids.length} slots opened for ${sec.name}. Parents can book them now.`); list.reload();
    } catch (x) { setErr(x); }
  }
  async function saveNotes(s: Slot) {
    setErr(null);
    try { await api(`/academics/ptm/slots/${s.id}/notes`, { body: { notes: notes[s.id] ?? "", version: s.version } }); setMsg("Notes saved."); list.reload(); } catch (x) { setErr(x); }
  }
  const booked = (list.data ?? []).filter((s) => s.booked).length;
  return (
    <div className="grid-2">
      <form className="card stack" aria-labelledby="ptm-new" onSubmit={create}>
        <h2 id="ptm-new" className="h3">Open slots</h2>
        <div className="form-grid">
          <Field id="ptm-start" label="First slot starts" required>{(a) => <input {...a} className="input" type="datetime-local" value={f.start} onChange={(e) => setF({ ...f, start: e.target.value })} />}</Field>
          <Field id="ptm-min" label="Minutes per slot" required>{(a) => <input {...a} className="input" type="number" min={5} max={60} value={f.minutes} onChange={(e) => setF({ ...f, minutes: e.target.value })} />}</Field>
          <Field id="ptm-count" label="Number of slots" required>{(a) => <input {...a} className="input" type="number" min={1} max={40} value={f.count} onChange={(e) => setF({ ...f, count: e.target.value })} />}</Field>
        </div>
        {err ? <ApiErrorView error={err} /> : null}
        {msg && <p role="status" className="next-step">{msg}</p>}
        <div className="btn-row"><button type="submit" className="btn btn-primary" disabled={!f.start}>Open slots</button></div>
      </form>
      <section className="card" aria-labelledby="ptm-list">
        <h2 id="ptm-list" className="h3">Slots for {sec.name}</h2>
        {list.loading ? <LoadingState /> : list.error ? <ApiErrorView error={list.error} onRetry={list.reload} /> : !list.data?.length ? <p className="meta">No slots yet.</p> : (
          <>
            <p className="meta">{booked} of {list.data.length} booked.</p>
            <ul className="item-list">{list.data.map((s) => (
              <li key={s.id}>
                <strong>{formatDateTime(s.starts_at)}</strong> – {time(s.ends_at)} <span className="meta">· {s.teacher ?? "—"}</span>
                <div>{s.booked ? <>Booked for <strong>{s.student ?? "a student"}</strong></> : <span className="meta">Open</span>}</div>
                {s.mine && s.booked && (
                  <form className="stack" onSubmit={(e) => { e.preventDefault(); saveNotes(s); }}>
                    <label htmlFor={`pn-${s.id}`}>Meeting notes (private)</label>
                    <textarea id={`pn-${s.id}`} className="input" rows={2} maxLength={4000} value={notes[s.id] ?? s.confidential_notes ?? ""} onChange={(e) => setNotes({ ...notes, [s.id]: e.target.value })} />
                    <div className="btn-row"><button type="submit" className="btn btn-ghost btn-sm">Save notes</button></div>
                  </form>
                )}
              </li>))}
            </ul>
          </>
        )}
      </section>
    </div>
  );
}

export default function Page() {
  return <ModuleGate slug="ptm"><Ptm /></ModuleGate>;
}
