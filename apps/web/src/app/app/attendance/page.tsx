"use client";

import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { useMemo, useState } from "react";
import { ModuleGate } from "@/components/app/ModuleGate";
import { ConfirmDialog, Field, PageHead, StatusBadge, Tabs } from "@/design/components";
import { ApiErrorView, EmptyState, LoadingState } from "@/design/states";
import { api } from "@/lib/api";
import { formatDate, humanize } from "@/lib/format";
import { useSession } from "@/lib/session";
import { useApi } from "@/lib/useApi";

type Sec = { id: string; name: string };
type Row = { student_id: string; admission_no: string; full_name: string; roll_no: string | null; on_leave: boolean; record_id: string | null; status: string | null; version: number | null; correction_pending: boolean };
type Register = { section: Sec; on_date: string; session: { id: string; status: string } | null; editable: boolean; counts: Record<string, number>; students: Row[] };
type Absence = { student_id: string; full_name: string | null; admission_no: string | null; section: string | null; on_leave: boolean };
type Correction = { id: string; full_name: string; admission_no: string; on_date: string; current_status: string; requested_status: string; reason: string; requested_by_me: boolean };
type Leave = { id: string; full_name?: string; admission_no?: string; from_date: string; to_date: string; days: number; status: string; reason?: string; requires_principal: boolean; version: number; has_evidence?: boolean };

const MARKS = ["present", "absent", "late", "leave"] as const;
const today = () => new Date().toLocaleDateString("en-CA");

function Attendance() {
  const { caps } = useSession();
  const can = (p: string) => !!caps?.permissions.includes(p);
  const [tab, setTab] = useState(useSearchParams().get("tab") || "register");
  const tabs = [
    { id: "register", label: "Take attendance" },
    { id: "absent", label: "Absent today" },
    ...(can("academics.attendance.approve") ? [{ id: "corrections", label: "Corrections" }] : []),
    ...(can("academics.leave.read") ? [{ id: "leave", label: "Leave requests" }] : []),
    ...(can("academics.attendance.approve") ? [{ id: "readers", label: "Card readers" }] : []),
  ];
  return (
    <>
      <PageHead title="Attendance" crumbs={[{ href: "/app", label: "Home" }, { label: "Attendance" }]}>
        <p className="muted">Mark the daily register by class. Parents of absent students get an alert automatically. Changes after submission go through a correction that a second person approves.</p>
      </PageHead>
      <Tabs tabs={tabs} active={tab} onChange={setTab} label="Attendance sections" />
      <div role="tabpanel" id={`panel-${tab}`} aria-labelledby={`tab-${tab}`} className="card">
        {tab === "register" && <RegisterTab canMark={can("academics.attendance.create")} canCorrect={can("academics.attendance.correct")} useAll={can("academics.structure.read")} />}
        {tab === "absent" && <AbsentTab />}
        {tab === "corrections" && <CorrectionsTab />}
        {tab === "leave" && <LeaveTab canDecide={can("academics.leave.approve")} />}
        {tab === "readers" && <ReadersTab />}
      </div>
    </>
  );
}

function useSections(useAll: boolean): { list: Sec[]; loading: boolean } {
  const all = useApi<(Sec & { enrolled: number })[]>(useAll ? "/academics/sections" : null);
  const mine = useApi<{ section_id: string; section: string }[]>(useAll ? null : "/academics/teaching-assignments/mine");
  const list = useMemo(() => {
    if (useAll) return (all.data ?? []).filter((s) => s.enrolled > 0).map((s) => ({ id: s.id, name: s.name }));
    const seen = new Map<string, string>();
    (mine.data ?? []).forEach((a) => seen.set(a.section_id, a.section));
    return [...seen].map(([id, name]) => ({ id, name }));
  }, [useAll, all.data, mine.data]);
  return { list, loading: all.loading || mine.loading };
}

function RegisterTab({ canMark, canCorrect, useAll }: { canMark: boolean; canCorrect: boolean; useAll: boolean }) {
  const secs = useSections(useAll);
  const [sectionId, setSectionId] = useState(useSearchParams().get("section") || "");
  const [day, setDay] = useState(today());
  const sid = sectionId || secs.list[0]?.id || "";
  const reg = useApi<Register>(sid ? `/academics/attendance/register?section_id=${sid}&on_date=${day}` : null);
  if (secs.loading) return <LoadingState />;
  if (!secs.list.length) return <EmptyState title="No classes to mark">You are not assigned to any class yet. Ask the principal to assign you on Academic structure → Assign teacher.</EmptyState>;
  return (
    <div className="stack">
      <div className="filter-bar">
        <label htmlFor="att-sec">Class</label>
        <select id="att-sec" className="select" style={{ width: "auto" }} value={sid} onChange={(e) => setSectionId(e.target.value)}>
          {secs.list.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}
        </select>
        <label htmlFor="att-day">Date</label>
        <input id="att-day" className="input" type="date" style={{ width: "auto" }} value={day} max={today()} onChange={(e) => setDay(e.target.value || today())} />
      </div>
      {reg.loading && !reg.data ? <LoadingState /> : reg.error ? <ApiErrorView error={reg.error} onRetry={reg.reload} /> : reg.data && (
        reg.data.session
          ? <Submitted key={`${sid}-${day}`} reg={reg.data} canCorrect={canCorrect} reload={reg.reload} />
          : canMark ? <MarkForm key={`${sid}-${day}`} reg={reg.data} onDone={reg.reload} /> : <EmptyState title="Not taken yet">Attendance for this class and date has not been submitted.</EmptyState>
      )}
    </div>
  );
}

function Summary({ counts, total }: { counts: Record<string, number>; total: number }) {
  return (
    <div className="s360-kpis" aria-label="Summary">
      <div className="s360-kpi"><div className="meta">Students</div><strong>{total}</strong></div>
      {MARKS.map((m) => <div key={m} className={`s360-kpi${m === "absent" && counts[m] ? " warn" : ""}`}><div className="meta">{humanize(m)}</div><strong>{counts[m] ?? 0}</strong></div>)}
    </div>
  );
}

function MarkForm({ reg, onDone }: { reg: Register; onDone: () => void }) {
  const [marks, setMarks] = useState<Record<string, string>>(() => Object.fromEntries(reg.students.map((s) => [s.student_id, s.on_leave ? "leave" : "present"])));
  const [confirm, setConfirm] = useState(false);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<unknown>(null);
  const [result, setResult] = useState<{ alerts_queued: number; leave_conflicts: string[] } | null>(null);
  const counts = Object.values(marks).reduce<Record<string, number>>((a, m) => ({ ...a, [m]: (a[m] ?? 0) + 1 }), {});
  if (!reg.students.length) return <EmptyState title="No students in this class">Enrol students from Admissions or Students first.</EmptyState>;
  async function submit() {
    setConfirm(false); setBusy(true); setErr(null);
    try {
      setResult(await api("/academics/attendance/sessions", { body: { section_id: reg.section.id, on_date: reg.on_date, records: reg.students.map((s) => ({ student_id: s.student_id, status: marks[s.student_id] })) } }));
      onDone();
    } catch (x) { setErr(x); } finally { setBusy(false); }
  }
  return (
    <div className="stack">
      <Summary counts={counts} total={reg.students.length} />
      <div className="btn-row">
        <button type="button" className="btn btn-ghost btn-sm" onClick={() => setMarks(Object.fromEntries(reg.students.map((s) => [s.student_id, s.on_leave ? "leave" : "present"])))}>Mark all present</button>
        <span className="meta">Everyone starts as present. Change only the students who are absent or late.</span>
      </div>
      <div className="table-wrap" tabIndex={0}><table className="data"><caption className="sr-only">Register for {reg.section.name} on {formatDate(reg.on_date)}</caption>
        <thead><tr><th scope="col">Roll</th><th scope="col">Student</th>{MARKS.map((m) => <th key={m} scope="col">{humanize(m)}</th>)}</tr></thead>
        <tbody>{reg.students.map((s) => (
          <tr key={s.student_id} className={marks[s.student_id] === "absent" ? "row-warn" : undefined}>
            <td>{s.roll_no ?? "—"}</td>
            <td>{s.full_name} <span className="meta">{s.admission_no}</span>{s.on_leave && <> <span className="badge badge-info">On approved leave</span></>}</td>
            {MARKS.map((m) => (
              <td key={m}><input type="radio" name={`m-${s.student_id}`} aria-label={`${s.full_name}: ${m}`} checked={marks[s.student_id] === m} onChange={() => setMarks((x) => ({ ...x, [s.student_id]: m }))} /></td>
            ))}
          </tr>))}
        </tbody></table></div>
      {err ? <ApiErrorView error={err} /> : null}
      {result && <p role="status">Submitted. {result.alerts_queued} parent alert(s) queued.</p>}
      <div className="btn-row"><button type="button" className="btn btn-primary" disabled={busy} onClick={() => setConfirm(true)}>{busy ? "Submitting…" : "Submit attendance"}</button></div>
      <ConfirmDialog open={confirm} title="Submit attendance?" confirmLabel="Submit" onCancel={() => setConfirm(false)} onConfirm={submit}
        body={<p>{reg.section.name}, {formatDate(reg.on_date)}: {counts.present ?? 0} present, {counts.absent ?? 0} absent, {counts.late ?? 0} late, {counts.leave ?? 0} on leave. Parents of absent students will be alerted. After this, changes need an approved correction.</p>} />
    </div>
  );
}

function Submitted({ reg, canCorrect, reload }: { reg: Register; canCorrect: boolean; reload: () => void }) {
  const [fix, setFix] = useState<Row | null>(null);
  const [to, setTo] = useState("present");
  const [reason, setReason] = useState("");
  const [err, setErr] = useState<unknown>(null);
  const [msg, setMsg] = useState("");
  async function request() {
    if (!fix) return;
    setErr(null);
    try {
      await api(`/academics/attendance/records/${fix.record_id}/corrections`, { body: { requested_status: to, reason, base_version: fix.version } });
      setMsg(`Correction for ${fix.full_name} sent for approval.`); setFix(null); setReason(""); reload();
    } catch (x) { setErr(x); }
  }
  return (
    <div className="stack">
      <p className="meta"><StatusBadge status={reg.session!.status} /> Submitted register for {reg.section.name} on {formatDate(reg.on_date)}.</p>
      <Summary counts={reg.counts} total={reg.students.length} />
      {msg && <p role="status">{msg}</p>}
      <div className="table-wrap" tabIndex={0}><table className="data"><caption className="sr-only">Submitted attendance</caption>
        <thead><tr><th scope="col">Roll</th><th scope="col">Student</th><th scope="col">Status</th><th scope="col">Change</th></tr></thead>
        <tbody>{reg.students.map((s) => (
          <tr key={s.student_id}>
            <td>{s.roll_no ?? "—"}</td>
            <td><Link href={`/app/students/${s.student_id}?tab=attendance`}>{s.full_name}</Link> <span className="meta">{s.admission_no}</span></td>
            <td>{s.status ? <StatusBadge status={s.status} /> : <span className="meta">Not marked</span>}</td>
            <td>{s.correction_pending ? <span className="badge badge-warn">Correction pending</span>
              : canCorrect && s.record_id ? <button type="button" className="btn btn-ghost btn-sm" onClick={() => { setFix(s); setTo(s.status === "absent" ? "present" : "absent"); setErr(null); }}>Request correction</button> : null}</td>
          </tr>))}
        </tbody></table></div>
      <ConfirmDialog open={!!fix} title={`Correct ${fix?.full_name ?? ""}`} confirmLabel="Send for approval" onCancel={() => setFix(null)} onConfirm={request}
        body={<p>Currently <strong>{fix?.status}</strong>. A different person (principal or admin) approves the change.</p>}>
        <Field id="fix-to" label="Change to">{(a) => <select {...a} className="select" value={to} onChange={(e) => setTo(e.target.value)}>{["present", "absent", "late", "excused", "leave"].map((m) => <option key={m} value={m}>{humanize(m)}</option>)}</select>}</Field>
        <Field id="fix-reason" label="Reason" required hint="At least 5 characters">{(a) => <input {...a} className="input" value={reason} onChange={(e) => setReason(e.target.value)} />}</Field>
        {err ? <ApiErrorView error={err} /> : null}
      </ConfirmDialog>
    </div>
  );
}

function AbsentTab() {
  const [day, setDay] = useState(today());
  const ab = useApi<Absence[]>(`/academics/attendance/absences?on_date=${day}`);
  return (
    <div className="stack">
      <div className="filter-bar">
        <label htmlFor="ab-day">Date</label>
        <input id="ab-day" className="input" type="date" style={{ width: "auto" }} value={day} max={today()} onChange={(e) => setDay(e.target.value || today())} />
      </div>
      {ab.loading ? <LoadingState /> : ab.error ? <ApiErrorView error={ab.error} onRetry={ab.reload} /> : !ab.data?.length ? <EmptyState title="No absentees">No student was marked absent on {formatDate(day)} in the classes you can see.</EmptyState> : (
        <div className="table-wrap" tabIndex={0}><table className="data"><caption className="sr-only">Absent students</caption>
          <thead><tr><th scope="col">Student</th><th scope="col">Admission no.</th><th scope="col">Class</th><th scope="col">Note</th></tr></thead>
          <tbody>{ab.data.map((a) => (
            <tr key={a.student_id + (a.section ?? "")}>
              <td><Link href={`/app/students/${a.student_id}?tab=attendance`}>{a.full_name ?? "Student"}</Link></td>
              <td>{a.admission_no ?? "—"}</td><td>{a.section ?? "—"}</td>
              <td>{a.on_leave ? <span className="badge badge-info">Has approved leave</span> : <span className="meta">Parent alerted</span>}</td>
            </tr>))}
          </tbody></table></div>
      )}
    </div>
  );
}

function CorrectionsTab() {
  const list = useApi<Correction[]>("/academics/attendance/corrections");
  const [pick, setPick] = useState<{ c: Correction; approve: boolean } | null>(null);
  const [reason, setReason] = useState("");
  const [err, setErr] = useState<unknown>(null);
  async function decide() {
    if (!pick) return;
    setErr(null);
    try { await api(`/academics/attendance/corrections/${pick.c.id}/decide`, { body: { approve: pick.approve, reason } }); setPick(null); setReason(""); list.reload(); } catch (x) { setErr(x); }
  }
  if (list.loading) return <LoadingState />;
  if (list.error) return <ApiErrorView error={list.error} onRetry={list.reload} />;
  if (!list.data?.length) return <EmptyState title="Nothing to approve">Correction requests from teachers appear here.</EmptyState>;
  return (
    <>
      <div className="table-wrap" tabIndex={0}><table className="data"><caption className="sr-only">Pending corrections</caption>
        <thead><tr><th scope="col">Student</th><th scope="col">Date</th><th scope="col">Change</th><th scope="col">Reason</th><th scope="col">Decision</th></tr></thead>
        <tbody>{list.data.map((c) => (
          <tr key={c.id}>
            <td>{c.full_name} <span className="meta">{c.admission_no}</span></td><td>{formatDate(c.on_date)}</td>
            <td>{humanize(c.current_status)} → <strong>{humanize(c.requested_status)}</strong></td><td>{c.reason}</td>
            <td>{c.requested_by_me ? <span className="meta">You requested this; someone else must approve</span> : (
              <div className="btn-row">
                <button type="button" className="btn btn-primary btn-sm" onClick={() => { setPick({ c, approve: true }); setErr(null); }}>Approve</button>
                <button type="button" className="btn btn-ghost btn-sm" onClick={() => { setPick({ c, approve: false }); setErr(null); }}>Reject</button>
              </div>)}</td>
          </tr>))}
        </tbody></table></div>
      <ConfirmDialog open={!!pick} title={pick?.approve ? "Approve correction" : "Reject correction"} confirmLabel={pick?.approve ? "Approve" : "Reject"} destructive={!pick?.approve} onCancel={() => setPick(null)} onConfirm={decide}>
        <Field id="dec-reason" label="Reason" required>{(a) => <input {...a} className="input" value={reason} onChange={(e) => setReason(e.target.value)} />}</Field>
        {err ? <ApiErrorView error={err} /> : null}
      </ConfirmDialog>
    </>
  );
}

type Reader = { id: string; code: string; name: string; active: boolean; last_seen_at: string | null; revoked_at: string | null };

function ReadersTab() {
  const list = useApi<{ items: Reader[] }>("/academics/attendance/devices");
  const [code, setCode] = useState("");
  const [name, setName] = useState("");
  const [key, setKey] = useState<string | null>(null);
  const [revoke, setRevoke] = useState<Reader | null>(null);
  const [err, setErr] = useState<unknown>(null);
  async function add(e: React.FormEvent) {
    e.preventDefault();
    setErr(null);
    try {
      const r = await api<{ key: string }>("/academics/attendance/devices", { body: { code, name } });
      setKey(r.key); setCode(""); setName(""); list.reload();
    } catch (x) { setErr(x); }
  }
  async function doRevoke() {
    if (!revoke) return;
    try { await api(`/academics/attendance/devices/${revoke.id}/revoke`, { body: {} }); setRevoke(null); list.reload(); } catch (x) { setErr(x); }
  }
  return (
    <>
      <p className="muted">Each biometric or RFID reader gets its own key. The reader sends check-ins with that key; a revoked reader is refused. A reader that cannot connect can still be imported by staff.</p>
      <form className="form-grid" onSubmit={add}>
        <Field id="rd-code" label="Reader code" required>{(a) => <input {...a} className="input" value={code} onChange={(e) => setCode(e.target.value)} pattern="[A-Za-z0-9._-]+" />}</Field>
        <Field id="rd-name" label="Name or location" required>{(a) => <input {...a} className="input" value={name} onChange={(e) => setName(e.target.value)} />}</Field>
        <div className="btn-row"><button type="submit" className="btn btn-primary" disabled={!code || !name}>Register reader</button></div>
      </form>
      {key ? <div className="notice" role="status"><strong>Copy this key into the reader now. It will not be shown again.</strong><br /><code>{key}</code></div> : null}
      {err ? <ApiErrorView error={err} /> : null}
      {list.loading ? <LoadingState /> : list.error ? <ApiErrorView error={list.error} onRetry={list.reload} /> : !list.data?.items.length ? (
        <EmptyState title="No readers yet">Registered readers appear here.</EmptyState>
      ) : (
        <div className="table-wrap" tabIndex={0}><table className="data"><caption className="sr-only">Card readers</caption>
          <thead><tr><th scope="col">Code</th><th scope="col">Name</th><th scope="col">Status</th><th scope="col">Last check-in</th><th scope="col">Action</th></tr></thead>
          <tbody>{list.data.items.map((d) => (
            <tr key={d.id}><td>{d.code}</td><td>{d.name}</td><td><StatusBadge status={d.active ? "active" : "revoked"} /></td>
              <td>{d.last_seen_at ? formatDate(d.last_seen_at) : "Never"}</td>
              <td>{d.active ? <button type="button" className="btn btn-ghost btn-sm" onClick={() => setRevoke(d)}>Revoke</button> : null}</td></tr>))}
          </tbody></table></div>
      )}
      <ConfirmDialog open={!!revoke} title="Revoke reader" confirmLabel="Revoke" destructive onCancel={() => setRevoke(null)} onConfirm={doRevoke}>
        <p>{revoke?.code} will stop being accepted. Register a new reader to replace it.</p>
      </ConfirmDialog>
    </>
  );
}

function LeaveTab({ canDecide }: { canDecide: boolean }) {
  const [status, setStatus] = useState("submitted");
  const list = useApi<Leave[]>(`/academics/leave${status ? `?status=${status}` : ""}`);
  const [pick, setPick] = useState<{ l: Leave; approve: boolean } | null>(null);
  const [reason, setReason] = useState("");
  const [err, setErr] = useState<unknown>(null);
  const [msg, setMsg] = useState("");
  async function decide() {
    if (!pick) return;
    setErr(null);
    try {
      const r = await api<Leave & { corrections_created: number }>(`/academics/leave/${pick.l.id}/decide`, { body: { approve: pick.approve, reason, version: pick.l.version } });
      setMsg(r.status === "teacher_approved" ? "Approved by you; the principal makes the final decision." : r.corrections_created ? `Leave approved. ${r.corrections_created} absence mark(s) sent for correction to "leave".` : `Leave ${r.status}.`);
      setPick(null); setReason(""); list.reload();
    } catch (x) { setErr(x); }
  }
  async function openEvidence(l: Leave) {
    setErr(null);
    try { window.open((await api<{ url: string }>(`/academics/leave/${l.id}/evidence`)).url, "_blank", "noopener"); } catch (x) { setErr(x); }
  }
  return (
    <div className="stack">
      {!pick && err ? <ApiErrorView error={err} /> : null}
      <div className="filter-bar">
        <label htmlFor="lv-status">Status</label>
        <select id="lv-status" className="select" style={{ width: "auto" }} value={status} onChange={(e) => setStatus(e.target.value)}>
          {["submitted", "teacher_approved", "approved", "rejected", ""].map((s) => <option key={s} value={s}>{s ? humanize(s) : "All"}</option>)}
        </select>
      </div>
      {msg && <p role="status">{msg}</p>}
      {list.loading ? <LoadingState /> : list.error ? <ApiErrorView error={list.error} onRetry={list.reload} /> : !list.data?.length ? <EmptyState title="No leave requests">Parents request leave from the parent portal or app.</EmptyState> : (
        <div className="table-wrap" tabIndex={0}><table className="data"><caption className="sr-only">Leave requests</caption>
          <thead><tr><th scope="col">Student</th><th scope="col">Dates</th><th scope="col">Days</th><th scope="col">Reason</th><th scope="col">Status</th><th scope="col">Decision</th></tr></thead>
          <tbody>{list.data.map((l) => (
            <tr key={l.id}>
              <td>{l.full_name ?? "Student"} <span className="meta">{l.admission_no}</span></td>
              <td>{formatDate(l.from_date)} – {formatDate(l.to_date)}</td><td>{l.days}{l.requires_principal ? " (principal)" : ""}</td>
              <td>{l.reason ?? "—"}{l.has_evidence && <> <button type="button" className="btn btn-ghost btn-sm" onClick={() => openEvidence(l)}>View document</button></>}</td><td><StatusBadge status={l.status} /></td>
              <td>{canDecide && (l.status === "submitted" || l.status === "teacher_approved") && (
                <div className="btn-row">
                  <button type="button" className="btn btn-primary btn-sm" onClick={() => { setPick({ l, approve: true }); setErr(null); }}>Approve</button>
                  <button type="button" className="btn btn-ghost btn-sm" onClick={() => { setPick({ l, approve: false }); setErr(null); }}>Reject</button>
                </div>)}</td>
            </tr>))}
          </tbody></table></div>
      )}
      <ConfirmDialog open={!!pick} title={pick?.approve ? "Approve leave" : "Reject leave"} confirmLabel={pick?.approve ? "Approve" : "Reject"} destructive={!pick?.approve} onCancel={() => setPick(null)} onConfirm={decide}>
        <Field id="lv-reason" label="Reason" required>{(a) => <input {...a} className="input" value={reason} onChange={(e) => setReason(e.target.value)} />}</Field>
        {err ? <ApiErrorView error={err} /> : null}
      </ConfirmDialog>
    </div>
  );
}

export default function Page() {
  return <ModuleGate slug="attendance"><Attendance /></ModuleGate>;
}
