"use client";

import { useState } from "react";
import { ModuleGate } from "@/components/app/ModuleGate";
import { ConfirmDialog, Field, MoneyText, PageHead, StatusBadge } from "@/design/components";
import { ApiErrorView, EmptyState, LoadingState } from "@/design/states";
import { api } from "@/lib/api";
import { humanize } from "@/lib/format";
import { useSession } from "@/lib/session";
import { useApi } from "@/lib/useApi";

type Run = { id: string; period: string; status: string; gross_minor: number; deductions_minor: number; net_minor: number; warnings: string[]; bank_export_generated: boolean; payment_confirmed: boolean };
type Line = { id: string; employee: string | null; employee_no: string | null; paid_days: number; period_days: number; gross_minor: number; deductions_minor: number; net_minor: number; exception: string | null; held: boolean };
type RunDetail = Run & { lines: Line[]; can_approve: boolean };

const STEPS = ["draft", "validated", "approved", "locked"];
const warning = (w: string) => {
  const [code, arg] = w.split(":");
  return code === "statutory_rule_unverified" ? `statutory rule ${arg.replaceAll("_", " ")} is not yet verified by HR/finance` : humanize(w);
};

function Payroll() {
  const { caps } = useSession();
  const can = (p: string) => !!caps?.permissions.includes(p);
  const runs = useApi<Run[]>("/people/payroll-runs");
  const [open, setOpen] = useState<string | null>(null);
  const [period, setPeriod] = useState(() => { const d = new Date(); d.setMonth(d.getMonth() - 1); return d.toISOString().slice(0, 7); });
  const [err, setErr] = useState<unknown>(null);
  async function create(e: React.FormEvent) {
    e.preventDefault(); setErr(null);
    try { const r = await api<Run>("/people/payroll-runs", { body: { period } }); runs.reload(); setOpen(r.id); } catch (x) { setErr(x); }
  }
  return (
    <>
      <PageHead title="Payroll" crumbs={[{ href: "/app", label: "Home" }, { label: "Payroll" }]}>
        <p className="muted">Prepare the month&apos;s run, resolve or hold exception lines, then a different person approves it. Locking issues payslips and posts the salary journal. Opening a run is recorded in the salary access log.</p>
      </PageHead>
      <section className="card stack">
        {can("people.payroll.run") && (
          <form className="filter-bar" onSubmit={create}>
            <label htmlFor="pr-period">Month</label>
            <input id="pr-period" className="input" type="month" style={{ width: "auto" }} value={period} onChange={(e) => setPeriod(e.target.value)} />
            <button type="submit" className="btn btn-primary btn-sm">Prepare run</button>
          </form>
        )}
        {err ? <ApiErrorView error={err} /> : null}
        {runs.loading ? <LoadingState /> : runs.error ? <ApiErrorView error={runs.error} onRetry={runs.reload} /> : !runs.data?.length ? <EmptyState title="No payroll runs yet" /> : (
          <div className="table-wrap" tabIndex={0}><table className="data"><caption className="sr-only">Payroll runs</caption>
            <thead><tr><th scope="col">Month</th><th scope="col">Gross</th><th scope="col">Deductions</th><th scope="col">Net</th><th scope="col">Status</th><th scope="col"><span className="sr-only">Open</span></th></tr></thead>
            <tbody>{runs.data.map((r) => (
              <tr key={r.id}>
                <td>{r.period}</td><td><MoneyText minor={r.gross_minor} /></td><td><MoneyText minor={r.deductions_minor} /></td><td><MoneyText minor={r.net_minor} /></td>
                <td><StatusBadge status={r.status} />{r.payment_confirmed ? <span className="meta"> · paid</span> : null}</td>
                <td><button type="button" className="btn btn-ghost btn-sm" aria-expanded={open === r.id} onClick={() => setOpen(open === r.id ? null : r.id)}>{open === r.id ? "Close" : "Open"}</button></td>
              </tr>))}
            </tbody></table></div>
        )}
      </section>
      {open && <RunPanel key={open} id={open} can={can} onChange={runs.reload} />}
    </>
  );
}

function RunPanel({ id, can, onChange }: { id: string; can: (p: string) => boolean; onChange: () => void }) {
  const run = useApi<RunDetail>(`/people/payroll-runs/${id}`);
  const [hold, setHold] = useState<Line | null>(null);
  const [reason, setReason] = useState("");
  const [confirmPay, setConfirmPay] = useState(false);
  const [bankRef, setBankRef] = useState("");
  const [err, setErr] = useState<unknown>(null);
  const [msg, setMsg] = useState("");
  async function act(path: string, body: unknown, done: string) {
    setErr(null);
    try { await api(`/people/payroll-runs/${id}${path}`, { body }); setMsg(done); run.reload(); onChange(); } catch (x) { setErr(x); }
  }
  if (run.loading && !run.data) return <LoadingState />;
  if (run.error) return <ApiErrorView error={run.error} />;
  const r = run.data!;
  const editable = r.status === "draft" || r.status === "validated";
  const openExceptions = r.lines.filter((l) => l.exception && !l.held).length;
  return (
    <section className="card stack" aria-label={`Payroll ${r.period}`} style={{ marginTop: 16 }}>
      <h2 className="h3">Payroll {r.period}</h2>
      <ol className="journey" aria-label="Run progress">
        {STEPS.map((s, i) => { const at = STEPS.indexOf(r.status); return <li key={s} aria-current={i === at ? "step" : undefined} className={i < at ? "done" : i === at ? "now" : ""}>{humanize(s)}</li>; })}
      </ol>
      {r.warnings.length > 0 && <div className="card next-step"><strong>Check before approving:</strong> {r.warnings.map(warning).join("; ")}</div>}
      {msg && <p role="status">{msg}</p>}
      {err ? <ApiErrorView error={err} /> : null}
      <div className="table-wrap" tabIndex={0}><table className="data"><caption className="sr-only">Lines</caption>
        <thead><tr><th scope="col">Staff</th><th scope="col">Paid days</th><th scope="col">Gross</th><th scope="col">Deductions</th><th scope="col">Net</th><th scope="col">Note</th>{editable && can("people.payroll.run") && <th scope="col">Hold</th>}</tr></thead>
        <tbody>{r.lines.map((l) => (
          <tr key={l.id} className={l.exception && !l.held ? "row-warn" : undefined}>
            <td>{l.employee} <span className="meta">{l.employee_no}</span></td><td>{l.paid_days}/{l.period_days}</td>
            <td><MoneyText minor={l.gross_minor} /></td><td><MoneyText minor={l.deductions_minor} /></td><td><MoneyText minor={l.net_minor} /></td>
            <td>{l.held ? "Held" : l.exception ? humanize(l.exception) : ""}</td>
            {editable && can("people.payroll.run") && <td><button type="button" className="btn btn-ghost btn-sm" onClick={() => setHold(l)}>{l.held ? "Release" : "Hold"}</button></td>}
          </tr>))}
        </tbody>
        <tfoot><tr><th scope="row">Total</th><td /><td><MoneyText minor={r.gross_minor} /></td><td><MoneyText minor={r.deductions_minor} /></td><td><MoneyText minor={r.net_minor} /></td><td colSpan={2} /></tr></tfoot>
      </table></div>
      <div className="btn-row">
        {r.status === "draft" && can("people.payroll.run") && <button type="button" className="btn btn-primary btn-sm" disabled={openExceptions > 0} onClick={() => act("/validate", {}, "Run validated. A different person can now approve it.")}>Validate{openExceptions ? ` (${openExceptions} exception${openExceptions > 1 ? "s" : ""} to hold first)` : ""}</button>}
        {r.status === "validated" && can("people.payroll.approve") && (r.can_approve
          ? <button type="button" className="btn btn-primary btn-sm" onClick={() => act("/approve", {}, "Run approved.")}>Approve</button>
          : <span className="meta">You prepared this run; someone else approves it.</span>)}
        {r.status === "approved" && can("people.payroll.lock") && <button type="button" className="btn btn-primary btn-sm" onClick={() => act("/lock", {}, "Run locked. Payslips are being issued and the salary journal posted.")}>Lock and issue payslips</button>}
        {r.status === "locked" && can("people.payroll.approve") && <a className="btn btn-ghost btn-sm" href={`/api/v1/people/payroll-runs/${r.id}/bank-export`} download onClick={() => setTimeout(run.reload, 1500)}>Download bank file</a>}
        {r.status === "locked" && r.bank_export_generated && !r.payment_confirmed && can("people.payroll.approve") && <button type="button" className="btn btn-primary btn-sm" onClick={() => setConfirmPay(true)}>Confirm bank payment</button>}
        {r.payment_confirmed && <StatusBadge status="paid" />}
      </div>
      <ConfirmDialog open={!!hold} title={`${hold?.held ? "Release" : "Hold"} ${hold?.employee ?? ""}`} confirmLabel={hold?.held ? "Release" : "Hold"} onCancel={() => setHold(null)}
        onConfirm={() => { const l = hold!; setHold(null); act(`/lines/${l.id}/hold`, { held: !l.held, reason }, `${l.employee} ${l.held ? "released" : "held"}. Validate again.`); setReason(""); }}>
        <Field id="pr-why" label="Reason" required>{(a) => <input {...a} className="input" value={reason} onChange={(e) => setReason(e.target.value)} />}</Field>
      </ConfirmDialog>
      <ConfirmDialog open={confirmPay} title="Confirm the bank has paid this run" confirmLabel="Confirm payment" onCancel={() => setConfirmPay(false)}
        onConfirm={() => { setConfirmPay(false); act("/confirm-payment", { bank_reference: bankRef }, "Payment confirmed."); }}>
        <Field id="pr-ref" label="Bank reference" required>{(a) => <input {...a} className="input" value={bankRef} onChange={(e) => setBankRef(e.target.value)} />}</Field>
      </ConfirmDialog>
    </section>
  );
}

export default function Page() {
  return <ModuleGate slug="payroll"><Payroll /></ModuleGate>;
}
