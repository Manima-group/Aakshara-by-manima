"use client";

import { type FormEvent, useState } from "react";
import { ModuleGate } from "@/components/app/ModuleGate";
import { StudentFinder } from "@/components/app/StudentFinder";
import { ConfirmDialog, Field, PageHead, StatusBadge, Tabs } from "@/design/components";
import { ApiErrorView, EmptyState, LoadingState } from "@/design/states";
import { api } from "@/lib/api";
import { formatDateTime } from "@/lib/format";
import { useSession } from "@/lib/session";
import { useApi } from "@/lib/useApi";

type Year = { id: string; code: string; status: string };
type Subject = { id: string; code: string; name: string; credits: number; semester: number | null; program_id: string | null };
type Reg = { id: string; subject: string; subject_code: string; credits: number; semester: number; attempt: number; status: string };
type Transfer = { id: string; full_name: string | null; admission_no: string | null; source_institution: string; source_course: string; credits: number; equivalent: string | null; status: string; requested_by_me: boolean; created_at: string };
type Transcript = { sessions: { session: string; sgpa: string | null; credits_attempted: number; credits_earned: number; backlogs: string[]; passed: boolean }[]; cgpa: string | null; credits_earned: number };
type Audit = { program: string | null; credits_required: number | null; credits_earned: number; cgpa: string | null; open_backlogs: string[]; eligible: boolean; shortfall: number };
type Reval = { id: string; session: string | null; full_name: string | null; admission_no: string | null; subject: string | null; subject_code: string | null; status: string; fee_minor: number; created_at: string };

function Credits() {
  const { caps } = useSession();
  const can = (p: string) => !!caps?.permissions.includes(p);
  const on = (f: string) => caps?.features[f]?.state === "enabled";
  const tabs = [
    { id: "student", label: "Student credits" },
    { id: "transfers", label: "Credit transfers" },
    ...(on("exams.revaluation") && can("exams.revaluation.read") ? [{ id: "reval", label: "Revaluation" }] : []),
  ];
  const [tab, setTab] = useState("student");
  return (
    <>
      <PageHead title="Credits & records" crumbs={[{ href: "/app", label: "Home" }, { label: "Credits & records" }]}>
        <p className="muted">Course registration with prerequisite and seat checks, credit transfer from other institutions, transcripts and the graduation audit. A transfer is approved by someone other than the person who raised it.</p>
      </PageHead>
      <section className="card">
        <Tabs tabs={tabs} active={tab} onChange={setTab} label="Credit sections" />
        <div role="tabpanel" id={`panel-${tab}`} aria-labelledby={`tab-${tab}`} className="stack" style={{ paddingTop: 12 }}>
          {tab === "student" && <StudentCredits can={can} exams={on("academics.exams")} />}
          {tab === "transfers" && <Transfers can={can} />}
          {tab === "reval" && <Revaluations can={can} />}
        </div>
      </section>
    </>
  );
}

function StudentCredits({ can, exams }: { can: (p: string) => boolean; exams: boolean }) {
  const [sid, setSid] = useState<string | null>(null);
  return (
    <>
      <StudentFinder selected={sid} onPick={setSid} />
      {!sid ? <p className="meta">Find a student to see their courses, credits and graduation status.</p> : <StudentRecord key={sid} sid={sid} can={can} exams={exams} />}
    </>
  );
}

function StudentRecord({ sid, can, exams }: { sid: string; can: (p: string) => boolean; exams: boolean }) {
  const regs = useApi<Reg[]>(`/academics/course-registrations?student_id=${sid}`);
  const st = useApi<{ subjects: Subject[] }>(can("academics.structure.read") ? "/academics/structure" : null);
  const years = useApi<Year[]>(can("academics.structure.read") ? "/academics/years" : null);
  const tr = useApi<Transcript>(exams && can("exams.result.read") ? `/exams/students/${sid}/transcript` : null);
  const au = useApi<Audit>(exams && can("exams.exam.read") ? `/exams/students/${sid}/graduation-audit` : null);
  const admin = can("academics.credits.administer");
  const [f, setF] = useState({ subject_id: "", academic_year_id: "", semester: "1" });
  const [t, setT] = useState({ source_institution: "", source_course: "", credits: "3", equivalent_subject_id: "" });
  const [err, setErr] = useState<unknown>(null);
  const [msg, setMsg] = useState("");
  const yearId = f.academic_year_id || years.data?.find((y) => y.status === "active")?.id || "";
  async function register(e: FormEvent) {
    e.preventDefault(); setErr(null); setMsg("");
    try { const r = await api<{ attempt: number }>("/academics/course-registrations", { body: { student_id: sid, subject_id: f.subject_id, academic_year_id: yearId, semester: Number(f.semester) } }); setMsg(r.attempt > 1 ? `Registered (attempt ${r.attempt}).` : "Registered."); regs.reload(); } catch (x) { setErr(x); }
  }
  async function drop(r: Reg) {
    setErr(null); setMsg("");
    try { await api(`/academics/course-registrations/${r.id}/drop`, { body: {} }); setMsg(`${r.subject_code} dropped.`); regs.reload(); } catch (x) { setErr(x); }
  }
  async function transfer(e: FormEvent) {
    e.preventDefault(); setErr(null); setMsg("");
    try { await api("/academics/credit-transfers", { body: { student_id: sid, source_institution: t.source_institution, source_course: t.source_course, credits: Number(t.credits), equivalent_subject_id: t.equivalent_subject_id || null } }); setMsg("Credit transfer raised. Someone else approves it under Credit transfers."); setT({ source_institution: "", source_course: "", credits: "3", equivalent_subject_id: "" }); } catch (x) { setErr(x); }
  }
  const subjects = st.data?.subjects ?? [];
  return (
    <div className="stack">
      {msg && <p role="status" className="next-step">{msg}</p>}
      {err ? <ApiErrorView error={err} /> : null}
      {au.data && (
        <div className={`card ${au.data.eligible ? "next-step" : ""}`}>
          <h2 className="h3">Graduation audit {au.data.program ? `· ${au.data.program}` : ""}</h2>
          <p>{au.data.credits_earned} of {au.data.credits_required ?? "—"} credits earned · CGPA {au.data.cgpa ?? "—"}</p>
          <p>{au.data.eligible ? <strong>Eligible to graduate.</strong> : <>Not yet eligible: {au.data.shortfall ? `${au.data.shortfall} credits short` : ""}{au.data.open_backlogs.length ? `${au.data.shortfall ? "; " : ""}backlogs to clear ${au.data.open_backlogs.join(", ")}` : ""}.</>}</p>
        </div>
      )}
      <section aria-labelledby="cr-reg">
        <h2 id="cr-reg" className="h3">Registered courses</h2>
        {regs.loading ? <LoadingState /> : regs.error ? <ApiErrorView error={regs.error} onRetry={regs.reload} /> : !regs.data?.length ? <p className="meta">No course registrations yet.</p> : (
          <div className="table-wrap" tabIndex={0}><table className="data"><caption className="sr-only">Registered courses</caption>
            <thead><tr><th scope="col">Sem</th><th scope="col">Course</th><th scope="col" className="num">Credits</th><th scope="col">Attempt</th><th scope="col">Status</th>{admin && <th scope="col"><span className="sr-only">Action</span></th>}</tr></thead>
            <tbody>{regs.data.map((r) => <tr key={r.id}><td>{r.semester}</td><td>{r.subject_code} {r.subject}</td><td className="num">{r.credits}</td><td>{r.attempt}</td><td><StatusBadge status={r.status} /></td>
              {admin && <td>{r.status === "registered" && <button type="button" className="btn btn-ghost btn-sm" onClick={() => drop(r)}>Drop</button>}</td>}</tr>)}</tbody>
          </table></div>
        )}
      </section>
      {admin && subjects.length > 0 && (
        <div className="grid-2">
          <form className="card stack" aria-labelledby="cr-new" onSubmit={register}>
            <h2 id="cr-new" className="h3">Register a course</h2>
            <div className="form-grid">
              <Field id="cr-sub" label="Course" required>{(a) => <select {...a} className="select" value={f.subject_id} onChange={(e) => { const s = subjects.find((x) => x.id === e.target.value); setF({ ...f, subject_id: e.target.value, semester: String(s?.semester ?? f.semester) }); }}><option value="">Choose</option>{subjects.map((s) => <option key={s.id} value={s.id}>{s.code} {s.name} ({s.credits} cr)</option>)}</select>}</Field>
              <Field id="cr-year" label="Academic year" required>{(a) => <select {...a} className="select" value={yearId} onChange={(e) => setF({ ...f, academic_year_id: e.target.value })}>{(years.data ?? []).map((y) => <option key={y.id} value={y.id}>{y.code}</option>)}</select>}</Field>
              <Field id="cr-sem" label="Semester" required>{(a) => <input {...a} className="input" type="number" min={1} max={12} value={f.semester} onChange={(e) => setF({ ...f, semester: e.target.value })} />}</Field>
            </div>
            <div className="btn-row"><button type="submit" className="btn btn-primary btn-sm" disabled={!f.subject_id || !yearId}>Register</button></div>
          </form>
          <form className="card stack" aria-labelledby="ct-new" onSubmit={transfer}>
            <h2 id="ct-new" className="h3">Transfer credit from another institution</h2>
            <div className="form-grid">
              <Field id="ct-inst" label="Institution" required>{(a) => <input {...a} className="input" maxLength={200} value={t.source_institution} onChange={(e) => setT({ ...t, source_institution: e.target.value })} />}</Field>
              <Field id="ct-course" label="Course taken" required>{(a) => <input {...a} className="input" maxLength={200} value={t.source_course} onChange={(e) => setT({ ...t, source_course: e.target.value })} />}</Field>
              <Field id="ct-cr" label="Credits" required>{(a) => <input {...a} className="input" type="number" min={1} max={40} value={t.credits} onChange={(e) => setT({ ...t, credits: e.target.value })} />}</Field>
              <Field id="ct-eq" label="Counts as" hint="Optional; satisfies this course as a prerequisite">{(a) => <select {...a} className="select" value={t.equivalent_subject_id} onChange={(e) => setT({ ...t, equivalent_subject_id: e.target.value })}><option value="">No equivalent</option>{subjects.map((s) => <option key={s.id} value={s.id}>{s.code} {s.name}</option>)}</select>}</Field>
            </div>
            <div className="btn-row"><button type="submit" className="btn btn-primary btn-sm" disabled={!t.source_institution.trim() || !t.source_course.trim()}>Raise transfer</button></div>
          </form>
        </div>
      )}
      {tr.data && (
        <section aria-labelledby="cr-tr">
          <h2 id="cr-tr" className="h3">Transcript · CGPA {tr.data.cgpa ?? "—"} · {tr.data.credits_earned} credits</h2>
          {!tr.data.sessions.length ? <p className="meta">No published results yet.</p> : (
            <div className="table-wrap" tabIndex={0}><table className="data"><caption className="sr-only">Transcript</caption>
              <thead><tr><th scope="col">Exam</th><th scope="col">SGPA</th><th scope="col" className="num">Credits attempted</th><th scope="col" className="num">Earned</th><th scope="col">Backlogs</th></tr></thead>
              <tbody>{tr.data.sessions.map((x, i) => <tr key={i}><td>{x.session}</td><td>{x.sgpa ?? "—"}</td><td className="num">{x.credits_attempted}</td><td className="num">{x.credits_earned}</td><td>{x.backlogs.join(", ") || "None"}</td></tr>)}</tbody>
            </table></div>
          )}
        </section>
      )}
    </div>
  );
}

function Transfers({ can }: { can: (p: string) => boolean }) {
  const [status, setStatus] = useState("requested");
  const list = useApi<Transfer[]>(`/academics/credit-transfers${status ? `?status=${status}` : ""}`);
  const [act, setAct] = useState<{ t: Transfer; approve: boolean } | null>(null);
  const [reason, setReason] = useState("");
  const [err, setErr] = useState<unknown>(null);
  async function decide() {
    const a = act!; setAct(null); setErr(null);
    try { await api(`/academics/credit-transfers/${a.t.id}/decide`, { body: { approve: a.approve, reason } }); setReason(""); list.reload(); } catch (x) { setErr(x); }
  }
  return (
    <>
      <div className="filter-bar"><label htmlFor="ct-st">Status</label>
        <select id="ct-st" className="select" style={{ width: "auto" }} value={status} onChange={(e) => setStatus(e.target.value)}>{[["requested", "Waiting"], ["approved", "Approved"], ["rejected", "Rejected"], ["", "All"]].map(([v, l]) => <option key={v} value={v}>{l}</option>)}</select></div>
      {err ? <ApiErrorView error={err} /> : null}
      {list.loading ? <LoadingState /> : list.error ? <ApiErrorView error={list.error} onRetry={list.reload} /> : !list.data?.length ? <EmptyState title="Nothing here" /> : (
        <div className="table-wrap" tabIndex={0}><table className="data"><caption className="sr-only">Credit transfers</caption>
          <thead><tr><th scope="col">Student</th><th scope="col">From</th><th scope="col" className="num">Credits</th><th scope="col">Counts as</th><th scope="col">Raised</th><th scope="col">Status</th><th scope="col"><span className="sr-only">Action</span></th></tr></thead>
          <tbody>{list.data.map((t) => <tr key={t.id}><td>{t.full_name} <span className="meta">{t.admission_no}</span></td><td>{t.source_course}<div className="meta">{t.source_institution}</div></td><td className="num">{t.credits}</td><td>{t.equivalent ?? "—"}</td><td>{formatDateTime(t.created_at)}</td><td><StatusBadge status={t.status} /></td>
            <td>{t.status === "requested" && can("academics.credits.approve") && (t.requested_by_me ? <span className="meta">You raised this; someone else decides</span> : <div className="btn-row"><button type="button" className="btn btn-primary btn-sm" onClick={() => setAct({ t, approve: true })}>Approve</button><button type="button" className="btn btn-ghost btn-sm" onClick={() => setAct({ t, approve: false })}>Reject</button></div>)}</td></tr>)}</tbody>
        </table></div>
      )}
      <ConfirmDialog open={!!act} title={act?.approve ? "Approve this credit transfer?" : "Reject this credit transfer?"} confirmLabel={act?.approve ? "Approve" : "Reject"} destructive={!act?.approve} onCancel={() => setAct(null)} onConfirm={decide}
        body={<p>The reason is kept in the audit history.</p>}>
        <Field id="ct-reason" label="Reason" required>{(a) => <input {...a} className="input" minLength={3} value={reason} onChange={(e) => setReason(e.target.value)} />}</Field>
      </ConfirmDialog>
    </>
  );
}

function Revaluations({ can }: { can: (p: string) => boolean }) {
  const [status, setStatus] = useState("requested");
  const list = useApi<Reval[]>(`/exams/revaluations${status ? `?status=${status}` : ""}`);
  const [act, setAct] = useState<{ r: Reval; outcome: string } | null>(null);
  const [reason, setReason] = useState("");
  const [marks, setMarks] = useState("");
  const [err, setErr] = useState<unknown>(null);
  async function decide() {
    const a = act!; setAct(null); setErr(null);
    const new_marks = a.outcome === "amended" ? Object.fromEntries(marks.split(",").map((p) => p.split(":").map((x) => x.trim())).filter((p) => p.length === 2 && p[0]).map(([k, v]) => [k, Number(v)])) : null;
    try { await api(`/exams/revaluations/${a.r.id}/decide`, { body: { outcome: a.outcome, reason, new_marks } }); setReason(""); setMarks(""); list.reload(); } catch (x) { setErr(x); }
  }
  const decider = can("exams.revaluation.decide");
  return (
    <>
      <div className="filter-bar"><label htmlFor="rv-st">Status</label>
        <select id="rv-st" className="select" style={{ width: "auto" }} value={status} onChange={(e) => setStatus(e.target.value)}>{[["requested", "Waiting"], ["upheld", "Upheld"], ["amended", "Amended"], ["rejected", "Rejected"], ["", "All"]].map(([v, l]) => <option key={v} value={v}>{l}</option>)}</select></div>
      {err ? <ApiErrorView error={err} /> : null}
      {list.loading ? <LoadingState /> : list.error ? <ApiErrorView error={list.error} onRetry={list.reload} /> : !list.data?.length ? <EmptyState title="No revaluation requests">Students ask for a re-check from their results.</EmptyState> : (
        <div className="table-wrap" tabIndex={0}><table className="data"><caption className="sr-only">Revaluation requests</caption>
          <thead><tr><th scope="col">Student</th><th scope="col">Exam</th><th scope="col">Subject</th><th scope="col">Raised</th><th scope="col">Status</th>{decider && <th scope="col"><span className="sr-only">Action</span></th>}</tr></thead>
          <tbody>{list.data.map((r) => <tr key={r.id}><td>{r.full_name} <span className="meta">{r.admission_no}</span></td><td>{r.session}</td><td>{r.subject_code} {r.subject}</td><td>{formatDateTime(r.created_at)}</td><td><StatusBadge status={r.status} /></td>
            {decider && <td>{r.status === "requested" && <div className="btn-row">{[["upheld", "Marks stand"], ["amended", "Change marks"], ["rejected", "Reject"]].map(([o, l]) => <button key={o} type="button" className={`btn btn-sm ${o === "amended" ? "btn-primary" : "btn-ghost"}`} onClick={() => setAct({ r, outcome: o })}>{l}</button>)}</div>}</td>}</tr>)}</tbody>
        </table></div>
      )}
      <ConfirmDialog open={!!act} title={act?.outcome === "amended" ? "Change the marks?" : act?.outcome === "upheld" ? "Keep the marks as they are?" : "Reject this request?"} confirmLabel="Confirm" onCancel={() => setAct(null)} onConfirm={decide}
        body={<p>{act?.outcome === "amended" ? "A new result version is created for this student; the earlier one stays on record." : "The student sees the outcome in their results."}</p>}>
        {act?.outcome === "amended" && <Field id="rv-marks" label="New marks" hint="Component and marks, for example external: 52, internal: 18" required>{(a) => <input {...a} className="input" value={marks} onChange={(e) => setMarks(e.target.value)} />}</Field>}
        <Field id="rv-reason" label="Reason" required>{(a) => <input {...a} className="input" minLength={5} value={reason} onChange={(e) => setReason(e.target.value)} />}</Field>
      </ConfirmDialog>
    </>
  );
}

export default function Page() {
  return <ModuleGate slug="credits"><Credits /></ModuleGate>;
}
