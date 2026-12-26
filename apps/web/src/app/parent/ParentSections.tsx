"use client";

import { useState, type FormEvent } from "react";
import { PortalForms } from "@/components/app/FormFill";
import { KbReader } from "@/components/app/KbReader";
import { LostFound } from "@/components/app/LostFound";
import { AchievementsTab, CheckInTab, TeamsTab, EventsTab, GatePassTab, HealthTab } from "./ParentExtras";
import { Field, StatusBadge, Tabs } from "@/design/components";
import { ApiErrorView, EmptyState, LoadingState } from "@/design/states";
import { api, apiUpload } from "@/lib/api";
import { formatDate, formatDateTime, humanize } from "@/lib/format";
import { useApi } from "@/lib/useApi";

type Att = { percentage: number | null; days: number; absences: string[]; records: { date: string; period: number; status: string }[] };
type Res = { session_id: string; session: string; pct: string | null; sgpa: string | null; rank: number | null; passed: boolean; backlogs: string[]; subjects: Record<string, { grade?: string; total?: number; max?: number; status?: string; credits?: number; inputs?: { component: string; max: number; entered: number | null; code: string | null; moderation: number; counted: number | null }[] }>;
  calculation?: { rules_version: string | null; rounding: string | null; ranking: string | null; pass_pct: number | string | null } };
type Leave = { id: string; student_id: string; from_date: string; to_date: string; days: number; status: string; reason?: string };
type Msg = { id: string; event: string; text: string | null; created_at: string };
type Diary = { id: string; kind: string; title: string; body: string | null; due_date: string | null; requires_ack: boolean; acknowledged: boolean };

const d = (iso: string) => formatDate(`${iso}T00:00:00`);

/** Guardian / student portal sections for one child: attendance, results, homework, leave and messages. */
export function ParentSections({ studentId, on, can, isStudent }: { studentId: string; on: (f: string) => boolean; can: (p: string) => boolean; isStudent: boolean }) {
  const tabs = [
    ...(on("academics.attendance") && can("academics.attendance.read") ? [{ id: "attendance", label: "Attendance" }] : []),
    ...(on("academics.exams") && can("exams.result.read") ? [{ id: "results", label: "Results" }] : []),
    ...(on("academics.diary") && can("academics.diary.read") ? [{ id: "diary", label: "Homework & notes" }] : []),
    ...(on("academics.leave") && can("academics.leave.read") ? [{ id: "leave", label: "Leave" }] : []),
    ...(!isStudent && on("academics.ptm") && can("academics.ptm.read") ? [{ id: "ptm", label: "Meet the teacher" }] : []),
    ...(isStudent && on("academics.attendance") && can("academics.attendance.self_mark") ? [{ id: "checkin", label: "Class check-in" }] : []),
    ...(on("campus.events") && can("campus.event.read") ? [{ id: "events", label: "Events" }] : []),
    ...(on("campus.sports") && can("campus.event.read") ? [{ id: "teams", label: "Teams" }] : []),
    ...(!isStudent && on("campus.gate") && can("campus.gate.pass_request") ? [{ id: "gatepass", label: "Early pickup" }] : []),
    ...(on("studio.forms") && can("studio.form.respond") ? [{ id: "forms", label: "Surveys" }] : []),
    ...(on("student.health") && can("students.checkup.read") ? [{ id: "health", label: "Health checkups" }] : []),
    ...(on("student.portfolio") && can("students.portfolio.read") ? [{ id: "achievements", label: "Achievements" }] : []),
    ...(on("campus.lost_found") && can("campus.lost_found.read") ? [{ id: "lost", label: "Lost & found" }] : []),
    { id: "messages", label: "Messages" },
    ...(on("connect.kb") && can("connect.kb.read") ? [{ id: "help", label: "Help" }] : []),
  ];
  const [tab, setTab] = useState(tabs[0]?.id ?? "messages");
  return (
    <section className="card" aria-labelledby="pp-h">
      <h2 id="pp-h" className="sr-only">{isStudent ? "My school record" : "Your child's school record"}</h2>
      <Tabs tabs={tabs} active={tab} onChange={setTab} label="Portal sections" />
      <div role="tabpanel" id={`panel-${tab}`} aria-labelledby={`tab-${tab}`} style={{ paddingTop: 12 }}>
        {tab === "attendance" && <Attendance id={studentId} />}
        {tab === "results" && <Results id={studentId} reval={on("exams.revaluation") && can("exams.revaluation.request")} />}
        {tab === "diary" && <DiaryTab studentId={studentId} />}
        {tab === "leave" && <LeaveTab id={studentId} canRequest={can("academics.leave.create")} />}
        {tab === "ptm" && <PtmTab studentId={studentId} />}
        {tab === "events" && <EventsTab studentId={studentId} canRegister={can("campus.event.register")} isStudent={isStudent} />}
        {tab === "gatepass" && <GatePassTab studentId={studentId} />}
        {tab === "teams" && <TeamsTab studentId={studentId} canDecide={!isStudent && can("campus.event.register")} />}
        {tab === "forms" && <PortalForms />}
        {tab === "checkin" && <CheckInTab />}
        {tab === "health" && <HealthTab studentId={studentId} />}
        {tab === "achievements" && <AchievementsTab studentId={studentId} />}
        {tab === "help" && <KbReader />}
        {tab === "lost" && <LostFound desk={false} canClaim={can("campus.lost_found.create")} />}
        {tab === "messages" && <Messages />}
      </div>
    </section>
  );
}

function Attendance({ id }: { id: string }) {
  const a = useApi<Att>(`/academics/attendance/students/${id}`);
  if (a.loading) return <LoadingState />;
  if (a.error) return <ApiErrorView error={a.error} onRetry={a.reload} />;
  const x = a.data!;
  const recent = x.records.filter((r) => r.period === 0).slice(0, 14);
  return (
    <div className="stack">
      <div className="s360-kpis">
        <div className={`s360-kpi${x.percentage != null && x.percentage < 75 ? " warn" : ""}`}><div className="meta">Attendance</div><strong>{x.percentage == null ? "—" : `${x.percentage}%`}</strong></div>
        <div className="s360-kpi"><div className="meta">School days recorded</div><strong>{x.days}</strong></div>
        <div className={`s360-kpi${x.absences.length ? " warn" : ""}`}><div className="meta">Days absent</div><strong>{x.absences.length}</strong></div>
      </div>
      {x.percentage != null && x.percentage < 75 && <p className="error-text">Below 75%: this can affect eligibility to sit exams.</p>}
      {!recent.length ? <EmptyState title="No attendance yet" /> : (
        <div className="table-wrap" tabIndex={0}><table className="data"><caption className="sr-only">Recent attendance</caption>
          <thead><tr><th scope="col">Date</th><th scope="col">Status</th></tr></thead>
          <tbody>{recent.map((r) => <tr key={r.date}><td>{d(r.date)}</td><td><StatusBadge status={r.status} /></td></tr>)}</tbody>
        </table></div>
      )}
    </div>
  );
}

type Reval = { id: string; session_id: string; subject_code: string | null; status: string; fee_minor: number };

function Results({ id, reval }: { id: string; reval: boolean }) {
  const r = useApi<Res[]>(`/exams/students/${id}/results`);
  const rv = useApi<Reval[]>(reval ? `/exams/revaluations?student_id=${id}` : null);
  const [err, setErr] = useState<unknown>(null);
  const [msg, setMsg] = useState("");
  async function ask(session: string, code: string) {
    setErr(null); setMsg("");
    try {
      const x = await api<{ fee_minor: number }>(`/exams/sessions/${session}/students/${id}/revaluation`, { body: { subject_code: code } });
      setMsg(`Re-check requested for ${code}.${x.fee_minor ? ` A fee of ₹${(x.fee_minor / 100).toFixed(2)} has been added to your fees.` : ""} The exam office will decide.`); rv.reload();
    } catch (e) { setErr(e); }
  }
  if (r.loading) return <LoadingState />;
  if (r.error) return <ApiErrorView error={r.error} onRetry={r.reload} />;
  if (!r.data?.length) return <EmptyState title="No results published yet">Results appear here on the day the school releases them.</EmptyState>;
  const status = (sid: string, code: string) => rv.data?.find((x) => x.session_id === sid && x.subject_code === code)?.status;
  return (
    <div className="stack">
      {msg && <p role="status" className="next-step">{msg}</p>}
      {err ? <ApiErrorView error={err} /> : null}
      {r.data.map((x) => (
        <article key={x.session_id} className="card">
          <h3 className="h3">{x.session} <StatusBadge status={x.passed ? "passed" : "failed"} /></h3>
          <p>{x.pct != null && <>Percentage <strong>{x.pct}%</strong> · </>}GPA <strong>{x.sgpa ?? "—"}</strong>{x.rank ? <> · Rank <strong>{x.rank}</strong></> : null}{x.backlogs.length ? <span className="error-text"> · To clear: {x.backlogs.join(", ")}</span> : null}</p>
          <div className="table-wrap" tabIndex={0}><table className="data"><caption className="sr-only">Subjects in {x.session}</caption>
            <thead><tr><th scope="col">Subject</th><th scope="col">Marks</th><th scope="col">Grade</th><th scope="col">Result</th>{reval && <th scope="col">Re-check</th>}</tr></thead>
            <tbody>{Object.entries(x.subjects).map(([code, s]) => (
              <tr key={code}><td>{code}</td><td>{s.total ?? "—"}{s.max ? ` / ${s.max}` : ""}</td><td>{s.grade ?? "—"}</td><td>{s.status ? <StatusBadge status={s.status === "pass" ? "passed" : s.status} /> : "—"}</td>
                {reval && <td>{status(x.session_id, code) ? <StatusBadge status={status(x.session_id, code)!} /> : <button type="button" className="btn btn-ghost btn-sm" onClick={() => ask(x.session_id, code)}>Ask for re-check</button>}</td>}</tr>))}
            </tbody></table></div>
          <details className="small">
            <summary>How these marks were worked out</summary>
            <ul className="item-list">{Object.entries(x.subjects).map(([code, s]) => (
              <li key={code}><div><strong>{code}</strong>: {(s.inputs ?? []).map((i) => `${humanize(i.component)} ${i.code ?? i.entered ?? "—"}${i.moderation ? ` ${i.moderation > 0 ? "+" : ""}${i.moderation} moderation` : ""} of ${i.max}`).join(" · ") || "—"}{s.total != null ? ` = ${s.total} / ${s.max}` : ""}</div></li>))}
            </ul>
            {x.calculation && <p className="meta">Pass mark {x.calculation.pass_pct}% · percentages rounded half up to 2 decimals · ties share a rank (1, 2, 2, 4)</p>}
          </details>
        </article>
      ))}
    </div>
  );
}

function DiaryTab({ studentId }: { studentId: string }) {
  const r = useApi<Diary[]>("/academics/diary");
  const [err, setErr] = useState<unknown>(null);
  async function ack(id: string) {
    setErr(null);
    try { await api(`/academics/diary/${id}/ack`, { body: { student_id: studentId } }); r.reload(); } catch (x) { setErr(x); }
  }
  if (r.loading) return <LoadingState />;
  if (r.error) return <ApiErrorView error={r.error} onRetry={r.reload} />;
  if (!r.data?.length) return <EmptyState title="Nothing from teachers yet" />;
  return (
    <>
      {err ? <ApiErrorView error={err} /> : null}
      <ul className="card-list">
        {r.data.map((e) => (
          <li key={e.id} className="card"><strong>{e.title}</strong> <span className="badge badge-info">{humanize(e.kind)}</span>{e.due_date && <span className="meta"> · due {d(e.due_date)}</span>}{e.body && <p>{e.body}</p>}
            {e.requires_ack && (e.acknowledged ? <p className="meta">You acknowledged this.</p> : <button type="button" className="btn btn-primary btn-sm" onClick={() => ack(e.id)}>I have read this</button>)}</li>
        ))}
      </ul>
    </>
  );
}

function LeaveTab({ id, canRequest }: { id: string; canRequest: boolean }) {
  const list = useApi<Leave[]>("/academics/leave");
  const [f, setF] = useState({ from_date: "", to_date: "", reason: "" });
  const [file, setFile] = useState<File | null>(null);
  const [err, setErr] = useState<unknown>(null);
  const [msg, setMsg] = useState("");
  async function submit(e: FormEvent) {
    e.preventDefault(); setErr(null); setMsg("");
    try {
      let evidence_file_id: string | undefined;
      if (file) {
        const fd = new FormData(); fd.append("file", file);
        evidence_file_id = (await apiUpload<{ file_id: string }>("/academics/leave/evidence", fd)).file_id;
      }
      const r = await api<Leave & { requires_principal: boolean }>("/academics/leave", { body: { student_id: id, ...f, to_date: f.to_date || f.from_date, evidence_file_id } });
      setFile(null);
      setMsg(`Leave request sent for ${r.days} day(s). ${r.requires_principal ? "The class teacher and the principal will review it." : "The class teacher will review it."}`);
      setF({ from_date: "", to_date: "", reason: "" }); list.reload();
    } catch (x) { setErr(x); }
  }
  const mine = (list.data ?? []).filter((l) => l.student_id === id);
  return (
    <div className="stack">
      {canRequest && (
        <form onSubmit={submit} className="stack">
          <div className="form-grid">
            <Field id="lv-from" label="From" required>{(a) => <input {...a} className="input" type="date" value={f.from_date} onChange={(e) => setF({ ...f, from_date: e.target.value })} />}</Field>
            <Field id="lv-to" label="To" hint="Leave blank for one day">{(a) => <input {...a} className="input" type="date" min={f.from_date} value={f.to_date} onChange={(e) => setF({ ...f, to_date: e.target.value })} />}</Field>
            <Field id="lv-why" label="Reason" required>{(a) => <input {...a} className="input" value={f.reason} onChange={(e) => setF({ ...f, reason: e.target.value })} maxLength={500} />}</Field>
            <Field id="lv-doc" label="Supporting document" hint="Optional: doctor's note or letter (PDF, PNG or JPEG)">{(a) => <input {...a} className="input" type="file" accept="application/pdf,image/png,image/jpeg" onChange={(e) => setFile(e.target.files?.[0] ?? null)} />}</Field>
          </div>
          {err ? <ApiErrorView error={err} /> : null}
          {msg && <p role="status">{msg}</p>}
          <div className="btn-row"><button type="submit" className="btn btn-primary" disabled={!f.from_date || f.reason.trim().length < 3}>Request leave</button></div>
        </form>
      )}
      {list.loading ? <LoadingState /> : !mine.length ? <p className="meta">No leave requests yet.</p> : (
        <div className="table-wrap" tabIndex={0}><table className="data"><caption className="sr-only">Leave requests</caption>
          <thead><tr><th scope="col">Dates</th><th scope="col">Days</th><th scope="col">Reason</th><th scope="col">Status</th></tr></thead>
          <tbody>{mine.map((l) => <tr key={l.id}><td>{d(l.from_date)} – {d(l.to_date)}</td><td>{l.days}</td><td>{l.reason ?? "—"}</td><td><StatusBadge status={l.status} /></td></tr>)}</tbody>
        </table></div>
      )}
    </div>
  );
}

type PtmChild = { student_id: string; section: string; booked: { id: string; starts_at: string; ends_at: string; teacher: string | null } | null; open: { id: string; starts_at: string; ends_at: string; teacher: string | null }[] };

function PtmTab({ studentId }: { studentId: string }) {
  const r = useApi<PtmChild[]>("/academics/ptm/mine");
  const [err, setErr] = useState<unknown>(null);
  const [msg, setMsg] = useState("");
  async function book(id: string) {
    setErr(null); setMsg("");
    try { await api(`/academics/ptm/slots/${id}/book`, { body: { student_id: studentId } }); setMsg("Booked. The teacher can see your booking."); r.reload(); } catch (x) { setErr(x); r.reload(); }
  }
  if (r.loading) return <LoadingState />;
  if (r.error) return <ApiErrorView error={r.error} onRetry={r.reload} />;
  const c = r.data?.find((x) => x.student_id === studentId);
  if (!c) return <EmptyState title="No class found">Meetings appear once your child is placed in a class.</EmptyState>;
  return (
    <div className="stack">
      {msg && <p role="status" className="next-step">{msg}</p>}
      {err ? <ApiErrorView error={err} /> : null}
      {c.booked ? <p className="card next-step">Your meeting with {c.booked.teacher ?? "the teacher"} is on <strong>{formatDateTime(c.booked.starts_at)}</strong> ({c.section}).</p>
        : !c.open.length ? <EmptyState title="No meeting slots open">The class teacher of {c.section} will open slots before the next meeting day.</EmptyState> : (
          <>
            <p className="meta">Choose one slot for {c.section}.</p>
            <ul className="item-list">{c.open.map((s) => <li key={s.id}><strong>{formatDateTime(s.starts_at)}</strong> <span className="meta">· {s.teacher ?? "Teacher"}</span> <button type="button" className="btn btn-primary btn-sm" onClick={() => book(s.id)}>Book</button></li>)}</ul>
          </>
        )}
    </div>
  );
}

function Messages() {
  const m = useApi<{ items: Msg[] }>("/connect/my-messages");
  if (m.loading) return <LoadingState />;
  if (m.error) return <ApiErrorView error={m.error} onRetry={m.reload} />;
  if (!m.data?.items.length) return <EmptyState title="No messages">Absence alerts, result notices and school messages appear here.</EmptyState>;
  return (
    <ul className="card-list">
      {m.data.items.map((x) => <li key={x.id} className="card"><span className="badge badge-info">{humanize(x.event)}</span> {x.text} <div className="meta">{formatDateTime(x.created_at)}</div></li>)}
    </ul>
  );
}
