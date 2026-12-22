"use client";

import { useState } from "react";
import { ModuleGate } from "@/components/app/ModuleGate";
import { StudentFinder } from "@/components/app/StudentFinder";
import { ConfirmDialog, Field, PageHead, StatusBadge, Tabs } from "@/design/components";
import { ApiErrorView, EmptyState, LoadingState } from "@/design/states";
import { api } from "@/lib/api";
import { humanize } from "@/lib/format";
import { useSession } from "@/lib/session";
import { useApi } from "@/lib/useApi";

type Stop = { id: string; name: string; sequence: number; pickup_time: string | null };
type Route = { id: string; code: string; name: string; status: string; vehicle: string | null; capacity: number; allocated: number; stops: Stop[] };
type Rider = { allocation_id: string; student_id: string; student: string; admission_no: string; stop: string | null; pickup_time: string | null; last_event: string | null };
type Trip = { id: string; route_id: string; route: string; direction: string; status: string; boarded: number; exception_note: string | null };
type Vehicle = { id: string; registration_no: string; capacity: number; status: string; compliance_alerts: string[] };

const today = () => new Date().toLocaleDateString("en-CA");

function Transport() {
  const { caps } = useSession();
  const can = (p: string) => !!caps?.permissions.includes(p);
  const [tab, setTab] = useState(can("campus.transport.operate") ? "trips" : "routes");
  const tabs = [
    ...(can("campus.transport.operate") ? [{ id: "trips", label: "Today's trips" }] : []),
    { id: "routes", label: "Routes & riders" },
    ...(can("campus.transport.administer") ? [{ id: "vehicles", label: "Vehicles" }] : []),
  ];
  return (
    <>
      <PageHead title="Transport" crumbs={[{ href: "/app", label: "Home" }, { label: "Transport" }]}>
        <p className="muted">Assign students to a route and stop, run each day&apos;s pickup and drop trips, and record who boarded. Parents see their own child&apos;s bus status in the parent portal.</p>
      </PageHead>
      <Tabs tabs={tabs} active={tab} onChange={setTab} label="Transport sections" />
      <div role="tabpanel" id={`panel-${tab}`} aria-labelledby={`tab-${tab}`} className="card">
        {tab === "trips" && <Trips />}
        {tab === "routes" && <Routes canAllocate={can("campus.transport.administer")} />}
        {tab === "vehicles" && <Vehicles />}
      </div>
    </>
  );
}

function Trips() {
  const routes = useApi<Route[]>("/campus/transport/routes");
  const trips = useApi<Trip[]>(`/campus/transport/trips?day=${today()}`);
  const [open, setOpen] = useState<Trip | null>(null);
  const [err, setErr] = useState<unknown>(null);
  async function start(r: Route, direction: string) {
    setErr(null);
    try { await api("/campus/transport/trips", { body: { route_id: r.id, day: today(), direction } }); trips.reload(); } catch (x) { setErr(x); }
  }
  if (routes.loading || trips.loading) return <LoadingState />;
  if (routes.error) return <ApiErrorView error={routes.error} onRetry={routes.reload} />;
  const byKey = new Map((trips.data ?? []).map((t) => [`${t.route_id}:${t.direction}`, t]));
  return (
    <div className="stack">
      {err ? <ApiErrorView error={err} /> : null}
      {!routes.data?.length ? <EmptyState title="No routes yet" /> : (
        <div className="table-wrap" tabIndex={0}><table className="data"><caption className="sr-only">Trips today</caption>
          <thead><tr><th scope="col">Route</th><th scope="col">Vehicle</th><th scope="col">Pickup</th><th scope="col">Drop</th></tr></thead>
          <tbody>{routes.data.map((r) => (
            <tr key={r.id}>
              <td>{r.code} · {r.name} <span className="meta">{r.allocated} riders</span></td><td>{r.vehicle ?? "—"}</td>
              {["pickup", "drop"].map((d) => {
                const t = byKey.get(`${r.id}:${d}`);
                return <td key={d}>{t
                  ? <button type="button" className="btn btn-ghost btn-sm" onClick={() => setOpen(t)}><StatusBadge status={t.status} /> {t.boarded} boarded</button>
                  : <button type="button" className="btn btn-ghost btn-sm" disabled={!r.vehicle} onClick={() => start(r, d)}>Start {d}</button>}</td>;
              })}
            </tr>))}
          </tbody></table></div>
      )}
      {open && <TripPanel key={open.id} trip={open} onChange={trips.reload} onClose={() => { setOpen(null); trips.reload(); }} />}
    </div>
  );
}

function TripPanel({ trip, onChange, onClose }: { trip: Trip; onChange: () => void; onClose: () => void }) {
  const riders = useApi<Rider[]>(`/campus/transport/routes/${trip.route_id}/riders?trip_id=${trip.id}`);
  const [err, setErr] = useState<unknown>(null);
  const [msg, setMsg] = useState("");
  const [exception, setException] = useState(false);
  const [note, setNote] = useState("");
  const [current, setCurrent] = useState(trip.status);
  const done = current === "completed";
  async function mark(r: Rider, kind: string) {
    setErr(null);
    try {
      await api(`/campus/transport/trips/${trip.id}/boarding`, { body: { student_id: r.student_id, kind, event_ref: `web-${crypto.randomUUID()}`, occurred_at: new Date().toISOString() } });
      riders.reload(); onChange();
    } catch (x) { setErr(x); }
  }
  async function status(s: string) {
    setErr(null); setException(false);
    try { await api(`/campus/transport/trips/${trip.id}/status`, { body: { status: s, note: s === "exception" ? note : null } }); setMsg(`Trip marked ${humanize(s)}.`); setCurrent(s); onChange(); } catch (x) { setErr(x); }
  }
  return (
    <section className="card stack" aria-label={`${trip.route} ${trip.direction}`}>
      <div className="filter-bar" style={{ justifyContent: "space-between" }}>
        <h2 className="h4">{trip.route} · {humanize(trip.direction)}</h2>
        <button type="button" className="btn btn-ghost btn-sm" onClick={onClose}>Close</button>
      </div>
      {msg && <p role="status">{msg}</p>}
      {err ? <ApiErrorView error={err} /> : null}
      {riders.loading ? <LoadingState /> : riders.error ? <ApiErrorView error={riders.error} /> : !riders.data?.length ? <EmptyState title="No riders on this route" /> : (
        <div className="table-wrap" tabIndex={0}><table className="data"><caption className="sr-only">Riders</caption>
          <thead><tr><th scope="col">Stop</th><th scope="col">Student</th><th scope="col">Status</th><th scope="col">Record</th></tr></thead>
          <tbody>{riders.data.map((r) => (
            <tr key={r.student_id}>
              <td>{r.stop}{r.pickup_time ? <span className="meta"> · {r.pickup_time}</span> : null}</td>
              <td>{r.student} <span className="meta">{r.admission_no}</span></td>
              <td>{r.last_event === "board" ? "On bus" : r.last_event === "alight" ? "Got off" : <span className="muted">Not yet</span>}</td>
              <td><div className="btn-row">
                <button type="button" className="btn btn-ghost btn-sm" disabled={done || r.last_event === "board"} onClick={() => mark(r, "board")}>Boarded</button>
                <button type="button" className="btn btn-ghost btn-sm" disabled={done || r.last_event !== "board"} onClick={() => mark(r, "alight")}>Got off</button>
              </div></td>
            </tr>))}
          </tbody></table></div>
      )}
      {!done && <div className="btn-row">
        <button type="button" className="btn btn-primary btn-sm" onClick={() => status("completed")}>Complete trip</button>
        <button type="button" className="btn btn-ghost btn-sm" onClick={() => setException(true)}>Report a problem</button>
      </div>}
      <ConfirmDialog open={exception} title="Report a trip problem" confirmLabel="Report" onCancel={() => setException(false)} onConfirm={() => status("exception")}>
        <Field id="tr-note" label="What happened" required>{(a) => <input {...a} className="input" value={note} onChange={(e) => setNote(e.target.value)} />}</Field>
      </ConfirmDialog>
    </section>
  );
}

function Routes({ canAllocate }: { canAllocate: boolean }) {
  const routes = useApi<Route[]>("/campus/transport/routes");
  const [open, setOpen] = useState<string | null>(null);
  if (routes.loading) return <LoadingState />;
  if (routes.error) return <ApiErrorView error={routes.error} onRetry={routes.reload} />;
  if (!routes.data?.length) return <EmptyState title="No routes yet" />;
  return (
    <div className="stack">
      {routes.data.map((r) => (
        <section key={r.id} className="card" aria-label={`Route ${r.code}`}>
          <div className="filter-bar" style={{ justifyContent: "space-between" }}>
            <h2 className="h4">{r.code} · {r.name}</h2>
            <span className="meta">{r.vehicle ?? "No vehicle"} · {r.allocated}/{r.capacity} seats used</span>
          </div>
          <p className="small">{r.stops.map((s) => `${s.name}${s.pickup_time ? ` (${s.pickup_time})` : ""}`).join(" → ") || "No stops"}</p>
          <button type="button" className="btn btn-ghost btn-sm" aria-expanded={open === r.id} onClick={() => setOpen(open === r.id ? null : r.id)}>{open === r.id ? "Hide riders" : "Show riders"}</button>
          {open === r.id && <Riders route={r} canAllocate={canAllocate} onChange={routes.reload} />}
        </section>
      ))}
    </div>
  );
}

function Riders({ route, canAllocate, onChange }: { route: Route; canAllocate: boolean; onChange: () => void }) {
  const riders = useApi<Rider[]>(`/campus/transport/routes/${route.id}/riders`);
  const [student, setStudent] = useState<string | null>(null);
  const [stop, setStop] = useState(route.stops[0]?.id ?? "");
  const [end, setEnd] = useState<Rider | null>(null);
  const [err, setErr] = useState<unknown>(null);
  async function add() {
    setErr(null);
    try { await api("/campus/transport/allocations", { body: { student_id: student, route_id: route.id, stop_id: stop } }); setStudent(null); riders.reload(); onChange(); } catch (x) { setErr(x); }
  }
  async function stopRiding() {
    const r = end!; setEnd(null); setErr(null);
    try { await api(`/campus/transport/allocations/${r.allocation_id}/end`, { body: {} }); riders.reload(); onChange(); } catch (x) { setErr(x); }
  }
  return (
    <div className="stack" style={{ marginTop: 12 }}>
      {err ? <ApiErrorView error={err} /> : null}
      {riders.loading ? <LoadingState /> : !riders.data?.length ? <p className="meta">No students on this route yet.</p> : (
        <ul className="bed-list">{riders.data.map((r) => (
          <li key={r.allocation_id}>{r.student} <span className="meta">{r.admission_no} · {r.stop}</span>
            {canAllocate && <button type="button" className="btn btn-ghost btn-sm" onClick={() => setEnd(r)}>Remove</button>}</li>))}
        </ul>
      )}
      {canAllocate && route.stops.length > 0 && (
        <div className="stack">
          <h3 className="h4">Add a student</h3>
          <StudentFinder selected={student} onPick={setStudent} />
          {student && <div className="filter-bar">
            <label htmlFor={`tr-stop-${route.id}`}>Stop</label>
            <select id={`tr-stop-${route.id}`} className="select" style={{ width: "auto" }} value={stop} onChange={(e) => setStop(e.target.value)}>
              {route.stops.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}
            </select>
            <button type="button" className="btn btn-primary btn-sm" onClick={add}>Add to route</button>
          </div>}
        </div>
      )}
      <ConfirmDialog open={!!end} title={`Remove ${end?.student ?? ""} from ${route.code}`} confirmLabel="Remove" onCancel={() => setEnd(null)} onConfirm={stopRiding}
        body="The seat is freed. Boarding history is kept." />
    </div>
  );
}

function Vehicles() {
  const list = useApi<Vehicle[]>("/campus/transport/vehicles");
  if (list.loading) return <LoadingState />;
  if (list.error) return <ApiErrorView error={list.error} onRetry={list.reload} />;
  if (!list.data?.length) return <EmptyState title="No vehicles yet" />;
  return (
    <div className="table-wrap" tabIndex={0}><table className="data"><caption className="sr-only">Vehicles</caption>
      <thead><tr><th scope="col">Registration</th><th scope="col">Seats</th><th scope="col">Status</th><th scope="col">Compliance</th></tr></thead>
      <tbody>{list.data.map((v) => (
        <tr key={v.id} className={v.compliance_alerts.length ? "row-warn" : undefined}>
          <td>{v.registration_no}</td><td>{v.capacity}</td><td><StatusBadge status={v.status} /></td>
          <td>{v.compliance_alerts.length ? `Check ${v.compliance_alerts.join(" and ")} (missing or expiring within 30 days)` : "OK"}</td>
        </tr>))}
      </tbody></table></div>
  );
}

export default function Page() {
  return <ModuleGate slug="transport"><Transport /></ModuleGate>;
}
