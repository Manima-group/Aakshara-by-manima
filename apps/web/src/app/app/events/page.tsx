"use client";

import { useState } from "react";
import { ModuleGate } from "@/components/app/ModuleGate";
import { StudentFinder } from "@/components/app/StudentFinder";
import { ConfirmDialog, Field, MoneyText, PageHead, StatusBadge, Tabs } from "@/design/components";
import { ApiErrorView, EmptyState, LoadingState } from "@/design/states";
import { api } from "@/lib/api";
import { formatDateTime, humanize } from "@/lib/format";
import { useSession } from "@/lib/session";
import { useApi } from "@/lib/useApi";

type Ev = { id: string; title: string; starts_at: string; status: string; fee_minor: number; seats_left: number; capacity: number; registered: number; requires_permission: boolean };
type Reg = { id: string; student_id: string; student: string; admission_no: string; status: string; paid_minor: number; consent_status: string; consent_at: string | null; can_consent: boolean };
type Club = { id: string; kind: string; name: string; points: number };
type Member = { student_id: string; student: string; admission_no: string; role: string };

function Events() {
  const { caps } = useSession();
  const can = (p: string) => !!caps?.permissions.includes(p);
  const on = (f: string) => caps?.features[f]?.state === "enabled";
  const tabs = [...(on("campus.events") ? [{ id: "events", label: "Events" }] : []), ...(on("campus.sports") ? [{ id: "clubs", label: "Houses, clubs & teams" }] : [])];
  const [tab, setTab] = useState(tabs[0]?.id ?? "events");
  const admin = can("campus.event.administer");
  return (
    <>
      <PageHead title="Events & sports" crumbs={[{ href: "/app", label: "Home" }, { label: "Events & sports" }]}>
        <p className="muted">Plan events with a seat limit and an optional fee, sign students up, and keep house and club points. Cancelling a paid event asks accounts to refund every family that paid.</p>
      </PageHead>
      <Tabs tabs={tabs} active={tab} onChange={setTab} label="Events sections" />
      <div role="tabpanel" id={`panel-${tab}`} aria-labelledby={`tab-${tab}`} className="card stack">
        {tab === "events" && <EventList admin={admin} canRegister={can("campus.event.register")} />}
        {tab === "clubs" && <Clubs admin={admin} />}
      </div>
    </>
  );
}

function EventList({ admin, canRegister }: { admin: boolean; canRegister: boolean }) {
  const list = useApi<Ev[]>("/campus/events");
  const [sel, setSel] = useState<string | null>(null);
  const [adding, setAdding] = useState(false);
  const [f, setF] = useState({ title: "", when: "", capacity: "", fee: "", permission: false });
  const [err, setErr] = useState<unknown>(null);
  const [msg, setMsg] = useState<string | null>(null);
  async function add(e: React.FormEvent) {
    e.preventDefault(); setErr(null);
    try {
      await api("/campus/events", { body: { title: f.title, starts_at: `${f.when}:00+05:30`, capacity: Number(f.capacity), fee_minor: Math.round(parseFloat(f.fee || "0") * 100), requires_permission: f.permission } });
      setAdding(false); setMsg(`“${f.title}” is open for sign-ups.`); setF({ title: "", when: "", capacity: "", fee: "", permission: false }); list.reload();
    } catch (x) { setErr(x); }
  }
  return (
    <>
      {admin && !adding && <div><button type="button" className="btn btn-primary btn-sm" onClick={() => setAdding(true)}>New event</button></div>}
      {adding && (
        <form className="card stack" onSubmit={add} aria-labelledby="ne-h">
          <h2 id="ne-h" style={{ fontSize: 16 }}>New event</h2>
          <div className="grid-2">
            <Field id="ne-title" label="Event" required>{(a) => <input {...a} className="input" minLength={2} value={f.title} onChange={(e) => setF({ ...f, title: e.target.value })} />}</Field>
            <Field id="ne-when" label="Starts" required>{(a) => <input {...a} className="input" type="datetime-local" value={f.when} onChange={(e) => setF({ ...f, when: e.target.value })} />}</Field>
            <Field id="ne-cap" label="Seats" required>{(a) => <input {...a} className="input" type="number" min={1} value={f.capacity} onChange={(e) => setF({ ...f, capacity: e.target.value })} />}</Field>
            <Field id="ne-fee" label="Fee per student (₹)" hint="Leave empty for a free event. The fee is added to the student's account.">{(a) => <input {...a} className="input" type="number" min={0} step="0.01" value={f.fee} onChange={(e) => setF({ ...f, fee: e.target.value })} />}</Field>
          </div>
          <label className="radio-row"><input type="checkbox" checked={f.permission} onChange={(e) => setF({ ...f, permission: e.target.checked })} /> Needs a parent&apos;s permission</label>
          {err ? <ApiErrorView error={err} /> : null}
          <div className="btn-row"><button type="submit" className="btn btn-primary btn-sm">Open for sign-ups</button><button type="button" className="btn btn-ghost btn-sm" onClick={() => setAdding(false)}>Cancel</button></div>
        </form>
      )}
      {msg && <p role="status" className="card next-step">{msg}</p>}
      {list.loading ? <LoadingState /> : list.error ? <ApiErrorView error={list.error} onRetry={list.reload} /> : !list.data?.length ? <EmptyState title="No upcoming events" /> : (
        <div className="table-wrap" tabIndex={0}><table className="data"><caption className="sr-only">Events</caption>
          <thead><tr><th scope="col">Event</th><th scope="col">When</th><th scope="col" className="num">Signed up</th><th scope="col" className="num">Fee</th><th scope="col">Status</th></tr></thead>
          <tbody>{list.data.map((e) => (
            <tr key={e.id} className={e.seats_left === 0 ? "row-warn" : undefined}>
              <td><button type="button" className="linklike" aria-expanded={sel === e.id} onClick={() => setSel(sel === e.id ? null : e.id)}>{e.title}</button>{e.requires_permission ? <div className="meta">parent permission needed</div> : null}</td>
              <td>{formatDateTime(e.starts_at)}</td>
              <td className="num">{e.registered} of {e.capacity}{e.seats_left === 0 ? <div className="meta">full</div> : null}</td>
              <td className="num">{e.fee_minor ? <MoneyText minor={e.fee_minor} /> : "Free"}</td>
              <td><StatusBadge status={e.status} /></td>
            </tr>))}
          </tbody></table></div>
      )}
      {sel && list.data && <EventPanel ev={list.data.find((x) => x.id === sel)!} admin={admin} canRegister={canRegister} onChange={list.reload} onCancelled={(m) => { setSel(null); setMsg(m); list.reload(); }} />}
    </>
  );
}

function EventPanel({ ev, admin, canRegister, onChange, onCancelled }: { ev: Ev; admin: boolean; canRegister: boolean; onChange: () => void; onCancelled: (m: string) => void }) {
  const regs = useApi<Reg[]>(`/campus/events/${ev.id}/registrations`);
  const [student, setStudent] = useState<string | null>(null);
  const [cancelOpen, setCancelOpen] = useState(false);
  const [reason, setReason] = useState("");
  const [err, setErr] = useState<unknown>(null);
  async function signUp() {
    if (!student) return; setErr(null);
    try { await api(`/campus/events/${ev.id}/registrations`, { body: { student_id: student } }); setStudent(null); regs.reload(); onChange(); } catch (x) { setErr(x); }
  }
  async function cancel() {
    setErr(null);
    try { const r = await api<{ charges_cancelled: number }>(`/campus/events/${ev.id}/cancel`, { body: { reason } }); setCancelOpen(false); onCancelled(`“${ev.title}” cancelled.${r.charges_cancelled ? ` Event fees for ${r.charges_cancelled} student${r.charges_cancelled === 1 ? "" : "s"} sent to accounts: unpaid fees are cancelled and paid ones wait for a refund decision.` : ""}`); } catch (x) { setErr(x); }
  }
  async function decide(r: Reg, decision: "give" | "decline") {
    setErr(null);
    try { await api(`/campus/events/${ev.id}/registrations/${r.id}/consent`, { body: { decision } }); regs.reload(); onChange(); } catch (x) { setErr(x); }
  }
  if (!ev) return null;
  return (
    <section className="card stack" aria-labelledby="ep-h">
      <div className="filter-bar">
        <h2 id="ep-h" style={{ fontSize: 18, margin: 0, flex: 1 }}>{ev.title}</h2>
        {admin && ev.status !== "cancelled" && <button type="button" className="btn btn-ghost btn-sm" onClick={() => setCancelOpen(true)}>Cancel event</button>}
      </div>
      <p className="meta">{formatDateTime(ev.starts_at)} · {ev.seats_left} seat{ev.seats_left === 1 ? "" : "s"} left{ev.fee_minor ? " · paid event" : ""}</p>
      {canRegister && ev.status === "open" && ev.seats_left > 0 && (
        <div className="stack">
          <StudentFinder selected={student} onPick={setStudent} />
          <div><button type="button" className="btn btn-primary btn-sm" disabled={!student} onClick={signUp}>Sign up selected student</button></div>
        </div>
      )}
      {err ? <ApiErrorView error={err} /> : null}
      {regs.loading || !regs.data ? (regs.error ? <ApiErrorView error={regs.error} /> : <LoadingState />) : !regs.data.length ? <p className="meta">No one has signed up yet.</p> : (
        <div className="table-wrap" tabIndex={0}><table className="data"><caption className="sr-only">Signed up</caption>
          <thead><tr><th scope="col">Student</th><th scope="col">Admission no.</th><th scope="col">Status</th>{ev.requires_permission ? <th scope="col">Parent permission</th> : null}</tr></thead>
          <tbody>{regs.data.map((r) => <tr key={r.id}><td>{r.student}</td><td>{r.admission_no}</td><td><StatusBadge status={r.status} /></td>
            {ev.requires_permission ? <td>{r.can_consent ? (
              <span className="filter-bar"><button type="button" className="btn btn-primary btn-sm" onClick={() => decide(r, "give")}>Give permission</button>
                <button type="button" className="btn btn-ghost btn-sm" onClick={() => decide(r, "decline")}>Decline</button></span>
            ) : <>{r.consent_status === "given" ? "Given" : r.consent_status === "declined" ? "Declined" : r.consent_status === "pending" ? "Waiting for parent" : "Not needed"}{r.consent_at ? <div className="meta">{formatDateTime(r.consent_at)}</div> : null}</>}</td> : null}
          </tr>)}</tbody>
        </table></div>
      )}
      <ConfirmDialog open={cancelOpen} title={`Cancel “${ev.title}”?`} confirmLabel="Cancel event" destructive onConfirm={cancel} onCancel={() => setCancelOpen(false)}
        body={ev.fee_minor ? "Unpaid event fees are cancelled. Fees already paid go to accounts as refund requests for approval." : "Everyone signed up will see that it is cancelled."}>
        <Field id="ep-reason" label="Reason" required>{(a) => <input {...a} className="input" minLength={3} value={reason} onChange={(e) => setReason(e.target.value)} />}</Field>
      </ConfirmDialog>
    </section>
  );
}

function Clubs({ admin }: { admin: boolean }) {
  const list = useApi<Club[]>("/campus/clubs");
  const [sel, setSel] = useState<Club | null>(null);
  const [f, setF] = useState({ kind: "house", name: "" });
  const [err, setErr] = useState<unknown>(null);
  async function add(e: React.FormEvent) {
    e.preventDefault(); setErr(null);
    try { await api("/campus/clubs", { body: f }); setF({ ...f, name: "" }); list.reload(); } catch (x) { setErr(x); }
  }
  const houses = (list.data ?? []).filter((c) => c.kind === "house");
  return (
    <>
      {houses.length > 0 && (
        <div className="kpi-grid">{houses.map((h, i) => (
          <div key={h.id} className={`card ${i === 0 ? "next-step" : ""}`}><div className="meta">{i === 0 ? "Leading house" : "House"}</div><strong>{h.name}</strong><div style={{ fontSize: 24 }}>{h.points} pts</div></div>
        ))}</div>
      )}
      {admin && (
        <form className="filter-bar" onSubmit={add} aria-label="Add house, club or team">
          <label htmlFor="cl-kind">Add a</label>
          <select id="cl-kind" className="input" style={{ maxWidth: 140 }} value={f.kind} onChange={(e) => setF({ ...f, kind: e.target.value })}><option value="house">House</option><option value="club">Club</option><option value="team">Team</option></select>
          <label htmlFor="cl-name">named</label>
          <input id="cl-name" className="input" style={{ maxWidth: 240 }} required minLength={2} value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} />
          <button type="submit" className="btn btn-primary btn-sm">Add</button>
        </form>
      )}
      {err ? <ApiErrorView error={err} /> : null}
      {list.loading ? <LoadingState /> : list.error ? <ApiErrorView error={list.error} onRetry={list.reload} /> : !list.data?.length ? <EmptyState title="No houses, clubs or teams yet" /> : (
        <div className="table-wrap" tabIndex={0}><table className="data"><caption className="sr-only">Houses, clubs and teams</caption>
          <thead><tr><th scope="col">Name</th><th scope="col">Kind</th><th scope="col" className="num">Points</th></tr></thead>
          <tbody>{list.data.map((c) => <tr key={c.id}><td><button type="button" className="linklike" aria-expanded={sel?.id === c.id} onClick={() => setSel(sel?.id === c.id ? null : c)}>{c.name}</button></td><td>{humanize(c.kind)}</td><td className="num">{c.points}</td></tr>)}</tbody>
        </table></div>
      )}
      {sel && <ClubPanel club={sel} admin={admin} onChange={list.reload} />}
    </>
  );
}

function ClubPanel({ club, admin, onChange }: { club: Club; admin: boolean; onChange: () => void }) {
  const members = useApi<Member[]>(`/campus/clubs/${club.id}/members`);
  const [student, setStudent] = useState<string | null>(null);
  const [pts, setPts] = useState({ points: "", reason: "" });
  const [err, setErr] = useState<unknown>(null);
  const [msg, setMsg] = useState<string | null>(null);
  const run = async (fn: () => Promise<unknown>, done: string) => { setErr(null); setMsg(null); try { await fn(); setMsg(done); members.reload(); onChange(); } catch (x) { setErr(x); } };
  return (
    <section className="card stack" aria-labelledby="cp-h">
      <h2 id="cp-h" style={{ fontSize: 18, margin: 0 }}>{club.name} <span className="meta">{humanize(club.kind)}</span></h2>
      {admin && (
        <>
          <StudentFinder selected={student} onPick={setStudent} />
          <div><button type="button" className="btn btn-primary btn-sm" disabled={!student} onClick={() => run(() => api(`/campus/clubs/${club.id}/members`, { body: { student_id: student } }), "Member added.").then(() => setStudent(null))}>Add selected student</button></div>
          <form className="filter-bar" onSubmit={(e) => { e.preventDefault(); run(() => api(`/campus/clubs/${club.id}/points`, { body: { points: Number(pts.points), reason: pts.reason } }), "Points recorded.").then(() => setPts({ points: "", reason: "" })); }}>
            <label htmlFor="cp-pts">Points (+/−)</label><input id="cp-pts" className="input" style={{ maxWidth: 100 }} type="number" required min={-1000} max={1000} value={pts.points} onChange={(e) => setPts({ ...pts, points: e.target.value })} />
            <label htmlFor="cp-why">For</label><input id="cp-why" className="input" style={{ maxWidth: 260 }} required minLength={2} value={pts.reason} onChange={(e) => setPts({ ...pts, reason: e.target.value })} />
            <button type="submit" className="btn btn-ghost btn-sm">Record points</button>
          </form>
        </>
      )}
      {msg && <p role="status" className="meta">{msg}</p>}
      {err ? <ApiErrorView error={err} /> : null}
      {members.loading || !members.data ? (members.error ? <ApiErrorView error={members.error} /> : <LoadingState />) : !members.data.length ? <p className="meta">No members yet.</p> : (
        <div className="table-wrap" tabIndex={0}><table className="data"><caption className="sr-only">Members</caption>
          <thead><tr><th scope="col">Student</th><th scope="col">Admission no.</th><th scope="col">Role</th></tr></thead>
          <tbody>{members.data.map((m) => <tr key={m.student_id}><td>{m.student}</td><td>{m.admission_no}</td><td>{humanize(m.role)}</td></tr>)}</tbody>
        </table></div>
      )}
      {club.kind !== "house" && members.data && <TeamSessions club={club} members={members.data} />}
    </section>
  );
}

type Sess = { id: string; kind: string; title: string; starts_at: string; venue: string; opponent: string | null; competition: string | null; away: boolean; status: string; result: string | null; members?: { student_id: string; attendance: string | null; travel_consent: string }[] };

/** Training and fixtures for a team or club: the coach or a sports administrator runs them. */
function TeamSessions({ club, members }: { club: Club; members: Member[] }) {
  const list = useApi<Sess[]>(`/campus/clubs/${club.id}/sessions`);
  const [open, setOpen] = useState<string | null>(null);
  const [f, setF] = useState({ kind: "training", title: "", when: "", venue: "", opponent: "", competition: "", away: false });
  const [err, setErr] = useState<unknown>(null);
  async function add(e: React.FormEvent) {
    e.preventDefault(); setErr(null);
    try { await api(`/campus/clubs/${club.id}/sessions`, { body: { kind: f.kind, title: f.title, starts_at: `${f.when}:00+05:30`, venue: f.venue, opponent: f.opponent || null, competition: f.competition || null, away: f.kind === "fixture" && f.away } }); setF({ ...f, title: "", opponent: "", competition: "" }); list.reload(); } catch (x) { setErr(x); }
  }
  return (
    <div className="stack">
      <h3 style={{ fontSize: 15, margin: 0 }}>Training and fixtures</h3>
      <form className="filter-bar" onSubmit={add} aria-label="Schedule a session">
        <select aria-label="Kind" className="input" style={{ maxWidth: 130 }} value={f.kind} onChange={(e) => setF({ ...f, kind: e.target.value })}><option value="training">Training</option><option value="fixture">Fixture</option></select>
        <input aria-label="Title" placeholder="Title" className="input" style={{ maxWidth: 200 }} required minLength={2} value={f.title} onChange={(e) => setF({ ...f, title: e.target.value })} />
        <input aria-label="When" className="input" style={{ maxWidth: 210 }} type="datetime-local" required value={f.when} onChange={(e) => setF({ ...f, when: e.target.value })} />
        <input aria-label="Venue" placeholder="Venue" className="input" style={{ maxWidth: 160 }} required minLength={2} value={f.venue} onChange={(e) => setF({ ...f, venue: e.target.value })} />
        {f.kind === "fixture" && <><input aria-label="Opponent" placeholder="Opponent" className="input" style={{ maxWidth: 160 }} value={f.opponent} onChange={(e) => setF({ ...f, opponent: e.target.value })} />
          <input aria-label="Competition" placeholder="Competition" className="input" style={{ maxWidth: 160 }} value={f.competition} onChange={(e) => setF({ ...f, competition: e.target.value })} />
          <label><input type="checkbox" checked={f.away} onChange={(e) => setF({ ...f, away: e.target.checked })} /> Away (needs parent consent to travel)</label></>}
        <button type="submit" className="btn btn-ghost btn-sm">Schedule</button>
      </form>
      {err ? <ApiErrorView error={err} /> : null}
      {list.loading ? <LoadingState /> : list.error ? <ApiErrorView error={list.error} /> : !list.data?.length ? <p className="meta">Nothing scheduled.</p> : (
        <ul className="item-list">{list.data.map((x) => (
          <li key={x.id} style={{ flexWrap: "wrap" }}><div style={{ flex: 1 }}><strong>{x.title}</strong> <span className="meta">{humanize(x.kind)} · {formatDateTime(x.starts_at)} · {x.venue}{x.opponent ? ` · vs ${x.opponent}` : ""}{x.away ? " · away" : ""}{x.result ? ` · ${x.result}` : ""}</span></div>
            <StatusBadge status={x.status} /><button type="button" className="btn btn-ghost btn-sm" aria-expanded={open === x.id} onClick={() => setOpen(open === x.id ? null : x.id)}>{open === x.id ? "Close" : "Open"}</button>
            {open === x.id && <SessionPanel id={x.id} members={members} onChange={list.reload} />}</li>))}
        </ul>
      )}
    </div>
  );
}

function SessionPanel({ id, members, onChange }: { id: string; members: Member[]; onChange: () => void }) {
  const s = useApi<Sess>(`/campus/sessions/${id}`);
  const [marks, setMarks] = useState<Record<string, string>>({});
  const [result, setResult] = useState("");
  const [award, setAward] = useState({ student_id: "", title: "", level: "inter_school" });
  const [err, setErr] = useState<unknown>(null);
  const [msg, setMsg] = useState<string | null>(null);
  const name = (sid: string) => members.find((m) => m.student_id === sid)?.student ?? sid;
  const run = async (fn: () => Promise<unknown>, done: string) => { setErr(null); setMsg(null); try { await fn(); setMsg(done); s.reload(); onChange(); } catch (x) { setErr(x); } };
  if (s.loading || !s.data) return s.error ? <ApiErrorView error={s.error} /> : <LoadingState />;
  const d = s.data;
  return (
    <div className="card stack" style={{ width: "100%" }}>
      {msg && <p role="status" className="meta">{msg}</p>}
      {err ? <ApiErrorView error={err} /> : null}
      <div className="table-wrap" tabIndex={0}><table className="data"><caption className="sr-only">Attendance</caption>
        <thead><tr><th scope="col">Student</th>{d.away && <th scope="col">Travel consent</th>}<th scope="col">Attendance</th></tr></thead>
        <tbody>{(d.members ?? []).map((m) => <tr key={m.student_id}><td>{name(m.student_id)}</td>{d.away && <td><StatusBadge status={m.travel_consent} /></td>}
          <td><select aria-label={`Attendance for ${name(m.student_id)}`} className="input" style={{ maxWidth: 140 }} value={marks[m.student_id] ?? m.attendance ?? ""} onChange={(e) => setMarks({ ...marks, [m.student_id]: e.target.value })}><option value="">Not marked</option><option value="present">Present</option><option value="absent">Absent</option><option value="excused">Excused</option></select></td></tr>)}</tbody>
      </table></div>
      {d.status === "scheduled" && <div><button type="button" className="btn btn-ghost btn-sm" disabled={!Object.keys(marks).length} onClick={() => run(() => api(`/campus/sessions/${id}/attendance`, { body: { marks: Object.entries(marks).filter(([, v]) => v).map(([student_id, status]) => ({ student_id, status })) } }), "Attendance saved.")}>Save attendance</button></div>}
      {d.kind === "fixture" && d.status === "scheduled" && (
        <form className="filter-bar" onSubmit={(e) => { e.preventDefault(); run(() => api(`/campus/sessions/${id}/result`, { body: { result, achievements: award.student_id && award.title ? [award] : [] } }), "Result recorded. Awards wait for a second person in the student's achievements."); }}>
          <input aria-label="Result" placeholder="Result, e.g. Won 2-1" className="input" style={{ maxWidth: 200 }} required minLength={2} value={result} onChange={(e) => setResult(e.target.value)} />
          <select aria-label="Award to" className="input" style={{ maxWidth: 180 }} value={award.student_id} onChange={(e) => setAward({ ...award, student_id: e.target.value })}><option value="">No award</option>{(d.members ?? []).filter((m) => m.attendance === "present").map((m) => <option key={m.student_id} value={m.student_id}>{name(m.student_id)}</option>)}</select>
          {award.student_id && <input aria-label="Award" placeholder="Award, e.g. Player of the match" className="input" style={{ maxWidth: 220 }} required minLength={3} value={award.title} onChange={(e) => setAward({ ...award, title: e.target.value })} />}
          <button type="submit" className="btn btn-primary btn-sm">Record result</button>
        </form>)}
    </div>
  );
}

export default function Page() {
  return <ModuleGate slug="events"><Events /></ModuleGate>;
}
