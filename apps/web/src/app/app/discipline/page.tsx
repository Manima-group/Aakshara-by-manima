"use client";

import { type FormEvent, useState } from "react";
import { ModuleGate } from "@/components/app/ModuleGate";
import { StudentFinder } from "@/components/app/StudentFinder";
import { ConfirmDialog, Field, PageHead, StatusBadge, Tabs } from "@/design/components";
import { ApiErrorView, EmptyState, LoadingState } from "@/design/states";
import { api } from "@/lib/api";
import { formatDate, humanize } from "@/lib/format";
import { useApi } from "@/lib/useApi";

type Row = { id: string; student_id: string; full_name: string; admission_no: string; occurred_on: string; category: string; status: string;
  description?: string; action_taken?: string | null; family_informed?: boolean };
const CATEGORIES = ["conduct", "bullying", "property", "academic_integrity", "safety", "attendance", "other"];

function Discipline() {
  const mine = useApi<{ items: Row[]; can_review: boolean }>("/discipline/mine");
  const [tab, setTab] = useState("report");
  const canReview = !!mine.data?.can_review;
  const tabs = [{ id: "report", label: "Report an incident" }, ...(canReview ? [{ id: "register", label: "Register" }] : [])];
  return (
    <>
      <PageHead title="Discipline" crumbs={[{ href: "/app", label: "Home" }, { label: "Discipline" }]}>
        <p className="muted">A private record of student conduct incidents. Teachers report incidents for students they teach and see only whether their reports are open or closed. Only the principal reads the details and records the action taken.</p>
      </PageHead>
      {mine.loading ? <LoadingState /> : mine.error ? <ApiErrorView error={mine.error} onRetry={mine.reload} /> : (
        <>
          <Tabs tabs={tabs} active={tab} onChange={setTab} label="Discipline" />
          <div role="tabpanel" id={`panel-${tab}`} aria-labelledby={`tab-${tab}`} style={{ paddingTop: 12 }}>
            {tab === "register" && canReview ? <Register /> : <Report rows={mine.data!.items} reload={mine.reload} />}
          </div>
        </>
      )}
    </>
  );
}

function Report({ rows, reload }: { rows: Row[]; reload: () => void }) {
  const [student, setStudent] = useState<string | null>(null);
  const [f, setF] = useState({ occurred_on: "", category: "conduct", description: "" });
  const [err, setErr] = useState<unknown>(null);
  const [msg, setMsg] = useState("");
  async function submit(e: FormEvent) {
    e.preventDefault(); setErr(null); setMsg("");
    try {
      await api("/discipline", { body: { student_id: student, ...f } });
      setMsg("Incident reported to the principal."); setF({ occurred_on: "", category: "conduct", description: "" }); setStudent(null); reload();
    } catch (x) { setErr(x); }
  }
  return (
    <div className="stack">
      <form onSubmit={submit} className="stack">
        <StudentFinder selected={student} onPick={setStudent} />
        <div className="form-grid">
          <Field id="dc-date" label="Date of incident" required>{(a) => <input {...a} className="input" type="date" value={f.occurred_on} onChange={(e) => setF({ ...f, occurred_on: e.target.value })} />}</Field>
          <Field id="dc-cat" label="Category" required>{(a) => (
            <select {...a} className="select" value={f.category} onChange={(e) => setF({ ...f, category: e.target.value })}>
              {CATEGORIES.map((c) => <option key={c} value={c}>{humanize(c)}</option>)}
            </select>)}</Field>
        </div>
        <Field id="dc-what" label="What happened" required hint="Facts only: when, where, who saw it. At least 10 characters.">{(a) => <textarea {...a} className="input" rows={4} maxLength={4000} value={f.description} onChange={(e) => setF({ ...f, description: e.target.value })} />}</Field>
        {err ? <ApiErrorView error={err} /> : null}
        {msg && <p role="status">{msg}</p>}
        <div className="btn-row"><button type="submit" className="btn btn-primary" disabled={!student || !f.occurred_on || f.description.trim().length < 10}>Report incident</button></div>
      </form>
      <h2 className="h3">Your reports</h2>
      {!rows.length ? <p className="meta">You have not reported any incidents.</p> : (
        <div className="table-wrap" tabIndex={0}><table className="data"><caption className="sr-only">Your reports</caption>
          <thead><tr><th scope="col">Student</th><th scope="col">Date</th><th scope="col">Category</th><th scope="col">Status</th></tr></thead>
          <tbody>{rows.map((r) => <tr key={r.id}><td>{r.full_name} <span className="meta">{r.admission_no}</span></td><td>{formatDate(r.occurred_on)}</td><td>{humanize(r.category)}</td><td><StatusBadge status={r.status} /></td></tr>)}</tbody>
        </table></div>
      )}
    </div>
  );
}

function Register() {
  const [status, setStatus] = useState("open");
  const list = useApi<Row[]>(`/discipline${status ? `?status=${status}` : ""}`);
  const [pick, setPick] = useState<Row | null>(null);
  const [action, setAction] = useState("");
  const [informed, setInformed] = useState(false);
  const [err, setErr] = useState<unknown>(null);
  async function close() {
    if (!pick) return;
    setErr(null);
    try {
      await api(`/discipline/${pick.id}/close`, { body: { action_taken: action, family_informed: informed } });
      setPick(null); setAction(""); setInformed(false); list.reload();
    } catch (x) { setErr(x); }
  }
  return (
    <div className="stack">
      <div className="filter-bar">
        <label htmlFor="dc-status">Status</label>
        <select id="dc-status" className="select" style={{ width: "auto" }} value={status} onChange={(e) => setStatus(e.target.value)}>
          <option value="open">Open</option><option value="closed">Closed</option><option value="">All</option>
        </select>
      </div>
      {list.loading ? <LoadingState /> : list.error ? <ApiErrorView error={list.error} onRetry={list.reload} /> : !list.data?.length ? <EmptyState title="No incidents">Nothing to review.</EmptyState> : (
        <ul className="item-list">
          {list.data.map((r) => (
            <li key={r.id} className="stack">
              <div><strong>{r.full_name}</strong> <span className="meta">{r.admission_no} · {formatDate(r.occurred_on)} · {humanize(r.category)}</span> <StatusBadge status={r.status} /></div>
              <p>{r.description}</p>
              {r.status === "closed" ? <p className="meta">Action: {r.action_taken} {r.family_informed ? "(family informed)" : "(family not informed)"}</p> : (
                <div className="btn-row"><button type="button" className="btn btn-primary btn-sm" onClick={() => { setPick(r); setErr(null); }}>Record action and close</button></div>
              )}
            </li>))}
        </ul>
      )}
      <ConfirmDialog open={!!pick} title="Close incident" confirmLabel="Close incident" onCancel={() => setPick(null)} onConfirm={close}>
        <Field id="dc-action" label="Action taken" required>{(a) => <textarea {...a} className="input" rows={3} value={action} onChange={(e) => setAction(e.target.value)} />}</Field>
        <label className="check"><input type="checkbox" checked={informed} onChange={(e) => setInformed(e.target.checked)} /> The family has been informed</label>
        {err ? <ApiErrorView error={err} /> : null}
      </ConfirmDialog>
    </div>
  );
}

export default function Page() {
  return <ModuleGate slug="discipline"><Discipline /></ModuleGate>;
}
