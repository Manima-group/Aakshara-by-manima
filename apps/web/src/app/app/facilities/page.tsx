"use client";

import { useState } from "react";
import { ModuleGate } from "@/components/app/ModuleGate";
import { Field, PageHead, StatusBadge, Tabs } from "@/design/components";
import { LostFound } from "@/components/app/LostFound";
import { ApiErrorView, EmptyState, LoadingState } from "@/design/states";
import { api } from "@/lib/api";
import { formatDateTime, formatMinor, humanize } from "@/lib/format";
import { useSession } from "@/lib/session";
import { useApi } from "@/lib/useApi";

type Resource = { id: string; name: string; kind: string; capacity: number; requires_approval?: boolean; buffer_minutes?: number; hourly_fee_minor?: number };
type Usage = { resource_id: string; resource: string; kind: string; bookings: number; hours: number; cancelled: number; requested: number; fees_minor: number; utilisation_pct: number };
type BookingRequest = { id: string; resource: string; kind: string; starts_at: string; ends_at: string; purpose: string; attendees: number; booked_by: string | null; mine: boolean; series_id: string | null };
type Booking = { id: string; resource_id: string; resource: string; starts_at: string; ends_at: string; purpose: string; attendees: number; booked_by: string | null; mine: boolean; can_cancel: boolean };
type Job = { id: string; title: string; priority: string; status: string; sla_due_at: string; escalated: boolean; safety_incident: boolean; location: string | null; description: string | null; created_at: string; raised_by: string | null; assignee: string | null; assigned_to: string | null; mine: boolean; kind?: string; vendor_name?: string | null; parts_cost_minor?: number; inspection_result?: string | null };
type Plan = { id: string; title: string; kind: string; every_days: number; location: string | null; next_due_on: string; active: boolean };
type Person = { user_id: string; name: string };

const PRIORITY: Record<string, string> = { p1: "Urgent (4 hours)", p2: "High (1 day)", p3: "Normal (3 days)", p4: "Low (1 week)" };
const KINDS = ["classroom", "auditorium", "lab", "field", "equipment", "room"];
const time = (iso: string) => new Date(iso).toLocaleTimeString("en-IN", { hour: "numeric", minute: "2-digit", timeZone: "Asia/Kolkata" });
const todayIST = () => new Date(Date.now() + 5.5 * 3600_000).toISOString().slice(0, 10);

function Facilities() {
  const { caps, me } = useSession();
  const can = (p: string) => !!caps?.permissions.includes(p);
  const on = (f: string) => caps?.features[f]?.state === "enabled";
  const tabs = [
    ...(on("campus.facilities") && can("campus.facility.read") ? [{ id: "book", label: "Room bookings" }] : []),
    ...(on("campus.maintenance") && can("campus.maintenance.read") ? [{ id: "jobs", label: "Repairs & maintenance" }] : []),
    ...(on("campus.facilities") && can("campus.facility.administer") ? [{ id: "requests", label: "Waiting for approval" }] : []),
    ...(on("campus.facilities") && can("campus.facility.administer") ? [{ id: "rooms", label: "Rooms & equipment" }] : []),
    ...(on("campus.facilities") && can("campus.facility.administer") ? [{ id: "usage", label: "Usage" }] : []),
    ...(on("campus.lost_found") && can("campus.lost_found.read") ? [{ id: "lost", label: "Lost & found" }] : []),
    ...(on("campus.maintenance") && can("campus.maintenance.administer") ? [{ id: "plans", label: "Planned maintenance" }] : []),
  ];
  const [tab, setTab] = useState(tabs[0]?.id ?? "book");
  return (
    <>
      <PageHead title="Facilities & maintenance" crumbs={[{ href: "/app", label: "Home" }, { label: "Facilities & maintenance" }]}>
        <p className="muted">Book halls, labs and equipment without double-booking, and report anything that needs repair. Repairs have a due time by priority, and safety problems are always treated as urgent.</p>
      </PageHead>
      <Tabs tabs={tabs} active={tab} onChange={setTab} label="Facilities sections" />
      <div role="tabpanel" id={`panel-${tab}`} aria-labelledby={`tab-${tab}`} className="card stack">
        {tab === "book" && <Bookings canBook={can("campus.facility.book")} />}
        {tab === "jobs" && <Jobs canRaise={can("campus.maintenance.create")} admin={can("campus.maintenance.administer")} myId={me.user?.id} />}
        {tab === "requests" && <Requests />}
        {tab === "rooms" && <Rooms />}
        {tab === "usage" && <UsageReport />}
        {tab === "plans" && <Plans />}
        {tab === "lost" && <LostFound desk={can("campus.lost_found.administer")} canClaim={can("campus.lost_found.create")} />}
      </div>
    </>
  );
}

function Bookings({ canBook }: { canBook: boolean }) {
  const res = useApi<Resource[]>("/campus/facilities/resources");
  const [day, setDay] = useState(todayIST());
  const list = useApi<Booking[]>(`/campus/facilities/bookings?on_date=${day}`);
  const [f, setF] = useState({ resource_id: "", from: "09:00", to: "10:00", purpose: "", attendees: "", weeks: "" });
  const [gear, setGear] = useState<string[]>([]);
  const [err, setErr] = useState<unknown>(null);
  const [msg, setMsg] = useState<string | null>(null);
  async function book(e: React.FormEvent) {
    e.preventDefault(); setErr(null); setMsg(null);
    try {
      const r = await api<{ status: string; occurrences: number; fee_minor: number }>("/campus/facilities/bookings", { body: { resource_id: f.resource_id, starts_at: `${day}T${f.from}:00+05:30`, ends_at: `${day}T${f.to}:00+05:30`, purpose: f.purpose, attendees: Number(f.attendees || 0), with_resource_ids: gear.filter((g) => g !== f.resource_id), repeat_weeks: Number(f.weeks || 0) } });
      const weeks = r.occurrences > 1 ? ` for ${r.occurrences} weeks` : "";
      const fee = r.fee_minor ? ` Hire charge recorded: ${formatMinor(r.fee_minor)}.` : "";
      setMsg((r.status === "requested" ? `Request sent${weeks}. It is held until a facilities administrator approves it.` : `Booked${weeks}.`) + fee); setF({ ...f, purpose: "", attendees: "", weeks: "" }); setGear([]); list.reload();
    } catch (x) { setErr(x); }
  }
  async function cancel(b: Booking) {
    setErr(null);
    try { await api(`/campus/facilities/bookings/${b.id}/cancel`, { body: {} }); setMsg(`Booking of ${b.resource} on this day cancelled. Other weeks of a repeating booking are kept.`); list.reload(); } catch (x) { setErr(x); }
  }
  const byRes = new Map<string, Booking[]>();
  for (const b of list.data ?? []) byRes.set(b.resource_id, [...(byRes.get(b.resource_id) ?? []), b]);
  return (
    <>
      <div className="filter-bar">
        <label htmlFor="bk-day">Day</label>
        <input id="bk-day" className="input" style={{ maxWidth: 180 }} type="date" value={day} onChange={(e) => setDay(e.target.value || todayIST())} />
      </div>
      {canBook && (
        <form className="card stack" onSubmit={book} aria-labelledby="bk-h">
          <h2 id="bk-h" style={{ fontSize: 16 }}>Book for this day</h2>
          <div className="grid-2">
            <Field id="bk-res" label="Room or equipment" required>{(a) => <select {...a} className="input" value={f.resource_id} onChange={(e) => setF({ ...f, resource_id: e.target.value })}><option value="">Choose…</option>{(res.data ?? []).map((r) => <option key={r.id} value={r.id}>{r.name}{r.capacity ? ` (seats ${r.capacity})` : ""}</option>)}</select>}</Field>
            <Field id="bk-purpose" label="Purpose" required>{(a) => <input {...a} className="input" minLength={2} value={f.purpose} onChange={(e) => setF({ ...f, purpose: e.target.value })} />}</Field>
            <Field id="bk-from" label="From" required>{(a) => <input {...a} className="input" type="time" value={f.from} onChange={(e) => setF({ ...f, from: e.target.value })} />}</Field>
            <Field id="bk-to" label="To" required>{(a) => <input {...a} className="input" type="time" value={f.to} onChange={(e) => setF({ ...f, to: e.target.value })} />}</Field>
            <Field id="bk-att" label="People attending">{(a) => <input {...a} className="input" type="number" min={0} value={f.attendees} onChange={(e) => setF({ ...f, attendees: e.target.value })} />}</Field>
            <Field id="bk-weeks" label="Repeat for more weeks" hint="Same day and time each week. Every week is booked, or none if any week clashes.">{(a) => <input {...a} className="input" type="number" min={0} max={30} value={f.weeks} onChange={(e) => setF({ ...f, weeks: e.target.value })} />}</Field>
          </div>
          {(res.data ?? []).some((r) => r.kind === "equipment" && r.id !== f.resource_id) && (
            <fieldset className="stack"><legend className="meta">Equipment needed too (booked together, or not at all)</legend>
              <div className="filter-bar">{(res.data ?? []).filter((r) => r.kind === "equipment" && r.id !== f.resource_id).map((r) => (
                <label key={r.id}><input type="checkbox" checked={gear.includes(r.id)} onChange={(e) => setGear(e.target.checked ? [...gear, r.id] : gear.filter((g) => g !== r.id))} /> {r.name}</label>))}</div>
            </fieldset>)}
          <div className="btn-row"><button type="submit" className="btn btn-primary btn-sm">Book</button></div>
        </form>
      )}
      {msg && <p role="status" className="card next-step">{msg}</p>}
      {err ? <ApiErrorView error={err} /> : null}
      {res.loading || list.loading ? <LoadingState /> : res.error || list.error ? <ApiErrorView error={res.error || list.error} onRetry={list.reload} /> : !res.data?.length ? <EmptyState title="No rooms or equipment set up yet" /> : (
        <div className="table-wrap" tabIndex={0}><table className="data"><caption className="sr-only">Bookings on {day}</caption>
          <thead><tr><th scope="col">Room or equipment</th><th scope="col">Booked</th></tr></thead>
          <tbody>{res.data.map((r) => (
            <tr key={r.id}><th scope="row" style={{ fontWeight: 600 }}>{r.name}<div className="meta">{humanize(r.kind)}{r.capacity ? ` · ${r.capacity} seats` : ""}</div></th>
              <td>{(byRes.get(r.id) ?? []).length === 0 ? <span className="meta">Free all day</span> : (
                <ul className="item-list">{byRes.get(r.id)!.map((b) => (
                  <li key={b.id}><div style={{ flex: 1 }}><strong>{time(b.starts_at)}–{time(b.ends_at)}</strong> {b.purpose}<div className="meta">by {b.mine ? "you" : b.booked_by ?? "—"}{b.attendees ? ` · ${b.attendees} people` : ""}</div></div>
                    {b.can_cancel && <button type="button" className="btn btn-ghost btn-sm" onClick={() => cancel(b)}>Cancel</button>}</li>))}
                </ul>)}</td></tr>))}
          </tbody></table></div>
      )}
    </>
  );
}

function Jobs({ canRaise, admin, myId }: { canRaise: boolean; admin: boolean; myId?: string }) {
  const list = useApi<Job[]>("/campus/maintenance/tickets");
  const people = useApi<Person[]>(admin ? "/campus/maintenance/assignees" : null);
  const [show, setShow] = useState("open");
  const [f, setF] = useState({ title: "", location: "", description: "", priority: "p3", safety: false });
  const [raising, setRaising] = useState(false);
  const [now] = useState(() => Date.now());
  const [err, setErr] = useState<unknown>(null);
  const [msg, setMsg] = useState<string | null>(null);
  const [fixing, setFixing] = useState<Job | null>(null);
  const run = async (fn: () => Promise<unknown>, done: string) => { setErr(null); setMsg(null); try { await fn(); setMsg(done); list.reload(); } catch (x) { setErr(x); } };
  const rows = (list.data ?? []).filter((j) => show === "all" || !["resolved", "closed"].includes(j.status));
  return (
    <>
      <div className="filter-bar">
        <label htmlFor="mj-show">Show</label>
        <select id="mj-show" className="input" style={{ maxWidth: 200 }} value={show} onChange={(e) => setShow(e.target.value)}><option value="open">Not yet fixed</option><option value="all">All jobs</option></select>
        {canRaise && !raising && <button type="button" className="btn btn-primary btn-sm" onClick={() => setRaising(true)}>Report a problem</button>}
        {admin && <button type="button" className="btn btn-ghost btn-sm" onClick={() => run(() => api("/campus/maintenance/escalate", { body: {} }), "Overdue jobs flagged to campus admins.")}>Flag overdue jobs</button>}
      </div>
      {raising && (
        <form className="card stack" aria-labelledby="mj-h" onSubmit={(e) => { e.preventDefault(); run(() => api("/campus/maintenance/tickets", { body: { title: f.title, location: f.location || null, description: f.description || null, priority: f.priority, safety_incident: f.safety } }), "Problem reported.").then(() => { setRaising(false); setF({ title: "", location: "", description: "", priority: "p3", safety: false }); }); }}>
          <h2 id="mj-h" style={{ fontSize: 16 }}>Report a problem</h2>
          <div className="grid-2">
            <Field id="mj-title" label="What is wrong" required>{(a) => <input {...a} className="input" minLength={3} value={f.title} onChange={(e) => setF({ ...f, title: e.target.value })} />}</Field>
            <Field id="mj-loc" label="Where">{(a) => <input {...a} className="input" value={f.location} onChange={(e) => setF({ ...f, location: e.target.value })} />}</Field>
            <Field id="mj-pri" label="How urgent">{(a) => <select {...a} className="input" value={f.priority} onChange={(e) => setF({ ...f, priority: e.target.value })}>{Object.entries(PRIORITY).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select>}</Field>
          </div>
          <Field id="mj-desc" label="Details">{(a) => <textarea {...a} className="input" rows={3} value={f.description} onChange={(e) => setF({ ...f, description: e.target.value })} />}</Field>
          <label className="radio-row"><input type="checkbox" checked={f.safety} onChange={(e) => setF({ ...f, safety: e.target.checked })} /> This is a safety risk (always urgent)</label>
          <div className="btn-row"><button type="submit" className="btn btn-primary btn-sm">Send</button><button type="button" className="btn btn-ghost btn-sm" onClick={() => setRaising(false)}>Cancel</button></div>
        </form>
      )}
      {msg && <p role="status" className="card next-step">{msg}</p>}
      {err ? <ApiErrorView error={err} /> : null}
      {fixing && <FixForm job={fixing} onDone={(m) => { setFixing(null); if (m) setMsg(m); list.reload(); }} />}
      {list.loading ? <LoadingState /> : list.error ? <ApiErrorView error={list.error} onRetry={list.reload} /> : !rows.length ? <EmptyState title="Nothing to fix" /> : (
        <div className="table-wrap" tabIndex={0}><table className="data"><caption className="sr-only">Maintenance jobs</caption>
          <thead><tr><th scope="col">Problem</th><th scope="col">Priority</th><th scope="col">Due</th><th scope="col">Handled by</th><th scope="col">Status</th><th scope="col"><span className="sr-only">Actions</span></th></tr></thead>
          <tbody>{rows.map((j) => {
            const late = !["resolved", "closed"].includes(j.status) && new Date(j.sla_due_at).getTime() < now;
            const mineToDo = j.assigned_to === myId;
            return (
              <tr key={j.id} className={late || j.safety_incident ? "row-warn" : undefined}>
                <td>{j.safety_incident ? "⚠ " : ""}{j.title}{j.kind && j.kind !== "repair" ? ` (${humanize(j.kind)})` : ""}<div className="meta">{j.vendor_name ? `Vendor: ${j.vendor_name} · ` : ""}{j.parts_cost_minor ? `Parts ${formatMinor(j.parts_cost_minor)} · ` : ""}{j.inspection_result ? `Inspection ${j.inspection_result} · ` : ""}{j.location ?? ""}{j.location ? " · " : ""}reported by {j.mine ? "you" : j.raised_by ?? "—"} · {formatDateTime(j.created_at)}</div></td>
                <td>{PRIORITY[j.priority] ?? j.priority}</td>
                <td>{formatDateTime(j.sla_due_at)}{late ? <div className="meta">overdue{j.escalated ? " · escalated" : ""}</div> : null}</td>
                <td>{admin && !["resolved", "closed"].includes(j.status) ? (
                  <select aria-label={`Assign ${j.title}`} className="input" style={{ maxWidth: 200 }} value={j.assigned_to ?? ""} onChange={(e) => e.target.value && run(() => api(`/campus/maintenance/tickets/${j.id}`, { body: { status: "assigned", assigned_to: e.target.value } }), `Assigned “${j.title}”.`)}>
                    <option value="">Not assigned</option>{(people.data ?? []).map((p) => <option key={p.user_id} value={p.user_id}>{p.name}</option>)}
                  </select>) : j.assignee ?? "—"}</td>
                <td><StatusBadge status={j.status} /></td>
                <td><div className="btn-row">
                  {(admin || mineToDo) && ["assigned", "open"].includes(j.status) && (admin || mineToDo) && j.assigned_to && <button type="button" className="btn btn-ghost btn-sm" onClick={() => run(() => api(`/campus/maintenance/tickets/${j.id}`, { body: { status: "in_progress" } }), "Marked as started.")}>Start</button>}
                  {(admin || mineToDo) && ["assigned", "in_progress"].includes(j.status) && <button type="button" className="btn btn-primary btn-sm" onClick={() => setFixing(j)}>{j.kind === "inspection" ? "Record result" : "Fixed"}</button>}
                  {admin && j.status === "resolved" && <button type="button" className="btn btn-ghost btn-sm" onClick={() => run(() => api(`/campus/maintenance/tickets/${j.id}`, { body: { status: "closed" } }), "Job closed.")}>Close</button>}
                </div></td>
              </tr>);
          })}
          </tbody></table></div>
      )}
    </>
  );
}

function Rooms() {
  const list = useApi<Resource[]>("/campus/facilities/resources");
  const [f, setF] = useState({ name: "", kind: "classroom", capacity: "", buffer: "", fee: "", approval: false });
  const [err, setErr] = useState<unknown>(null);
  async function add(e: React.FormEvent) {
    e.preventDefault(); setErr(null);
    try { await api("/campus/facilities/resources", { body: { name: f.name, kind: f.kind, capacity: Number(f.capacity || 0), buffer_minutes: Number(f.buffer || 0), requires_approval: f.approval, hourly_fee_minor: Math.round(Number(f.fee || 0) * 100) } }); setF({ name: "", kind: "classroom", capacity: "", buffer: "", fee: "", approval: false }); list.reload(); } catch (x) { setErr(x); }
  }
  return (
    <>
      <form className="card stack" onSubmit={add} aria-labelledby="rm-h">
        <h2 id="rm-h" style={{ fontSize: 16 }}>Add a room or equipment</h2>
        <div className="grid-2">
          <Field id="rm-name" label="Name" required>{(a) => <input {...a} className="input" minLength={2} value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} />}</Field>
          <Field id="rm-kind" label="Kind">{(a) => <select {...a} className="input" value={f.kind} onChange={(e) => setF({ ...f, kind: e.target.value })}>{KINDS.map((k) => <option key={k} value={k}>{humanize(k)}</option>)}</select>}</Field>
          <Field id="rm-cap" label="Seats">{(a) => <input {...a} className="input" type="number" min={0} value={f.capacity} onChange={(e) => setF({ ...f, capacity: e.target.value })} />}</Field>
          <Field id="rm-fee" label="Hire charge per hour (₹)" hint="Recorded on each booking and shown in the usage report.">{(a) => <input {...a} className="input" type="number" min={0} step="0.01" value={f.fee} onChange={(e) => setF({ ...f, fee: e.target.value })} />}</Field>
          <Field id="rm-buf" label="Gap between bookings (minutes)" hint="Time to clean or set up between bookings.">{(a) => <input {...a} className="input" type="number" min={0} max={240} value={f.buffer} onChange={(e) => setF({ ...f, buffer: e.target.value })} />}</Field>
        </div>
        <label><input type="checkbox" checked={f.approval} onChange={(e) => setF({ ...f, approval: e.target.checked })} /> Bookings need approval by a facilities administrator</label>
        {err ? <ApiErrorView error={err} /> : null}
        <div className="btn-row"><button type="submit" className="btn btn-primary btn-sm">Add</button></div>
      </form>
      {list.loading ? <LoadingState /> : list.error ? <ApiErrorView error={list.error} onRetry={list.reload} /> : !list.data?.length ? <EmptyState title="Nothing set up yet" /> : (
        <div className="table-wrap" tabIndex={0}><table className="data"><caption className="sr-only">Rooms and equipment</caption>
          <thead><tr><th scope="col">Name</th><th scope="col">Kind</th><th scope="col" className="num">Seats</th><th scope="col">Approval</th></tr></thead>
          <tbody>{list.data.map((r) => <tr key={r.id}><td>{r.name}</td><td>{humanize(r.kind)}</td><td className="num">{r.capacity || "—"}</td><td>{r.requires_approval ? "Needed" : "—"}</td></tr>)}</tbody>
        </table></div>
      )}
    </>
  );
}

/** Requests for rooms that need approval. Someone other than the requester decides; approval re-checks clashes. */
function Requests() {
  const list = useApi<BookingRequest[]>("/campus/facilities/bookings/requests");
  const [err, setErr] = useState<unknown>(null);
  async function decide(b: BookingRequest, decision: "approve" | "reject") {
    setErr(null);
    try { await api(`/campus/facilities/bookings/${b.id}/decision`, { body: { decision } }); list.reload(); } catch (x) { setErr(x); }
  }
  if (list.loading) return <LoadingState />;
  if (list.error) return <ApiErrorView error={list.error} onRetry={list.reload} />;
  const seen = new Set<string>();
  const rows = (list.data ?? []).filter((b) => !b.series_id || (seen.has(b.series_id) ? false : (seen.add(b.series_id), true)));
  return (
    <div className="stack">
      {err ? <ApiErrorView error={err} /> : null}
      {!rows.length ? <EmptyState title="No requests waiting" /> : (
        <ul className="item-list">{rows.map((b) => (
          <li key={b.id}><div style={{ flex: 1 }}><strong>{b.resource}</strong> {new Date(b.starts_at).toLocaleDateString("en-IN", { timeZone: "Asia/Kolkata" })} {time(b.starts_at)}–{time(b.ends_at)} · {b.purpose}
            <div className="meta">by {b.mine ? "you" : b.booked_by ?? "—"}{b.attendees ? ` · ${b.attendees} people` : ""}{b.series_id ? " · with equipment" : ""}</div></div>
            {b.mine ? <span className="meta">Someone else approves your request.</span> : <>
              <button type="button" className="btn btn-primary btn-sm" onClick={() => decide(b, "approve")}>Approve</button>
              <button type="button" className="btn btn-ghost btn-sm" onClick={() => decide(b, "reject")}>Decline</button></>}
          </li>))}
        </ul>)}
    </div>
  );
}

export default function Page() {
  return <ModuleGate slug="facilities"><Facilities /></ModuleGate>;
}

function UsageReport() {
  const [from, setFrom] = useState(todayIST().slice(0, 8) + "01");
  const [to, setTo] = useState(todayIST());
  const r = useApi<{ days: number; resources: Usage[] }>(`/campus/facilities/usage?from_date=${from}&to_date=${to}`);
  return (
    <>
      <div className="filter-bar">
        <label htmlFor="us-from">From</label><input id="us-from" className="input" style={{ maxWidth: 170 }} type="date" value={from} onChange={(e) => setFrom(e.target.value || from)} />
        <label htmlFor="us-to">To</label><input id="us-to" className="input" style={{ maxWidth: 170 }} type="date" value={to} onChange={(e) => setTo(e.target.value || to)} />
      </div>
      {r.loading ? <LoadingState /> : r.error ? <ApiErrorView error={r.error} onRetry={r.reload} /> : !r.data?.resources.length ? <EmptyState title="Nothing set up yet" /> : (
        <div className="table-wrap" tabIndex={0}><table className="data"><caption className="sr-only">Usage from {from} to {to}</caption>
          <thead><tr><th scope="col">Room or equipment</th><th scope="col" className="num">Bookings</th><th scope="col" className="num">Hours</th><th scope="col" className="num">Use of an 8-hour day</th><th scope="col" className="num">Cancelled</th><th scope="col" className="num">Hire charges</th></tr></thead>
          <tbody>{r.data.resources.map((u) => <tr key={u.resource_id}><td>{u.resource}<div className="meta">{humanize(u.kind)}</div></td><td className="num">{u.bookings}</td><td className="num">{u.hours}</td><td className="num">{u.utilisation_pct}%</td><td className="num">{u.cancelled}</td><td className="num">{u.fees_minor ? formatMinor(u.fees_minor) : "—"}</td></tr>)}</tbody>
        </table></div>
      )}
    </>
  );
}

function FixForm({ job, onDone }: { job: Job; onDone: (m?: string) => void }) {
  const [f, setF] = useState({ note: "", vendor: job.vendor_name ?? "", item: "", qty: "1", cost: "", result: "pass" });
  const [err, setErr] = useState<unknown>(null);
  async function send(e: React.FormEvent) {
    e.preventDefault(); setErr(null);
    const parts = f.item ? [{ item: f.item, qty: Number(f.qty || 1), cost_minor: Math.round(Number(f.cost || 0) * 100) }] : undefined;
    try {
      await api(`/campus/maintenance/tickets/${job.id}`, { body: { status: "resolved", resolution_note: f.note || null, vendor_name: f.vendor || null, parts, inspection_result: job.kind === "inspection" ? f.result : null } });
      onDone(job.kind === "inspection" ? "Inspection recorded." : "Marked as fixed.");
    } catch (x) { setErr(x); }
  }
  return (
    <form className="card stack" onSubmit={send} aria-labelledby="fx-h">
      <h2 id="fx-h" style={{ fontSize: 16 }}>{job.title}</h2>
      {err ? <ApiErrorView error={err} /> : null}
      <div className="grid-2">
        {job.kind === "inspection" && <Field id="fx-res" label="Result" required>{(a) => <select {...a} className="input" value={f.result} onChange={(e) => setF({ ...f, result: e.target.value })}><option value="pass">Passed</option><option value="fail">Failed</option></select>}</Field>}
        <Field id="fx-note" label="What was done">{(a) => <input {...a} className="input" value={f.note} onChange={(e) => setF({ ...f, note: e.target.value })} />}</Field>
        <Field id="fx-vendor" label="Vendor (if outside help)">{(a) => <input {...a} className="input" value={f.vendor} onChange={(e) => setF({ ...f, vendor: e.target.value })} />}</Field>
        <Field id="fx-item" label="Spare part used">{(a) => <input {...a} className="input" value={f.item} onChange={(e) => setF({ ...f, item: e.target.value })} />}</Field>
        <Field id="fx-qty" label="Quantity">{(a) => <input {...a} className="input" type="number" min={1} value={f.qty} onChange={(e) => setF({ ...f, qty: e.target.value })} />}</Field>
        <Field id="fx-cost" label="Parts cost (₹)">{(a) => <input {...a} className="input" type="number" min={0} step="0.01" value={f.cost} onChange={(e) => setF({ ...f, cost: e.target.value })} />}</Field>
      </div>
      <div className="btn-row"><button type="submit" className="btn btn-primary btn-sm">Save</button><button type="button" className="btn btn-ghost btn-sm" onClick={() => onDone()}>Cancel</button></div>
    </form>
  );
}

function Plans() {
  const list = useApi<Plan[]>("/campus/maintenance/plans");
  const [f, setF] = useState({ title: "", kind: "preventive", location: "", every: "30", first: todayIST() });
  const [err, setErr] = useState<unknown>(null);
  const [msg, setMsg] = useState<string | null>(null);
  async function add(e: React.FormEvent) {
    e.preventDefault(); setErr(null); setMsg(null);
    try { await api("/campus/maintenance/plans", { body: { title: f.title, kind: f.kind, location: f.location || null, every_days: Number(f.every), first_due_on: f.first } }); setF({ ...f, title: "", location: "" }); list.reload(); } catch (x) { setErr(x); }
  }
  async function openDue() {
    setErr(null);
    try { const r = await api<{ opened: number }>("/campus/maintenance/plans/open-due", { body: {} }); setMsg(`${r.opened} job(s) opened.`); list.reload(); } catch (x) { setErr(x); }
  }
  return (
    <>
      <form className="card stack" onSubmit={add} aria-labelledby="pl-h">
        <h2 id="pl-h" style={{ fontSize: 16 }}>Add planned maintenance or an inspection</h2>
        <div className="grid-2">
          <Field id="pl-title" label="What" required>{(a) => <input {...a} className="input" minLength={3} value={f.title} onChange={(e) => setF({ ...f, title: e.target.value })} />}</Field>
          <Field id="pl-kind" label="Kind">{(a) => <select {...a} className="input" value={f.kind} onChange={(e) => setF({ ...f, kind: e.target.value })}><option value="preventive">Preventive maintenance</option><option value="inspection">Inspection (pass or fail)</option></select>}</Field>
          <Field id="pl-loc" label="Where">{(a) => <input {...a} className="input" value={f.location} onChange={(e) => setF({ ...f, location: e.target.value })} />}</Field>
          <Field id="pl-every" label="Every (days)" required>{(a) => <input {...a} className="input" type="number" min={1} max={730} value={f.every} onChange={(e) => setF({ ...f, every: e.target.value })} />}</Field>
          <Field id="pl-first" label="First due" required>{(a) => <input {...a} className="input" type="date" value={f.first} onChange={(e) => setF({ ...f, first: e.target.value })} />}</Field>
        </div>
        <div className="btn-row"><button type="submit" className="btn btn-primary btn-sm">Add</button><button type="button" className="btn btn-ghost btn-sm" onClick={openDue}>Open jobs that are due now</button></div>
      </form>
      {msg && <p role="status" className="card next-step">{msg}</p>}
      {err ? <ApiErrorView error={err} /> : null}
      {list.loading ? <LoadingState /> : list.error ? <ApiErrorView error={list.error} onRetry={list.reload} /> : !list.data?.length ? <EmptyState title="No planned maintenance yet" /> : (
        <ul className="item-list">{list.data.map((p) => <li key={p.id}><div style={{ flex: 1 }}><strong>{p.title}</strong><div className="meta">{humanize(p.kind)} every {p.every_days} days{p.location ? ` · ${p.location}` : ""} · next {p.next_due_on}</div></div></li>)}</ul>
      )}
    </>
  );
}
