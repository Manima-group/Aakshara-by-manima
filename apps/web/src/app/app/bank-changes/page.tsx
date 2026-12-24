"use client";

import { type FormEvent, useState } from "react";
import { ModuleGate } from "@/components/app/ModuleGate";
import { Field, PageHead, StatusBadge } from "@/design/components";
import { ApiErrorView, EmptyState, LoadingState } from "@/design/states";
import { api } from "@/lib/api";
import { formatDateTime } from "@/lib/format";
import { useSession } from "@/lib/session";
import { useApi } from "@/lib/useApi";

type Req = { id: string; employee: string | null; employee_no: string | null; old_last4: string | null; new_last4: string; bank_name: string; reason: string; status: string;
  requested_by: string | null; mine: boolean; decided_by: string | null; decision_note: string | null; requested_at: string };
type Emp = { id: string; employee_no: string; full_name: string };

function BankChanges() {
  const { caps } = useSession();
  const canAsk = !!caps?.permissions.includes("people.employee.update");
  const list = useApi<{ items: Req[]; can_approve: boolean }>("/people/bank-changes");
  const emps = useApi<Emp[] | { items: Emp[] }>(canAsk ? "/people/employees" : null);
  const staff = Array.isArray(emps.data) ? emps.data : emps.data?.items ?? [];
  const [f, setF] = useState({ employee_id: "", new_last4: "", bank_name: "", reason: "" });
  const [notes, setNotes] = useState<Record<string, string>>({});
  const [err, setErr] = useState<unknown>(null);
  async function ask(e: FormEvent) {
    e.preventDefault(); setErr(null);
    try { await api(`/people/employees/${f.employee_id}/bank-change`, { body: { new_last4: f.new_last4, bank_name: f.bank_name, reason: f.reason } }); setF({ employee_id: "", new_last4: "", bank_name: "", reason: "" }); list.reload(); } catch (x) { setErr(x); }
  }
  async function decide(id: string, approve: boolean) {
    setErr(null);
    try { await api(`/people/bank-changes/${id}/decide`, { body: { approve, note: notes[id] || null } }); list.reload(); } catch (x) { setErr(x); }
  }
  return (
    <>
      <PageHead title="Salary bank changes" crumbs={[{ href: "/app", label: "Home" }, { label: "Salary bank changes" }]}>
        <p className="muted">A change to the account a salary is paid into needs a reason and a payroll officer’s approval. Neither the person who asked nor the employee can approve it. Only the last four digits are kept here.</p>
      </PageHead>
      {err ? <ApiErrorView error={err} /> : null}
      <div className="grid-2">
        <section className="card stack" aria-labelledby="bc-h">
          <h2 id="bc-h" className="h3">Requests</h2>
          {list.loading ? <LoadingState /> : list.error ? <ApiErrorView error={list.error} onRetry={list.reload} /> : !list.data?.items.length ? <EmptyState title="No bank changes" /> : (
            <ul className="item-list">{list.data.items.map((r) => (
              <li key={r.id}><div className="stack" style={{ gap: 4 }}>
                <div><strong>{r.employee}</strong> <span className="meta">{r.employee_no}</span> <StatusBadge status={r.status} /></div>
                <div>{r.old_last4 ? `••••${r.old_last4}` : "No account"} → ••••{r.new_last4} at {r.bank_name}</div>
                <div className="meta">{r.reason} · asked by {r.requested_by}, {formatDateTime(r.requested_at)}{r.decided_by ? ` · decided by ${r.decided_by}${r.decision_note ? `: ${r.decision_note}` : ""}` : ""}</div>
                {r.status === "pending" && list.data?.can_approve && !r.mine && (
                  <div className="btn-row">
                    <label className="sr-only" htmlFor={`bn-${r.id}`}>Note</label>
                    <input id={`bn-${r.id}`} className="input" placeholder="Note, for example: checked passbook copy" value={notes[r.id] ?? ""} onChange={(e) => setNotes({ ...notes, [r.id]: e.target.value })} />
                    <button type="button" className="btn btn-primary btn-sm" onClick={() => decide(r.id, true)}>Approve</button>
                    <button type="button" className="btn btn-ghost btn-sm" onClick={() => decide(r.id, false)}>Reject</button>
                  </div>)}
              </div></li>))}
            </ul>
          )}
        </section>
        {canAsk && (
          <form className="card stack" onSubmit={ask} aria-labelledby="ba-h">
            <h2 id="ba-h" className="h3">Ask for a change</h2>
            <div className="form-grid">
              <Field id="ba-e" label="Employee" required>{(a) => <select {...a} className="select" value={f.employee_id} onChange={(e) => setF({ ...f, employee_id: e.target.value })}><option value="">Choose</option>{staff.map((x) => <option key={x.id} value={x.id}>{x.employee_no} · {x.full_name}</option>)}</select>}</Field>
              <Field id="ba-l" label="New account, last 4 digits" required>{(a) => <input {...a} className="input" inputMode="numeric" maxLength={4} value={f.new_last4} onChange={(e) => setF({ ...f, new_last4: e.target.value })} />}</Field>
              <Field id="ba-b" label="Bank" required>{(a) => <input {...a} className="input" value={f.bank_name} onChange={(e) => setF({ ...f, bank_name: e.target.value })} />}</Field>
              <Field id="ba-r" label="Reason" required>{(a) => <input {...a} className="input" value={f.reason} onChange={(e) => setF({ ...f, reason: e.target.value })} />}</Field>
            </div>
            <div className="btn-row"><button type="submit" className="btn btn-primary btn-sm" disabled={!f.employee_id || !/^\d{4}$/.test(f.new_last4) || f.bank_name.length < 2 || f.reason.trim().length < 5}>Send for approval</button></div>
          </form>
        )}
      </div>
    </>
  );
}

export default function Page() {
  return <ModuleGate slug="bank-changes"><BankChanges /></ModuleGate>;
}
