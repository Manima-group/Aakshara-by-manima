"use client";

import Link from "next/link";
import { useState } from "react";
import { ModuleGate } from "@/components/app/ModuleGate";
import { StudentFinder } from "@/components/app/StudentFinder";
import { ConfirmDialog, Field, PageHead, StatusBadge, Tabs } from "@/design/components";
import { ApiErrorView, EmptyState, LoadingState } from "@/design/states";
import { api } from "@/lib/api";
import { formatDate, humanize } from "@/lib/format";
import { useSession } from "@/lib/session";
import { useApi } from "@/lib/useApi";

type Bed = { bed_id: string; building: string; room: string; bed: string; status: string; gender_policy: string; accessible: boolean; allocation_id: string | null; student_id: string | null; student: string | null; admission_no: string | null; since: string | null };
type Resident = { student_id: string; student: string; admission_no: string; room: string; status: string | null; on_leave: boolean };
type Leave = { id: string; student_id: string; student: string; admission_no: string; from_date: string; to_date: string; reason: string; status: string; requested_by_me: boolean };

const today = () => new Date().toLocaleDateString("en-CA");

function Hostel() {
  const { caps } = useSession();
  const can = (p: string) => !!caps?.permissions.includes(p);
  const [tab, setTab] = useState("rooms");
  const tabs = [
    { id: "rooms", label: "Rooms & beds" },
    ...(can("campus.hostel.operate") ? [{ id: "night", label: "Night roll" }, { id: "leave", label: "Leave" }] : []),
  ];
  return (
    <>
      <PageHead title="Hostel" crumbs={[{ href: "/app", label: "Home" }, { label: "Hostel" }]}>
        <p className="muted">Allocate beds, take the night roll and approve hostel leave. Guardians are alerted when a resident is absent at night. Damage charges at checkout go to the student&apos;s fee account.</p>
      </PageHead>
      <Tabs tabs={tabs} active={tab} onChange={setTab} label="Hostel sections" />
      <div role="tabpanel" id={`panel-${tab}`} aria-labelledby={`tab-${tab}`} className="card">
        {tab === "rooms" && <Rooms canAllocate={can("campus.hostel.administer")} />}
        {tab === "night" && <NightRoll />}
        {tab === "leave" && <Leaves />}
      </div>
    </>
  );
}

function Rooms({ canAllocate }: { canAllocate: boolean }) {
  const beds = useApi<Bed[]>("/campus/hostel/occupancy");
  const [alloc, setAlloc] = useState<Bed | null>(null);
  const [student, setStudent] = useState<string | null>(null);
  const [out, setOut] = useState<Bed | null>(null);
  const [damage, setDamage] = useState("");
  const [note, setNote] = useState("");
  const [err, setErr] = useState<unknown>(null);
  const [msg, setMsg] = useState("");
  async function allocate() {
    const b = alloc!; setAlloc(null); setErr(null);
    try { await api("/campus/hostel/allocations", { body: { bed_id: b.bed_id, student_id: student, start_date: today() } }); setMsg(`Bed ${b.room}-${b.bed} allocated.`); setStudent(null); beds.reload(); } catch (x) { setErr(x); }
  }
  async function checkout() {
    const b = out!; setOut(null); setErr(null);
    try {
      await api(`/campus/hostel/allocations/${b.allocation_id}/checkout`, { body: { damage_charges_minor: Math.round(Number(damage || 0) * 100), note: note || null } });
      setMsg(`${b.student} checked out of ${b.room}-${b.bed}.`); setDamage(""); setNote(""); beds.reload();
    } catch (x) { setErr(x); }
  }
  if (beds.loading) return <LoadingState />;
  if (beds.error) return <ApiErrorView error={beds.error} onRetry={beds.reload} />;
  const list = beds.data ?? [];
  if (!list.length) return <EmptyState title="No rooms yet">Rooms and beds are added by the hostel administrator.</EmptyState>;
  const rooms = new Map<string, Bed[]>();
  for (const b of list) { const k = `${b.building} · Room ${b.room}`; rooms.set(k, [...(rooms.get(k) ?? []), b]); }
  const free = list.filter((b) => b.status === "available").length;
  return (
    <div className="stack">
      <p className="meta">{list.length} beds · {list.length - free} occupied · {free} free</p>
      {msg && <p role="status">{msg}</p>}
      {err ? <ApiErrorView error={err} /> : null}
      <div className="grid-2">
        {[...rooms.entries()].map(([name, bs]) => (
          <section key={name} className="card" aria-label={name}>
            <h2 className="h4">{name} <span className="meta">{humanize(bs[0].gender_policy)}{bs[0].accessible ? " · accessible" : ""}</span></h2>
            <ul className="bed-list">
              {bs.map((b) => (
                <li key={b.bed_id}>
                  <strong>Bed {b.bed}</strong>{" "}
                  {b.student_id ? <><Link href={`/app/students/${b.student_id}`}>{b.student}</Link> <span className="meta">since {formatDate(b.since)}</span></> : <StatusBadge status={b.status} />}
                  {canAllocate && (b.status === "available"
                    ? <button type="button" className="btn btn-ghost btn-sm" onClick={() => setAlloc(b)}>Allocate</button>
                    : b.allocation_id && <button type="button" className="btn btn-ghost btn-sm" onClick={() => setOut(b)}>Check out</button>)}
                </li>
              ))}
            </ul>
          </section>
        ))}
      </div>
      <ConfirmDialog open={!!alloc} title={`Allocate ${alloc?.room ?? ""}-${alloc?.bed ?? ""}`} confirmLabel="Allocate bed" onCancel={() => { setAlloc(null); setStudent(null); }} onConfirm={allocate}>
        <StudentFinder selected={student} onPick={setStudent} />
      </ConfirmDialog>
      <ConfirmDialog open={!!out} title={`Check out ${out?.student ?? ""}`} confirmLabel="Check out" onCancel={() => setOut(null)} onConfirm={checkout}>
        <div className="stack">
          <Field id="hs-dmg" label="Damage charges (₹)" hint="Leave empty if none. Added to the fee account.">{(a) => <input {...a} className="input" type="number" min={0} step="0.01" value={damage} onChange={(e) => setDamage(e.target.value)} />}</Field>
          <Field id="hs-note" label="Note">{(a) => <input {...a} className="input" value={note} onChange={(e) => setNote(e.target.value)} />}</Field>
        </div>
      </ConfirmDialog>
    </div>
  );
}

function NightRoll() {
  const [day, setDay] = useState(today());
  const roll = useApi<{ taken: boolean; residents: Resident[] }>(`/campus/hostel/night-attendance?day=${day}`);
  const [marks, setMarks] = useState<Record<string, string>>({});
  const [err, setErr] = useState<unknown>(null);
  const [msg, setMsg] = useState("");
  const status = (r: Resident) => marks[r.student_id] ?? r.status ?? (r.on_leave ? "on_leave" : "present");
  async function save() {
    setErr(null);
    try {
      const res = await api<{ saved: number; absent: number }>("/campus/hostel/night-attendance", { body: { day, entries: roll.data!.residents.map((r) => ({ student_id: r.student_id, status: status(r) })) } });
      setMsg(`Night roll saved for ${res.saved} residents.${res.absent ? ` ${res.absent} absent; guardians alerted.` : ""}`); setMarks({}); roll.reload();
    } catch (x) { setErr(x); }
  }
  return (
    <div className="stack">
      <div className="filter-bar">
        <label htmlFor="nr-day">Night of</label>
        <input id="nr-day" className="input" type="date" style={{ width: "auto" }} value={day} max={today()} onChange={(e) => { setDay(e.target.value || today()); setMarks({}); setMsg(""); }} />
        {roll.data?.taken && <StatusBadge status="taken" />}
      </div>
      {msg && <p role="status">{msg}</p>}
      {err ? <ApiErrorView error={err} /> : null}
      {roll.loading ? <LoadingState /> : roll.error ? <ApiErrorView error={roll.error} onRetry={roll.reload} /> : !roll.data?.residents.length ? <EmptyState title="No residents" /> : (
        <>
          <div className="table-wrap" tabIndex={0}><table className="data"><caption className="sr-only">Night roll</caption>
            <thead><tr><th scope="col">Room</th><th scope="col">Resident</th><th scope="col">Status</th></tr></thead>
            <tbody>{roll.data.residents.map((r) => (
              <tr key={r.student_id} className={status(r) === "absent" ? "row-warn" : undefined}>
                <td>{r.room}</td><td>{r.student} <span className="meta">{r.admission_no}</span>{r.on_leave && <span className="meta"> · on approved leave</span>}</td>
                <td><fieldset className="radio-row"><legend className="sr-only">Status for {r.student}</legend>
                  {["present", "absent", "on_leave"].map((s) => (
                    <label key={s}><input type="radio" name={`nr-${r.student_id}`} checked={status(r) === s} onChange={() => setMarks({ ...marks, [r.student_id]: s })} /> {humanize(s)}</label>
                  ))}
                </fieldset></td>
              </tr>))}
            </tbody></table></div>
          <div><button type="button" className="btn btn-primary" onClick={save}>{roll.data.taken ? "Update night roll" : "Save night roll"}</button></div>
        </>
      )}
    </div>
  );
}

function Leaves() {
  const list = useApi<Leave[]>("/campus/hostel/leaves?status=pending");
  const [err, setErr] = useState<unknown>(null);
  const [msg, setMsg] = useState("");
  async function decide(l: Leave, approve: boolean) {
    setErr(null);
    try { await api(`/campus/hostel/leaves/${l.id}/decide`, { body: { approve } }); setMsg(`Leave for ${l.student} ${approve ? "approved" : "rejected"}.`); list.reload(); } catch (x) { setErr(x); }
  }
  return (
    <div className="stack">
      {msg && <p role="status">{msg}</p>}
      {err ? <ApiErrorView error={err} /> : null}
      {list.loading ? <LoadingState /> : list.error ? <ApiErrorView error={list.error} onRetry={list.reload} /> : !list.data?.length ? <EmptyState title="No leave waiting">Requests from students and parents appear here.</EmptyState> : (
        <div className="table-wrap" tabIndex={0}><table className="data"><caption className="sr-only">Hostel leave</caption>
          <thead><tr><th scope="col">Resident</th><th scope="col">Dates</th><th scope="col">Reason</th><th scope="col">Decision</th></tr></thead>
          <tbody>{list.data.map((l) => (
            <tr key={l.id}>
              <td>{l.student} <span className="meta">{l.admission_no}</span></td>
              <td>{formatDate(l.from_date)} – {formatDate(l.to_date)}</td><td>{l.reason}</td>
              <td>{l.requested_by_me ? <span className="meta">You raised this; someone else decides</span> : <div className="btn-row">
                <button type="button" className="btn btn-primary btn-sm" onClick={() => decide(l, true)}>Approve</button>
                <button type="button" className="btn btn-ghost btn-sm" onClick={() => decide(l, false)}>Reject</button>
              </div>}</td>
            </tr>))}
          </tbody></table></div>
      )}
    </div>
  );
}

export default function Page() {
  return <ModuleGate slug="hostel"><Hostel /></ModuleGate>;
}
