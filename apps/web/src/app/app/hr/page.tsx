"use client";

import { useState } from "react";
import { ModuleGate } from "@/components/app/ModuleGate";
import { ConfirmDialog, Field, PageHead, StatusBadge, Tabs } from "@/design/components";
import { ApiErrorView, EmptyState, LoadingState } from "@/design/states";
import { api } from "@/lib/api";
import { formatDate, humanize } from "@/lib/format";
import { useSession } from "@/lib/session";
import { useApi } from "@/lib/useApi";

type Emp = { id: string; employee_no: string; full_name: string; status: string; join_date: string; designation: string | null; department: string | null; designation_id: string | null };
type Detail = Emp & { contracts: { version_no: number; start_date: string }[]; tasks: { id: string; title: string; kind: string; done: boolean }[] };
type Leave = { id: string; employee: string | null; employee_no: string | null; leave_type: string; start_date: string; end_date: string; days: number; status: string; reason: string | null; is_mine: boolean };
type RegRow = { employee_id: string; employee_no: string; full_name: string; status: string | null; source: string | null };

const today = () => new Date().toLocaleDateString("en-CA");
const STAFF_MARKS = ["present", "absent", "half_day", "leave", "holiday"];

function Hr() {
  const { caps } = useSession();
  const can = (p: string) => !!caps?.permissions.includes(p);
  const on = (f: string) => caps?.features[f]?.state === "enabled";
  const [tab, setTab] = useState("staff");
  const tabs = [
    { id: "staff", label: "Staff" },
    ...(on("people.attendance") && can("people.attendance.create") ? [{ id: "register", label: "Staff attendance" }] : []),
    ...(can("people.leave.read") ? [{ id: "leave", label: "Leave approvals" }] : []),
  ];
  return (
    <>
      <PageHead title="People & HR" crumbs={[{ href: "/app", label: "Home" }, { label: "People & HR" }]}>
        <p className="muted">Staff records, onboarding and exit checklists, the daily staff register and leave approvals. Salaries are only visible on the Payroll screen to payroll staff.</p>
      </PageHead>
      <Tabs tabs={tabs} active={tab} onChange={setTab} label="HR sections" />
      <div role="tabpanel" id={`panel-${tab}`} aria-labelledby={`tab-${tab}`} className="card">
        {tab === "staff" && <Staff canCreate={can("people.employee.create")} canUpdate={can("people.employee.update")} />}
        {tab === "register" && <Register />}
        {tab === "leave" && <LeaveApprovals canDecide={can("people.leave.approve")} />}
      </div>
    </>
  );
}

function Staff({ canCreate, canUpdate }: { canCreate: boolean; canUpdate: boolean }) {
  const list = useApi<Emp[]>("/people/employees");
  const [open, setOpen] = useState<string | null>(null);
  const [adding, setAdding] = useState(false);
  const [filter, setFilter] = useState("current");
  if (list.loading) return <LoadingState />;
  if (list.error) return <ApiErrorView error={list.error} onRetry={list.reload} />;
  const rows = (list.data ?? []).filter((e) => filter === "all" || (filter === "exited" ? e.status === "exited" : e.status !== "exited"));
  return (
    <div className="stack">
      <div className="filter-bar">
        <label htmlFor="hr-f">Show</label>
        <select id="hr-f" className="select" style={{ width: "auto" }} value={filter} onChange={(e) => setFilter(e.target.value)}>
          <option value="current">Current staff</option><option value="exited">Exited</option><option value="all">All</option>
        </select>
        {canCreate && <button type="button" className="btn btn-primary btn-sm" onClick={() => setAdding(!adding)}>{adding ? "Cancel" : "Add staff member"}</button>}
      </div>
      {adding && <AddEmployee onDone={() => { setAdding(false); list.reload(); }} />}
      {!rows.length ? <EmptyState title="No staff records" /> : (
        <div className="table-wrap" tabIndex={0}><table className="data"><caption className="sr-only">Staff</caption>
          <thead><tr><th scope="col">Employee</th><th scope="col">Name</th><th scope="col">Designation</th><th scope="col">Joined</th><th scope="col">Status</th></tr></thead>
          <tbody>{rows.map((e) => (
            <tr key={e.id}>
              <td>{e.employee_no}</td>
              <td><button type="button" className="linklike" aria-expanded={open === e.id} onClick={() => setOpen(open === e.id ? null : e.id)}>{e.full_name}</button></td>
              <td>{e.designation ?? "—"}{e.department ? <span className="meta"> · {e.department}</span> : null}</td>
              <td>{formatDate(e.join_date)}</td><td><StatusBadge status={e.status} /></td>
            </tr>))}
          </tbody></table></div>
      )}
      {open && <EmployeePanel key={open} id={open} canUpdate={canUpdate} onClose={() => setOpen(null)} onChange={list.reload} />}
    </div>
  );
}

function EmployeePanel({ id, canUpdate, onClose, onChange }: { id: string; canUpdate: boolean; onClose: () => void; onChange: () => void }) {
  const d = useApi<Detail>(`/people/employees/${id}`);
  const [exit, setExit] = useState(false);
  const [exitDate, setExitDate] = useState(today());
  const [reason, setReason] = useState("");
  const [err, setErr] = useState<unknown>(null);
  const [msg, setMsg] = useState("");
  async function done(taskId: string) {
    setErr(null);
    try { await api(`/people/onboarding-tasks/${taskId}/done`, { body: {} }); d.reload(); } catch (x) { setErr(x); }
  }
  async function doExit() {
    setExit(false); setErr(null);
    try {
      const r = await api<{ sessions_revoked: number }>(`/people/employees/${id}/exit`, { body: { exit_date: exitDate, reason } });
      setMsg(`Exit recorded. Sign-in disabled${r.sessions_revoked ? ` and ${r.sessions_revoked} active session(s) ended` : ""}. Offboarding checklist added.`);
      d.reload(); onChange();
    } catch (x) { setErr(x); }
  }
  if (d.loading) return <LoadingState />;
  if (d.error) return <ApiErrorView error={d.error} />;
  const e = d.data!;
  const groups = ["onboarding", "offboarding"].map((k) => [k, e.tasks.filter((t) => t.kind === k)] as const).filter(([, ts]) => ts.length);
  return (
    <section className="card stack" aria-label={e.full_name}>
      <div className="filter-bar" style={{ justifyContent: "space-between" }}>
        <h2 className="h4">{e.full_name} <span className="meta">{e.employee_no}</span></h2>
        <button type="button" className="btn btn-ghost btn-sm" onClick={onClose}>Close</button>
      </div>
      {msg && <p role="status">{msg}</p>}
      {err ? <ApiErrorView error={err} /> : null}
      <p className="small">Joined {formatDate(e.join_date)}{e.contracts.length ? ` · contract version ${e.contracts[e.contracts.length - 1].version_no}` : ""} · <StatusBadge status={e.status} /></p>
      {groups.map(([k, ts]) => (
        <div key={k}>
          <h3 className="h4">{humanize(k)} checklist ({ts.filter((t) => t.done).length}/{ts.length})</h3>
          <ul className="bed-list">{ts.map((t) => (
            <li key={t.id}>{t.done ? "✓" : "○"} {t.title}
              {!t.done && canUpdate && <button type="button" className="btn btn-ghost btn-sm" onClick={() => done(t.id)}>Mark done</button>}</li>))}
          </ul>
        </div>
      ))}
      {canUpdate && e.status !== "exited" && <div><button type="button" className="btn btn-ghost btn-sm" onClick={() => setExit(true)}>Record exit</button></div>}
      <ConfirmDialog open={exit} title={`Record exit for ${e.full_name}`} confirmLabel="Record exit" destructive onCancel={() => setExit(false)} onConfirm={doExit}
        body="Their sign-in is disabled and active sessions end immediately. Work history is kept.">
        <div className="stack">
          <Field id="ex-date" label="Last working day" required>{(a) => <input {...a} className="input" type="date" value={exitDate} onChange={(ev) => setExitDate(ev.target.value)} />}</Field>
          <Field id="ex-why" label="Reason" required>{(a) => <input {...a} className="input" value={reason} onChange={(ev) => setReason(ev.target.value)} />}</Field>
        </div>
      </ConfirmDialog>
    </section>
  );
}

function AddEmployee({ onDone }: { onDone: () => void }) {
  const desig = useApi<{ id: string; name: string }[]>("/people/designations");
  const [f, setF] = useState({ employee_no: "", full_name: "", join_date: today(), designation_id: "", annual_leave_days: "12" });
  const [err, setErr] = useState<unknown>(null);
  async function save(e: React.FormEvent) {
    e.preventDefault(); setErr(null);
    try {
      await api("/people/employees", { body: { employee_no: f.employee_no, full_name: f.full_name, join_date: f.join_date,
        designation_id: f.designation_id || null, annual_leave_days: Number(f.annual_leave_days) } });
      onDone();
    } catch (x) { setErr(x); }
  }
  return (
    <form className="card stack" onSubmit={save}>
      <div className="grid-2">
        <Field id="ne-no" label="Employee number" required hint="Letters, digits, / _ -">{(a) => <input {...a} className="input" required value={f.employee_no} onChange={(e) => setF({ ...f, employee_no: e.target.value })} />}</Field>
        <Field id="ne-name" label="Full name" required>{(a) => <input {...a} className="input" required value={f.full_name} onChange={(e) => setF({ ...f, full_name: e.target.value })} />}</Field>
        <Field id="ne-join" label="Joining date" required>{(a) => <input {...a} className="input" type="date" required value={f.join_date} onChange={(e) => setF({ ...f, join_date: e.target.value })} />}</Field>
        <Field id="ne-des" label="Designation">{(a) => <select {...a} className="select" value={f.designation_id} onChange={(e) => setF({ ...f, designation_id: e.target.value })}>
          <option value="">—</option>{(desig.data ?? []).map((d) => <option key={d.id} value={d.id}>{d.name}</option>)}</select>}</Field>
        <Field id="ne-leave" label="Casual leave days per year">{(a) => <input {...a} className="input" type="number" min={0} max={60} value={f.annual_leave_days} onChange={(e) => setF({ ...f, annual_leave_days: e.target.value })} />}</Field>
      </div>
      <p className="meta">An onboarding checklist and leave balances are created automatically. Link a sign-in account from Staff &amp; roles.</p>
      {err ? <ApiErrorView error={err} /> : null}
      <div><button type="submit" className="btn btn-primary btn-sm">Save staff member</button></div>
    </form>
  );
}

function Register() {
  const [day, setDay] = useState(today());
  const reg = useApi<{ taken: boolean; staff: RegRow[] }>(`/people/attendance?day=${day}`);
  const [marks, setMarks] = useState<Record<string, string>>({});
  const [reason, setReason] = useState("");
  const [err, setErr] = useState<unknown>(null);
  const [msg, setMsg] = useState("");
  const status = (r: RegRow) => marks[r.employee_id] ?? r.status ?? "present";
  const changed = (reg.data?.staff ?? []).filter((r) => r.status && marks[r.employee_id] && marks[r.employee_id] !== r.status).length;
  async function save() {
    setErr(null);
    try {
      const res = await api<{ created: number; corrected: number }>("/people/attendance", { body: { rows: reg.data!.staff.map((r) => ({ employee_id: r.employee_id, day, status: status(r) })), correction_reason: changed ? reason : null } });
      setMsg(`Saved: ${res.created} new, ${res.corrected} corrected.`); setMarks({}); setReason(""); reg.reload();
    } catch (x) { setErr(x); }
  }
  return (
    <div className="stack">
      <div className="filter-bar">
        <label htmlFor="sr-day">Date</label>
        <input id="sr-day" className="input" type="date" style={{ width: "auto" }} max={today()} value={day} onChange={(e) => { setDay(e.target.value || today()); setMarks({}); setMsg(""); }} />
        {reg.data?.taken && <StatusBadge status="taken" />}
      </div>
      {msg && <p role="status">{msg}</p>}
      {err ? <ApiErrorView error={err} /> : null}
      {reg.loading ? <LoadingState /> : reg.error ? <ApiErrorView error={reg.error} onRetry={reg.reload} /> : !reg.data?.staff.length ? <EmptyState title="No staff on this date" /> : (
        <>
          <div className="table-wrap" tabIndex={0}><table className="data"><caption className="sr-only">Staff register</caption>
            <thead><tr><th scope="col">Staff</th><th scope="col">Status</th></tr></thead>
            <tbody>{reg.data.staff.map((r) => (
              <tr key={r.employee_id} className={status(r) === "absent" ? "row-warn" : undefined}>
                <td>{r.full_name} <span className="meta">{r.employee_no}{r.source === "leave" ? " · approved leave" : ""}</span></td>
                <td><fieldset className="radio-row"><legend className="sr-only">Status for {r.full_name}</legend>
                  {STAFF_MARKS.map((s) => <label key={s}><input type="radio" name={`sr-${r.employee_id}`} checked={status(r) === s} onChange={() => setMarks({ ...marks, [r.employee_id]: s })} /> {humanize(s)}</label>)}
                </fieldset></td>
              </tr>))}
            </tbody></table></div>
          {changed > 0 && <Field id="sr-why" label={`Reason for changing ${changed} recorded entr${changed > 1 ? "ies" : "y"}`} required>{(a) => <input {...a} className="input" value={reason} onChange={(e) => setReason(e.target.value)} />}</Field>}
          <div><button type="button" className="btn btn-primary" onClick={save}>{reg.data.taken ? "Save changes" : "Save register"}</button></div>
        </>
      )}
    </div>
  );
}

function LeaveApprovals({ canDecide }: { canDecide: boolean }) {
  const [status, setStatus] = useState("pending");
  const list = useApi<Leave[]>(`/people/leave-requests${status ? `?status=${status}` : ""}`);
  const [err, setErr] = useState<unknown>(null);
  const [msg, setMsg] = useState("");
  async function decide(l: Leave, approve: boolean) {
    setErr(null);
    try { await api(`/people/leave-requests/${l.id}/decide`, { body: { approve } }); setMsg(`${l.employee}'s leave ${approve ? "approved" : "rejected"}.`); list.reload(); } catch (x) { setErr(x); }
  }
  return (
    <div className="stack">
      <div className="filter-bar">
        <label htmlFor="lv-s">Status</label>
        <select id="lv-s" className="select" style={{ width: "auto" }} value={status} onChange={(e) => setStatus(e.target.value)}>
          {["pending", "approved", "rejected", ""].map((s) => <option key={s} value={s}>{s ? humanize(s) : "All"}</option>)}
        </select>
      </div>
      {msg && <p role="status">{msg}</p>}
      {err ? <ApiErrorView error={err} /> : null}
      {list.loading ? <LoadingState /> : list.error ? <ApiErrorView error={list.error} onRetry={list.reload} /> : !list.data?.length ? <EmptyState title="No leave requests" /> : (
        <div className="table-wrap" tabIndex={0}><table className="data"><caption className="sr-only">Staff leave</caption>
          <thead><tr><th scope="col">Staff</th><th scope="col">Type</th><th scope="col">Dates</th><th scope="col">Days</th><th scope="col">Reason</th><th scope="col">Decision</th></tr></thead>
          <tbody>{list.data.map((l) => (
            <tr key={l.id}>
              <td>{l.employee} <span className="meta">{l.employee_no}</span></td><td>{humanize(l.leave_type)}</td>
              <td>{formatDate(l.start_date)}{l.end_date !== l.start_date ? ` – ${formatDate(l.end_date)}` : ""}</td><td>{l.days}</td><td>{l.reason ?? "—"}</td>
              <td>{l.status !== "pending" ? <StatusBadge status={l.status} /> : l.is_mine ? <span className="meta">Your own request; someone else decides</span> : canDecide ? <div className="btn-row">
                <button type="button" className="btn btn-primary btn-sm" onClick={() => decide(l, true)}>Approve</button>
                <button type="button" className="btn btn-ghost btn-sm" onClick={() => decide(l, false)}>Reject</button>
              </div> : <StatusBadge status={l.status} />}</td>
            </tr>))}
          </tbody></table></div>
      )}
    </div>
  );
}

export default function Page() {
  return <ModuleGate slug="hr"><Hr /></ModuleGate>;
}
