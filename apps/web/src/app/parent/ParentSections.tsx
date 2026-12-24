"use client";

import { useState, type FormEvent } from "react";
import { Field, StatusBadge, Tabs } from "@/design/components";
import { ApiErrorView, EmptyState, LoadingState } from "@/design/states";
import { api } from "@/lib/api";
import { formatDate, formatDateTime, humanize } from "@/lib/format";
import { useApi } from "@/lib/useApi";

type Att = { percentage: number | null; days: number; absences: string[]; records: { date: string; period: number; status: string }[] };
type Res = { session_id: string; session: string; pct: string | null; sgpa: string | null; rank: number | null; passed: boolean; backlogs: string[]; subjects: Record<string, { grade?: string; total?: number; max?: number; status?: string; credits?: number }> };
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
    { id: "messages", label: "Messages" },
  ];
  const [tab, setTab] = useState(tabs[0]?.id ?? "messages");
  return (
    <section className="card" aria-labelledby="pp-h">
      <h2 id="pp-h" className="sr-only">{isStudent ? "My school record" : "Your child's school record"}</h2>
      <Tabs tabs={tabs} active={tab} onChange={setTab} label="Portal sections" />
      <div role="tabpanel" id={`panel-${tab}`} aria-labelledby={`tab-${tab}`} style={{ paddingTop: 12 }}>
        {tab === "attendance" && <Attendance id={studentId} />}
        {tab === "results" && <Results id={studentId} />}
        {tab === "diary" && <DiaryTab studentId={studentId} />}
        {tab === "leave" && <LeaveTab id={studentId} canRequest={can("academics.leave.create")} />}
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

function Results({ id }: { id: string }) {
  const r = useApi<Res[]>(`/exams/students/${id}/results`);
  if (r.loading) return <LoadingState />;
  if (r.error) return <ApiErrorView error={r.error} onRetry={r.reload} />;
  if (!r.data?.length) return <EmptyState title="No results published yet">Results appear here on the day the school releases them.</EmptyState>;
  return (
    <div className="stack">
      {r.data.map((x) => (
        <article key={x.session_id} className="card">
          <h3 className="h3">{x.session} <StatusBadge status={x.passed ? "passed" : "failed"} /></h3>
          <p>{x.pct != null && <>Percentage <strong>{x.pct}%</strong> · </>}GPA <strong>{x.sgpa ?? "—"}</strong>{x.rank ? <> · Rank <strong>{x.rank}</strong></> : null}{x.backlogs.length ? <span className="error-text"> · To clear: {x.backlogs.join(", ")}</span> : null}</p>
          <div className="table-wrap" tabIndex={0}><table className="data"><caption className="sr-only">Subjects in {x.session}</caption>
            <thead><tr><th scope="col">Subject</th><th scope="col">Marks</th><th scope="col">Grade</th><th scope="col">Result</th></tr></thead>
            <tbody>{Object.entries(x.subjects).map(([code, s]) => (
              <tr key={code}><td>{code}</td><td>{s.total ?? "—"}{s.max ? ` / ${s.max}` : ""}</td><td>{s.grade ?? "—"}</td><td>{s.status ? <StatusBadge status={s.status === "pass" ? "passed" : s.status} /> : "—"}</td></tr>))}
            </tbody></table></div>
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
  const [err, setErr] = useState<unknown>(null);
  const [msg, setMsg] = useState("");
  async function submit(e: FormEvent) {
    e.preventDefault(); setErr(null); setMsg("");
    try {
      const r = await api<Leave & { requires_principal: boolean }>("/academics/leave", { body: { student_id: id, ...f, to_date: f.to_date || f.from_date } });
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
