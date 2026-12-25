"use client";

import Link from "next/link";
import { use, useState, type FormEvent, type ReactNode } from "react";
import { ModuleGate } from "@/components/app/ModuleGate";
import { ConfirmDialog, Field, PageHead, StatusBadge, Tabs } from "@/design/components";
import { ApiErrorView, EmptyState, LoadingState } from "@/design/states";
import { api } from "@/lib/api";
import { formatDate, formatDateTime, humanize } from "@/lib/format";
import { useSession } from "@/lib/session";
import { useApi } from "@/lib/useApi";

type Paper = { id: string; subject_id: string; subject: string | null; subject_code: string | null; on_date: string; duration_min: number; marks_complete: number; can_enter: boolean };
type Overview = {
  id: string; name: string; exam_type: string; status: string; publish_at: string | null; min_attendance_pct: number; academic_year: string | null;
  sections: { id: string; name: string }[]; components: { key: string; max: number }[]; papers: Paper[];
  registered: number; eligible: number; ineligible: number; entered_by_me: boolean; approved_by_me: boolean;
};
type Subject = { id: string; code: string; name: string; credits: number };
type Result = { student_id: string; full_name: string; admission_no: string; total: number; max: number; pct: string; sgpa: string; rank: number | null; passed: boolean; withheld: boolean; backlogs: string[]; subjects: Record<string, { grade?: string; total?: number; max?: number; status?: string }> };

const STEPS = [
  { key: "draft", label: "Set up papers" }, { key: "registration", label: "Register students" }, { key: "marks_entry", label: "Marks entry" },
  { key: "moderation", label: "Moderation" }, { key: "approved", label: "Approved" }, { key: "published", label: "Published" },
];

function Stepper({ status }: { status: string }) {
  const at = STEPS.findIndex((s) => s.key === status);
  return (
    <ol className="journey" aria-label="Exam progress">
      {STEPS.map((s, i) => (
        <li key={s.key} className={i < at ? "done" : i === at ? "now" : ""} aria-current={i === at ? "step" : undefined}>
          <span className="journey-dot" aria-hidden="true">{i < at ? "✓" : i + 1}</span><span>{s.label}</span>
        </li>
      ))}
    </ol>
  );
}

function Panel({ title, children }: { title: string; children: ReactNode }) {
  return <section className="card next-step stack" aria-labelledby="ns-h"><h2 id="ns-h" className="h3">Next step: {title}</h2>{children}</section>;
}

function Detail({ id }: { id: string }) {
  const { caps } = useSession();
  const can = (p: string) => !!caps?.permissions.includes(p);
  const ov = useApi<Overview>(`/exams/sessions/${id}/overview`);
  const [tab, setTab] = useState("overview");
  if (ov.loading && !ov.data) return <LoadingState />;
  if (ov.error) return <ApiErrorView error={ov.error} onRetry={ov.reload} />;
  const o = ov.data!;
  const tabs = [{ id: "overview", label: "Overview" }, ...(o.registered > 0 ? [{ id: "students", label: "Hall tickets & seating" }] : []), ...(o.status === "published" && can("exams.result.read") ? [{ id: "results", label: "Results" }] : [])];
  return (
    <>
      <PageHead title={o.name} crumbs={[{ href: "/app", label: "Home" }, { href: "/app/exams", label: "Examinations" }, { label: o.name }]}>
        <p className="muted">{humanize(o.exam_type)} · {o.academic_year} · {o.sections.map((s) => s.name).join(", ")} · <StatusBadge status={o.status} /></p>
      </PageHead>
      <Stepper status={o.status} />
      <Tabs tabs={tabs} active={tab} onChange={setTab} label="Exam sections" />
      <div role="tabpanel" id={`panel-${tab}`} aria-labelledby={`tab-${tab}`} className="stack">
        {tab === "overview" && <OverviewTab o={o} can={can} reload={ov.reload} />}
        {tab === "students" && <HallTab o={o} can={can} />}
        {tab === "results" && <ResultsTab id={id} />}
      </div>
    </>
  );
}

type Reg = { id: string; student_id: string; full_name: string | null; admission_no: string | null; eligible: boolean; snapshot: { attendance_pct: string | null; min_pct: number } | null; exception_reason: string | null; hall_ticket_requested: boolean };
type Plan = { rooms: { id: string; code: string; capacity: number; kind: string; busy: boolean }[]; seats: { room: string | null; seat_no: number; full_name: string | null; admission_no: string | null }[]; invigilators: { room: string | null; room_id?: string; user_id?: string; name: string | null }[] };

function HallTab({ o, can }: { o: Overview; can: (p: string) => boolean }) {
  const admin = can("exams.exam.administer");
  const regs = useApi<Reg[]>(`/exams/sessions/${o.id}/registrations`);
  const [paper, setPaper] = useState(o.papers[0]?.id ?? "");
  const [err, setErr] = useState<unknown>(null);
  const [msg, setMsg] = useState("");
  const [exc, setExc] = useState<Reg | null>(null);
  const [reason, setReason] = useState("");
  async function tickets() {
    setErr(null); setMsg("");
    try { const r = await api<{ requested: number; skipped_ineligible: number }>(`/exams/sessions/${o.id}/hall-tickets`, { body: {} }); setMsg(`${r.requested} hall ticket${r.requested === 1 ? "" : "s"} raised${r.skipped_ineligible ? `, ${r.skipped_ineligible} not eligible` : ""}. Approve them under Certificates to issue.`); regs.reload(); } catch (x) { setErr(x); }
  }
  async function allow() {
    const r = exc!; setExc(null); setErr(null);
    try { await api(`/exams/registrations/${r.id}/exception`, { body: { reason } }); setReason(""); setMsg(`${r.full_name ?? "Student"} can now sit the exam.`); regs.reload(); } catch (x) { setErr(x); }
  }
  const list = regs.data ?? [];
  const pending = list.filter((r) => r.eligible && !r.hall_ticket_requested).length;
  return (
    <div className="stack">
      {msg && <p role="status" className="card next-step">{msg}</p>}
      {err ? <ApiErrorView error={err} /> : null}
      <section className="card stack" aria-labelledby="ht-h">
        <h2 id="ht-h" className="h3">Students and hall tickets</h2>
        <p className="meta">{o.eligible} eligible, {o.ineligible} below {o.min_attendance_pct}% attendance. Only eligible students get a hall ticket and a seat.</p>
        {admin && <div className="btn-row"><button type="button" className="btn btn-primary btn-sm" disabled={!pending} onClick={tickets}>Raise hall tickets{pending ? ` (${pending})` : ""}</button></div>}
        {regs.loading ? <LoadingState /> : regs.error ? <ApiErrorView error={regs.error} onRetry={regs.reload} /> : (
          <div className="table-wrap" tabIndex={0}><table className="data"><caption className="sr-only">Registered students</caption>
            <thead><tr><th scope="col">Student</th><th scope="col" className="num">Attendance</th><th scope="col">Eligible</th><th scope="col">Hall ticket</th>{admin && <th scope="col"><span className="sr-only">Action</span></th>}</tr></thead>
            <tbody>{list.map((r) => <tr key={r.id}><td>{r.full_name ?? "—"} <span className="meta">{r.admission_no}</span></td>
              <td className="num">{r.snapshot?.attendance_pct ? `${Number(r.snapshot.attendance_pct).toFixed(1)}%` : "—"}</td>
              <td>{r.eligible ? (r.exception_reason ? <span title={r.exception_reason}>Yes (exception)</span> : "Yes") : <span className="badge badge-warn">No</span>}</td>
              <td>{r.hall_ticket_requested ? "Raised" : "—"}</td>
              {admin && <td>{!r.eligible && <button type="button" className="btn btn-ghost btn-sm" onClick={() => setExc(r)}>Allow</button>}</td>}</tr>)}</tbody>
          </table></div>
        )}
      </section>
      {o.papers.length > 0 && (
        <section className="card stack" aria-labelledby="st-h">
          <h2 id="st-h" className="h3">Seating</h2>
          <div className="filter-bar"><label htmlFor="st-paper">Paper</label>
            <select id="st-paper" className="select" style={{ width: "auto" }} value={paper} onChange={(e) => setPaper(e.target.value)}>{o.papers.map((p) => <option key={p.id} value={p.id}>{p.subject} · {formatDate(p.on_date)}</option>)}</select></div>
          <SeatPlan key={paper} paperId={paper} need={o.eligible} admin={admin} />
        </section>
      )}
      <ConfirmDialog open={!!exc} title="Allow this student to sit the exam?" confirmLabel="Allow" onCancel={() => setExc(null)} onConfirm={allow}
        body={<p>The reason is kept in the audit history. The attendance shortfall stays on record.</p>}>
        <Field id="ex-reason" label="Reason" required>{(a) => <input {...a} className="input" minLength={5} value={reason} onChange={(e) => setReason(e.target.value)} />}</Field>
      </ConfirmDialog>
    </div>
  );
}

function SeatPlan({ paperId, need, admin }: { paperId: string; need: number; admin: boolean }) {
  const plan = useApi<Plan>(`/exams/papers/${paperId}/seating`);
  const [pick, setPick] = useState<string[]>([]);
  const [err, setErr] = useState<unknown>(null);
  async function seat() {
    setErr(null);
    try { await api(`/exams/papers/${paperId}/seating`, { body: { room_ids: pick } }); setPick([]); plan.reload(); } catch (x) { setErr(x); }
  }
  if (plan.loading) return <LoadingState />;
  if (plan.error) return <ApiErrorView error={plan.error} onRetry={plan.reload} />;
  const p = plan.data!;
  const cap = p.rooms.filter((r) => pick.includes(r.id)).reduce((n, r) => n + r.capacity, 0);
  return (
    <div className="stack">
      {admin && (
        <fieldset className="stack"><legend>Rooms ({cap} seats chosen for {need} students)</legend>
          {!p.rooms.length ? <p className="meta">No rooms yet. Add rooms under Setup guide.</p> : (
            <div className="btn-row">{p.rooms.map((r) => <label key={r.id} className="check"><input type="checkbox" disabled={r.busy} checked={pick.includes(r.id)} onChange={(e) => setPick(e.target.checked ? [...pick, r.id] : pick.filter((x) => x !== r.id))} /> {r.code} ({r.capacity}){r.busy ? " · in use" : ""}</label>)}</div>
          )}
          {err ? <ApiErrorView error={err} /> : null}
          <div className="btn-row"><button type="button" className="btn btn-primary btn-sm" disabled={!pick.length || cap < need} onClick={seat}>{p.seats.length ? "Redo seating" : "Seat students"}</button></div>
        </fieldset>
      )}
      {!p.seats.length ? <p className="meta">Nobody is seated for this paper yet.</p> : (
        <div className="table-wrap" tabIndex={0}><table className="data"><caption className="sr-only">Seat plan</caption>
          <thead><tr><th scope="col">Room</th><th scope="col" className="num">Seat</th><th scope="col">Student</th></tr></thead>
          <tbody>{p.seats.map((x) => <tr key={`${x.room}-${x.seat_no}`}><td>{x.room}</td><td className="num">{x.seat_no}</td><td>{x.full_name} <span className="meta">{x.admission_no}</span></td></tr>)}</tbody>
        </table></div>
      )}
      {p.invigilators.length > 0 && <p className="meta">Invigilators: {p.invigilators.map((i) => `${i.name} (${i.room})`).join(", ")}</p>}
      {admin && p.seats.length > 0 && <ExamDesk paperId={paperId} invigilators={p.invigilators} />}
    </div>
  );
}

type DeskCount = { issued: number; return_used: number; return_unused: number; spoiled: number; outstanding: number };
type Desk = { desk_stock: { question_paper: number; answer_booklet: number }; closed_at: string | null; unaccounted_rooms: string[];
  rooms: { room_id: string; room: string; seated: number; question_paper: DeskCount; answer_booklet: DeskCount }[] };
const DESK_ACTIONS: [string, string][] = [["stock_in", "Received at the desk"], ["issue", "Handed to room"], ["return_used", "Returned (used)"], ["return_unused", "Returned (unused)"], ["spoiled", "Spoiled"]];

/** Exam desk: count papers and booklets in, out to each room's invigilator, and back. Closes when all are accounted for. */
function ExamDesk({ paperId, invigilators }: { paperId: string; invigilators: { room: string | null; room_id?: string; user_id?: string; name: string | null }[] }) {
  const desk = useApi<Desk>(`/exams/papers/${paperId}/desk`);
  const [f, setF] = useState({ item: "answer_booklet", action: "stock_in", quantity: "", room_id: "", serial_from: "", serial_to: "" });
  const [why, setWhy] = useState("");
  const [err, setErr] = useState<unknown>(null);
  const handedTo = invigilators.find((i) => i.room_id === f.room_id)?.user_id ?? null;
  async function move(e: FormEvent) {
    e.preventDefault(); setErr(null);
    try {
      await api(`/exams/papers/${paperId}/desk/movements`, { body: { item: f.item, action: f.action, quantity: Number(f.quantity), room_id: f.action === "stock_in" ? null : f.room_id || null, handed_to: f.action === "stock_in" || f.action === "spoiled" ? null : handedTo, serial_from: f.serial_from || null, serial_to: f.serial_to || null } });
      setF({ ...f, quantity: "", serial_from: "", serial_to: "" }); desk.reload();
    } catch (x) { setErr(x); }
  }
  async function close() {
    setErr(null);
    try { await api(`/exams/papers/${paperId}/desk/close`, { body: why ? { explanation: why } : {} }); desk.reload(); } catch (x) { setErr(x); }
  }
  if (desk.loading) return <LoadingState />;
  if (desk.error) return <ApiErrorView error={desk.error} onRetry={desk.reload} />;
  const d = desk.data!;
  return (
    <section className="card stack" aria-labelledby="dk-h">
      <h3 id="dk-h" className="h4">Exam desk</h3>
      <p className="meta">At the desk: {d.desk_stock.question_paper} question papers, {d.desk_stock.answer_booklet} answer booklets.{d.closed_at ? ` Closed ${formatDateTime(d.closed_at)}.` : ""}</p>
      <div className="table-wrap" tabIndex={0}><table className="data"><caption className="sr-only">Room balances</caption>
        <thead><tr><th scope="col">Room</th><th scope="col" className="num">Seated</th><th scope="col" className="num">Papers out</th><th scope="col" className="num">Booklets out</th><th scope="col" className="num">Booklets back</th><th scope="col" className="num">Spoiled</th><th scope="col" className="num">Still in room</th></tr></thead>
        <tbody>{d.rooms.map((r) => <tr key={r.room_id} className={r.answer_booklet.outstanding || r.question_paper.outstanding ? "row-warn" : ""}><td>{r.room}</td><td className="num">{r.seated}</td><td className="num">{r.question_paper.issued}</td><td className="num">{r.answer_booklet.issued}</td><td className="num">{r.answer_booklet.return_used + r.answer_booklet.return_unused}</td><td className="num">{r.answer_booklet.spoiled}</td><td className="num">{r.answer_booklet.outstanding + r.question_paper.outstanding}</td></tr>)}</tbody>
      </table></div>
      {err ? <ApiErrorView error={err} /> : null}
      {!d.closed_at && <>
        <form className="filter-bar" onSubmit={move} aria-label="Record a desk movement">
          <select className="select" aria-label="Item" value={f.item} onChange={(e) => setF({ ...f, item: e.target.value })}><option value="answer_booklet">Answer booklets</option><option value="question_paper">Question papers</option></select>
          <select className="select" aria-label="What happened" value={f.action} onChange={(e) => setF({ ...f, action: e.target.value })}>{DESK_ACTIONS.map(([v, l]) => <option key={v} value={v}>{l}</option>)}</select>
          {f.action !== "stock_in" && <select className="select" aria-label="Room" required value={f.room_id} onChange={(e) => setF({ ...f, room_id: e.target.value })}><option value="">Room…</option>{d.rooms.map((r) => <option key={r.room_id} value={r.room_id}>{r.room}</option>)}</select>}
          <input className="input" style={{ maxWidth: 100 }} type="number" min={1} required aria-label="How many" placeholder="How many" value={f.quantity} onChange={(e) => setF({ ...f, quantity: e.target.value })} />
          <input className="input" style={{ maxWidth: 120 }} aria-label="First serial" placeholder="Serial from" value={f.serial_from} onChange={(e) => setF({ ...f, serial_from: e.target.value })} />
          <input className="input" style={{ maxWidth: 120 }} aria-label="Last serial" placeholder="Serial to" value={f.serial_to} onChange={(e) => setF({ ...f, serial_to: e.target.value })} />
          <button type="submit" className="btn btn-primary btn-sm">Record</button>
        </form>
        {f.action === "issue" && f.room_id && !handedTo && <p className="meta">Assign an invigilator to this room first; papers are handed only to them.</p>}
        <div className="filter-bar">
          {d.unaccounted_rooms.length > 0 && <input className="input" style={{ maxWidth: 360 }} aria-label="Why items are missing" placeholder="Explain what is missing (recorded as an incident)" value={why} onChange={(e) => setWhy(e.target.value)} />}
          <button type="button" className="btn btn-ghost btn-sm" onClick={close}>Close the desk</button>
        </div>
      </>}
    </section>
  );
}

function OverviewTab({ o, can, reload }: { o: Overview; can: (p: string) => boolean; reload: () => void }) {
  const admin = can("exams.exam.administer");
  const [err, setErr] = useState<unknown>(null);
  const [msg, setMsg] = useState("");
  const [busy, setBusy] = useState(false);
  async function act(path: string, body: unknown = {}, done?: (r: unknown) => string) {
    setErr(null); setBusy(true);
    try { const r = await api(path, { body }); setMsg(done ? done(r) : ""); reload(); } catch (x) { setErr(x); } finally { setBusy(false); }
  }
  const total = o.eligible || o.registered;
  return (
    <>
      {msg && <p role="status">{msg}</p>}
      {err ? <ApiErrorView error={err} /> : null}
      {o.status === "draft" && (
        <Panel title="add the papers (one per subject), then open registration">
          {admin && <AddPaper id={o.id} onDone={reload} />}
          {admin && <div className="btn-row"><button type="button" className="btn btn-primary" disabled={busy || !o.papers.length} onClick={() => act(`/exams/sessions/${o.id}/advance`)}>Open registration</button></div>}
        </Panel>
      )}
      {o.status === "registration" && (
        <Panel title="register students, then start marks entry">
          <p>Registered {o.registered} · eligible {o.eligible} · below {o.min_attendance_pct}% attendance {o.ineligible}. Eligibility is frozen at registration.</p>
          {admin && <div className="btn-row">
            <button type="button" className="btn btn-ghost" disabled={busy} onClick={() => act(`/exams/sessions/${o.id}/register`, {}, (r) => `Registered ${(r as { registered: number }).registered} new student(s).`)}>Register students</button>
            <button type="button" className="btn btn-primary" disabled={busy || !o.registered} onClick={() => act(`/exams/sessions/${o.id}/advance`)}>Start marks entry</button>
          </div>}
        </Panel>
      )}
      {o.status === "marks_entry" && (
        <Panel title="teachers enter marks for their subjects">
          <p className="meta">Each subject teacher opens Enter marks. When every paper shows all students complete, close marks entry.</p>
          {admin && <div className="btn-row"><button type="button" className="btn btn-primary" disabled={busy} onClick={() => act(`/exams/sessions/${o.id}/advance`)}>Close marks entry and moderate</button></div>}
        </Panel>
      )}
      {o.status === "moderation" && (
        <Panel title="moderate if needed, then approve the results">
          {can("exams.marks.moderate") && <Moderate o={o} onDone={(m) => { setMsg(m); reload(); }} />}
          {can("exams.result.publish") && (o.entered_by_me
            ? <p className="meta">You entered marks in this exam, so a different person must approve the results.</p>
            : <div className="btn-row"><button type="button" className="btn btn-primary" disabled={busy} onClick={() => act(`/exams/sessions/${o.id}/approve`, {}, () => "Results approved.")}>Approve results</button></div>)}
        </Panel>
      )}
      {o.status === "approved" && can("exams.result.publish") && <Publish id={o.id} onDone={(m) => { setMsg(m); reload(); }} />}
      {o.status === "published" && (
        <Panel title="results are out">
          <p>{o.publish_at && new Date(o.publish_at) > new Date() ? `Scheduled: students and parents see results from ${formatDateTime(o.publish_at)}.` : `Released ${o.publish_at ? formatDateTime(o.publish_at) : ""}. Students and parents can see them in the portal.`}</p>
        </Panel>
      )}
      <section className="card" aria-labelledby="papers-h">
        <h2 id="papers-h" className="h3">Papers</h2>
        <p className="meta">Marking scheme: {o.components.map((c) => `${humanize(c.key)} ${c.max}`).join(" + ")}</p>
        {!o.papers.length ? <EmptyState title="No papers yet">Add one paper per subject.</EmptyState> : (
          <div className="table-wrap" tabIndex={0}><table className="data"><caption className="sr-only">Papers</caption>
            <thead><tr><th scope="col">Subject</th><th scope="col">Date</th><th scope="col">Duration</th><th scope="col">Marks complete</th><th scope="col">Marks</th></tr></thead>
            <tbody>{o.papers.map((p) => (
              <tr key={p.id}>
                <td>{p.subject} <span className="meta">{p.subject_code}</span></td><td>{formatDate(`${p.on_date}T00:00:00`)}</td><td>{p.duration_min} min</td>
                <td>{total ? `${p.marks_complete} / ${total}` : "—"}{total && p.marks_complete >= total ? " ✓" : ""}</td>
                <td>{["marks_entry", "moderation", "approved", "published"].includes(o.status) && (can("exams.marks.read")) ? <Link href={`/app/exams/${o.id}/marks?subject=${p.subject_id}`}>{o.status === "marks_entry" && p.can_enter ? "Enter marks" : "View marks"}</Link> : "—"}</td>
              </tr>))}
            </tbody></table></div>
        )}
      </section>
    </>
  );
}

function AddPaper({ id, onDone }: { id: string; onDone: () => void }) {
  const st = useApi<{ subjects: Subject[] }>("/academics/structure");
  const [f, setF] = useState({ subject_id: "", on_date: "", duration_min: "120" });
  const [err, setErr] = useState<unknown>(null);
  async function add(e: FormEvent) {
    e.preventDefault(); setErr(null);
    try { await api(`/exams/sessions/${id}/papers`, { body: { subject_id: f.subject_id, on_date: f.on_date, duration_min: Number(f.duration_min) } }); setF({ ...f, subject_id: "" }); onDone(); } catch (x) { setErr(x); }
  }
  return (
    <form onSubmit={add} className="stack">
      <div className="form-grid">
        <Field id="ap-sub" label="Subject" required>{(a) => <select {...a} className="select" value={f.subject_id} onChange={(e) => setF({ ...f, subject_id: e.target.value })}><option value="">Choose…</option>{st.data?.subjects.map((s) => <option key={s.id} value={s.id}>{s.name} ({s.code})</option>)}</select>}</Field>
        <Field id="ap-date" label="Exam date" required>{(a) => <input {...a} className="input" type="date" value={f.on_date} onChange={(e) => setF({ ...f, on_date: e.target.value })} />}</Field>
        <Field id="ap-dur" label="Duration (minutes)">{(a) => <input {...a} className="input" type="number" min={15} max={360} value={f.duration_min} onChange={(e) => setF({ ...f, duration_min: e.target.value })} />}</Field>
      </div>
      {err ? <ApiErrorView error={err} /> : null}
      <div className="btn-row"><button type="submit" className="btn btn-ghost" disabled={!f.subject_id || !f.on_date}>Add paper</button></div>
    </form>
  );
}

function Moderate({ o, onDone }: { o: Overview; onDone: (m: string) => void }) {
  const [f, setF] = useState({ subject_id: o.papers[0]?.subject_id ?? "", component: o.components[0]?.key ?? "", delta: "0", reason: "" });
  const [err, setErr] = useState<unknown>(null);
  async function go(e: FormEvent) {
    e.preventDefault(); setErr(null);
    try { const r = await api<{ updated: number }>(`/exams/sessions/${o.id}/moderate`, { body: { ...f, delta: Number(f.delta) } }); onDone(`Moderation applied to ${r.updated} mark(s).`); } catch (x) { setErr(x); }
  }
  return (
    <details>
      <summary>Moderate a paper (optional grace marks or scaling)</summary>
      <form onSubmit={go} className="stack">
        <div className="form-grid">
          <Field id="md-sub" label="Paper">{(a) => <select {...a} className="select" value={f.subject_id} onChange={(e) => setF({ ...f, subject_id: e.target.value })}>{o.papers.map((p) => <option key={p.subject_id} value={p.subject_id}>{p.subject}</option>)}</select>}</Field>
          <Field id="md-comp" label="Component">{(a) => <select {...a} className="select" value={f.component} onChange={(e) => setF({ ...f, component: e.target.value })}>{o.components.map((c) => <option key={c.key} value={c.key}>{humanize(c.key)}</option>)}</select>}</Field>
          <Field id="md-delta" label="Marks to add (−20 to 20)">{(a) => <input {...a} className="input" type="number" min={-20} max={20} value={f.delta} onChange={(e) => setF({ ...f, delta: e.target.value })} />}</Field>
          <Field id="md-reason" label="Reason" required>{(a) => <input {...a} className="input" value={f.reason} onChange={(e) => setF({ ...f, reason: e.target.value })} />}</Field>
        </div>
        {err ? <ApiErrorView error={err} /> : null}
        <div className="btn-row"><button type="submit" className="btn btn-ghost" disabled={f.reason.trim().length < 5}>Apply moderation</button></div>
      </form>
    </details>
  );
}

function Publish({ id, onDone }: { id: string; onDone: (m: string) => void }) {
  const [when, setWhen] = useState("");
  const [open, setOpen] = useState(false);
  const [err, setErr] = useState<unknown>(null);
  async function go() {
    setOpen(false); setErr(null);
    try {
      const r = await api<{ results: number }>(`/exams/sessions/${id}/publish`, { body: { publish_at: when ? new Date(when).toISOString() : null } });
      onDone(`Published ${r.results} result(s).${when ? " Students and parents see them at the scheduled time." : ""}`);
    } catch (x) { setErr(x); }
  }
  return (
    <Panel title="publish the results">
      <Field id="pb-when" label="Release to students and parents at" hint="Leave blank to release now">{(a) => <input {...a} className="input" type="datetime-local" value={when} onChange={(e) => setWhen(e.target.value)} style={{ maxWidth: 280 }} />}</Field>
      {err ? <ApiErrorView error={err} /> : null}
      <div className="btn-row"><button type="button" className="btn btn-primary" onClick={() => setOpen(true)}>{when ? "Schedule results" : "Publish now"}</button></div>
      <ConfirmDialog open={open} title="Publish results?" confirmLabel="Publish" onCancel={() => setOpen(false)} onConfirm={go}
        body={<p>Report cards are frozen as version 1. Later changes go through revaluation and create a new version.</p>} />
    </Panel>
  );
}

function ResultsTab({ id }: { id: string }) {
  const r = useApi<{ items: Result[]; released: boolean }>(`/exams/sessions/${id}/results`);
  if (r.loading) return <LoadingState />;
  if (r.error) return <ApiErrorView error={r.error} onRetry={r.reload} />;
  const items = r.data?.items ?? [];
  if (!items.length) return <EmptyState title="No results">No published results in the classes you can see.</EmptyState>;
  const codes = Object.keys(items[0].subjects);
  const passed = items.filter((x) => x.passed).length;
  return (
    <section className="card stack">
      <div className="s360-kpis">
        <div className="s360-kpi"><div className="meta">Students</div><strong>{items.length}</strong></div>
        <div className="s360-kpi"><div className="meta">Passed</div><strong>{passed}</strong></div>
        <div className={`s360-kpi${items.length - passed ? " warn" : ""}`}><div className="meta">Not passed / withheld</div><strong>{items.length - passed}</strong></div>
        <div className="s360-kpi"><div className="meta">Class average</div><strong>{(items.reduce((a, x) => a + Number(x.pct), 0) / items.length).toFixed(1)}%</strong></div>
      </div>
      <div className="table-wrap" tabIndex={0}><table className="data"><caption className="sr-only">Results</caption>
        <thead><tr><th scope="col">Rank</th><th scope="col">Student</th>{codes.map((c) => <th key={c} scope="col">{c}</th>)}<th scope="col">Total</th><th scope="col">%</th><th scope="col">GPA</th><th scope="col">Result</th></tr></thead>
        <tbody>{items.map((x) => (
          <tr key={x.student_id}>
            <td>{x.rank ?? "—"}</td>
            <td><Link href={`/app/students/${x.student_id}?tab=results`}>{x.full_name}</Link> <span className="meta">{x.admission_no}</span></td>
            {codes.map((c) => <td key={c}>{x.subjects[c]?.grade ?? "—"} <span className="meta">{x.subjects[c]?.total ?? ""}</span></td>)}
            <td>{x.total}/{x.max}</td><td>{x.pct}</td><td>{x.sgpa}</td>
            <td><StatusBadge status={x.withheld ? "withheld" : x.passed ? "passed" : "failed"} />{x.backlogs.length ? <div className="meta">Backlog: {x.backlogs.join(", ")}</div> : null}</td>
          </tr>))}
        </tbody></table></div>
    </section>
  );
}

export default function Page({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  return <ModuleGate slug="exams"><Detail id={id} /></ModuleGate>;
}
