"use client";

import { useState } from "react";
import { ModuleGate } from "@/components/app/ModuleGate";
import { Field, MoneyText, PageHead, StatusBadge } from "@/design/components";
import { ApiErrorView, EmptyState, LoadingState } from "@/design/states";
import { api } from "@/lib/api";
import { formatDate, humanize } from "@/lib/format";
import { useSession } from "@/lib/session";
import { useApi } from "@/lib/useApi";

type Me = { linked: boolean; full_name: string; employee_no: string; leave_balances: { leave_type: string; year: number; days: number }[] };
type Leave = { id: string; leave_type: string; start_date: string; end_date: string; days: number; status: string; reason: string | null };
type Slip = { period: string; gross_minor: number; deductions_minor: number; net_minor: number };

const today = () => new Date().toLocaleDateString("en-CA");

/** Staff self-service: own leave balance, leave requests and payslips. */
function MyHr() {
  const { caps } = useSession();
  const me = useApi<Me>("/people/me?optional=true");
  const linked = !!me.data?.linked;
  const leave = useApi<Leave[]>(linked ? "/people/me/leave-requests" : null);
  const payroll = caps?.features["people.payroll"]?.state === "enabled";
  const slips = useApi<Slip[]>(payroll && linked ? "/people/me/payslips" : null);
  const [f, setF] = useState({ leave_type: "casual", start_date: today(), end_date: today(), half_day: false, reason: "" });
  const [err, setErr] = useState<unknown>(null);
  const [msg, setMsg] = useState("");
  async function apply(e: React.FormEvent) {
    e.preventDefault(); setErr(null); setMsg("");
    try { await api("/people/leave-requests", { body: { ...f, end_date: f.half_day ? f.start_date : f.end_date, reason: f.reason || null } }); setMsg("Leave request sent to HR."); leave.reload(); } catch (x) { setErr(x); }
  }
  if (me.loading || me.error || !linked) return (
    <>
      <PageHead title="My leave & payslips" crumbs={[{ href: "/app", label: "Home" }, { label: "My leave & payslips" }]} />
      {me.loading ? <LoadingState /> : !me.error
        ? <EmptyState title="No staff record linked to your account">HR links your sign-in to your staff record on People &amp; HR. Leave and payslips appear here after that.</EmptyState>
        : <ApiErrorView error={me.error} onRetry={me.reload} />}
    </>
  );
  const year = new Date().getFullYear();
  return (
    <>
      <PageHead title="My leave & payslips" crumbs={[{ href: "/app", label: "Home" }, { label: "My leave & payslips" }]}>
        <p className="muted">{me.data!.full_name} · {me.data!.employee_no}</p>
      </PageHead>
      <div className="grid-2">
        <section className="card stack" aria-labelledby="ml-h">
          <h2 id="ml-h" className="h3">Apply for leave</h2>
          <p className="small">Balance {year}: {me.data!.leave_balances.filter((b) => b.year === year).map((b) => `${humanize(b.leave_type)} ${b.days} days`).join(" · ") || "opens with your first request this year"}</p>
          <form className="stack" onSubmit={apply}>
            <Field id="ml-type" label="Type">{(a) => <select {...a} className="select" value={f.leave_type} onChange={(e) => setF({ ...f, leave_type: e.target.value })}>
              {["casual", "sick", "earned", "unpaid"].map((t) => <option key={t} value={t}>{humanize(t)}</option>)}</select>}</Field>
            <div className="grid-2">
              <Field id="ml-from" label="From" required>{(a) => <input {...a} className="input" type="date" required value={f.start_date} onChange={(e) => setF({ ...f, start_date: e.target.value })} />}</Field>
              {!f.half_day && <Field id="ml-to" label="To" required>{(a) => <input {...a} className="input" type="date" required min={f.start_date} value={f.end_date} onChange={(e) => setF({ ...f, end_date: e.target.value })} />}</Field>}
            </div>
            <label><input type="checkbox" checked={f.half_day} onChange={(e) => setF({ ...f, half_day: e.target.checked })} /> Half day</label>
            <Field id="ml-why" label="Reason">{(a) => <input {...a} className="input" value={f.reason} onChange={(e) => setF({ ...f, reason: e.target.value })} />}</Field>
            {msg && <p role="status">{msg}</p>}
            {err ? <ApiErrorView error={err} /> : null}
            <div><button type="submit" className="btn btn-primary btn-sm">Send request</button></div>
          </form>
        </section>
        <section className="card stack" aria-labelledby="mr-h">
          <h2 id="mr-h" className="h3">My requests</h2>
          {leave.loading ? <LoadingState /> : !leave.data?.length ? <EmptyState title="No leave requests yet" /> : (
            <ul className="bed-list">{leave.data.map((l) => (
              <li key={l.id}><StatusBadge status={l.status} /> {humanize(l.leave_type)} · {formatDate(l.start_date)}{l.end_date !== l.start_date ? ` – ${formatDate(l.end_date)}` : ""} <span className="meta">{l.days} day{l.days === 1 ? "" : "s"}</span></li>))}
            </ul>
          )}
        </section>
      </div>
      {payroll && (
        <section className="card" aria-labelledby="ps-h" style={{ marginTop: 16 }}>
          <h2 id="ps-h" className="h3">Payslips</h2>
          {slips.loading ? <LoadingState /> : slips.error ? <ApiErrorView error={slips.error} /> : !slips.data?.length ? <EmptyState title="No payslips yet">Payslips appear once a month&apos;s payroll is locked.</EmptyState> : (
            <div className="table-wrap" tabIndex={0}><table className="data"><caption className="sr-only">Payslips</caption>
              <thead><tr><th scope="col">Month</th><th scope="col">Gross</th><th scope="col">Deductions</th><th scope="col">Net pay</th></tr></thead>
              <tbody>{slips.data.map((s) => <tr key={s.period}><td>{s.period}</td><td><MoneyText minor={s.gross_minor} /></td><td><MoneyText minor={s.deductions_minor} /></td><td><MoneyText minor={s.net_minor} /></td></tr>)}</tbody>
            </table></div>
          )}
        </section>
      )}
    </>
  );
}

export default function Page() {
  return <ModuleGate slug="my-hr"><MyHr /></ModuleGate>;
}
