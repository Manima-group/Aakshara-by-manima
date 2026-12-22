"use client";

import Link from "next/link";
import { useState } from "react";
import { ModuleGate } from "@/components/app/ModuleGate";
import { ConfirmDialog, MoneyText, PageHead, StatusBadge, Tabs } from "@/design/components";
import { ApiErrorView, EmptyState, LoadingState } from "@/design/states";
import { api } from "@/lib/api";
import { formatDate, humanize } from "@/lib/format";
import { useSession } from "@/lib/session";
import { useApi } from "@/lib/useApi";

type Due = { student_id: string; student_name: string | null; admission_no: string | null; due_minor: number; overdue_minor: number; oldest_due_date: string | null; days_overdue: number };
type Dues = { as_of: string; students: number; total_due_minor: number; total_overdue_minor: number; items: Due[] };
type Inv = { id: string; number: string; student_id: string; student_name: string | null; admission_no: string | null; total_minor: number; paid_minor: number; due_minor: number; due_date: string | null; status: string };
type Ver = { id: string; version_no: number; status: string; total_minor: number; lines: { fee_head: string; amount_minor: number; description: string | null; due_date: string | null }[]; published_at: string | null };
type Tpl = { id: string; code: string; name: string; versions: Ver[] };
type Preview = { students: number; already_invoiced: number; to_invoice: number; total_per_student_minor: number };
type Conc = { id: string; kind: string; amount_minor: number; status: string; reason: string; student_id: string; student_name: string; admission_no: string; fee_head: string; requested_by_me: boolean };

function Fees() {
  const { caps } = useSession();
  const can = (p: string) => !!caps?.permissions.includes(p);
  const [tab, setTab] = useState("dues");
  const tabs = [
    { id: "dues", label: "Who owes" },
    { id: "invoices", label: "Invoices" },
    ...(can("finance.fee.read") ? [{ id: "plans", label: "Fee plans" }] : []),
    ...(can("finance.invoice.approve") || can("finance.invoice.adjust") ? [{ id: "concessions", label: "Concessions" }] : []),
  ];
  return (
    <>
      <PageHead title="Fees & invoices" crumbs={[{ href: "/app", label: "Home" }, { label: "Fees & invoices" }]}>
        <p className="muted">Outstanding balances by student, every invoice, the fee plans that generate them, and concessions waiting for approval. Collect at the <Link href="/app/cashier">Cashier counter</Link>.</p>
      </PageHead>
      <Tabs tabs={tabs} active={tab} onChange={setTab} label="Fee sections" />
      <div role="tabpanel" id={`panel-${tab}`} aria-labelledby={`tab-${tab}`} className="card">
        {tab === "dues" && <DuesTab canCollect={can("finance.cashier.operate")} />}
        {tab === "invoices" && <Invoices />}
        {tab === "plans" && <Plans canPublish={can("finance.fee.administer")} canAssess={can("finance.invoice.create")} />}
        {tab === "concessions" && <Concessions canDecide={can("finance.invoice.approve")} />}
      </div>
    </>
  );
}

function DuesTab({ canCollect }: { canCollect: boolean }) {
  const [overdue, setOverdue] = useState(false);
  const d = useApi<Dues>(`/finance/dues${overdue ? "?overdue_only=true" : ""}`);
  return (
    <div className="stack">
      <div className="filter-bar">
        <label><input type="checkbox" checked={overdue} onChange={(e) => setOverdue(e.target.checked)} /> Overdue only</label>
      </div>
      {d.loading ? <LoadingState /> : d.error ? <ApiErrorView error={d.error} onRetry={d.reload} /> : !d.data?.items.length ? <EmptyState title="Nobody owes anything" /> : (
        <>
          <div className="kpi-grid">
            <div className="kpi card"><div className="kpi-label">Students with a balance</div><div className="kpi-value">{d.data.students}</div></div>
            <div className="kpi card"><div className="kpi-label">Total outstanding</div><div className="kpi-value"><MoneyText minor={d.data.total_due_minor} /></div></div>
            <div className="kpi card"><div className="kpi-label">Overdue</div><div className="kpi-value"><MoneyText minor={d.data.total_overdue_minor} /></div></div>
          </div>
          <div className="table-wrap" tabIndex={0}><table className="data"><caption className="sr-only">Dues by student</caption>
            <thead><tr><th scope="col">Student</th><th scope="col">Outstanding</th><th scope="col">Overdue</th><th scope="col">Oldest due</th><th scope="col">Action</th></tr></thead>
            <tbody>{d.data.items.map((x) => (
              <tr key={x.student_id} className={x.overdue_minor ? "row-warn" : undefined}>
                <td><Link href={`/app/students/${x.student_id}?tab=fees`}>{x.student_name}</Link> <span className="meta">{x.admission_no}</span></td>
                <td><MoneyText minor={x.due_minor} /></td><td>{x.overdue_minor ? <MoneyText minor={x.overdue_minor} /> : "—"}</td>
                <td>{formatDate(x.oldest_due_date)}{x.days_overdue ? <span className="meta"> · {x.days_overdue} days late</span> : null}</td>
                <td>{canCollect && <Link className="btn btn-ghost btn-sm" href={`/app/cashier?student=${x.student_id}`}>Collect</Link>}</td>
              </tr>))}
            </tbody></table></div>
          <p className="small muted">As of {formatDate(d.data.as_of)}.</p>
        </>
      )}
    </div>
  );
}

function Invoices() {
  const [status, setStatus] = useState("");
  const list = useApi<{ items: Inv[] }>(`/finance/invoices?limit=200${status ? `&status=${status}` : ""}`);
  return (
    <div className="stack">
      <div className="filter-bar">
        <label htmlFor="iv-s">Status</label>
        <select id="iv-s" className="select" style={{ width: "auto" }} value={status} onChange={(e) => setStatus(e.target.value)}>
          {["", "open", "partially_paid", "paid", "cancelled"].map((s) => <option key={s} value={s}>{s ? humanize(s) : "All"}</option>)}
        </select>
      </div>
      {list.loading ? <LoadingState /> : list.error ? <ApiErrorView error={list.error} onRetry={list.reload} /> : !list.data?.items.length ? <EmptyState title="No invoices" /> : (
        <div className="table-wrap" tabIndex={0}><table className="data"><caption className="sr-only">Invoices</caption>
          <thead><tr><th scope="col">Invoice</th><th scope="col">Student</th><th scope="col">Total</th><th scope="col">Paid</th><th scope="col">Due</th><th scope="col">Due date</th><th scope="col">Status</th></tr></thead>
          <tbody>{list.data.items.map((i) => (
            <tr key={i.id}>
              <td>{i.number}</td><td><Link href={`/app/students/${i.student_id}?tab=fees`}>{i.student_name}</Link> <span className="meta">{i.admission_no}</span></td>
              <td><MoneyText minor={i.total_minor} /></td><td><MoneyText minor={i.paid_minor} /></td><td><MoneyText minor={i.due_minor} /></td>
              <td>{formatDate(i.due_date)}</td><td><StatusBadge status={i.status} /></td>
            </tr>))}
          </tbody></table></div>
      )}
    </div>
  );
}

function Plans({ canPublish, canAssess }: { canPublish: boolean; canAssess: boolean }) {
  const list = useApi<Tpl[]>("/finance/fee-templates");
  const [assess, setAssess] = useState<{ t: Tpl; v: Ver; p: Preview } | null>(null);
  const [err, setErr] = useState<unknown>(null);
  const [msg, setMsg] = useState("");
  async function publish(v: Ver) {
    setErr(null);
    try { await api(`/finance/fee-template-versions/${v.id}/publish`, { body: {} }); setMsg(`Version ${v.version_no} published.`); list.reload(); } catch (x) { setErr(x); }
  }
  async function preview(t: Tpl, v: Ver) {
    setErr(null);
    try { setAssess({ t, v, p: await api<Preview>(`/finance/fee-template-versions/${v.id}/assess-preview`) }); } catch (x) { setErr(x); }
  }
  async function run() {
    const a = assess!; setAssess(null); setErr(null);
    try { const r = await api<{ created: number; skipped_existing: number }>(`/finance/fee-template-versions/${a.v.id}/assess`, { body: {} }); setMsg(`${r.created} invoices raised from ${a.t.name}${r.skipped_existing ? `; ${r.skipped_existing} students already had one` : ""}.`); } catch (x) { setErr(x); }
  }
  if (list.loading) return <LoadingState />;
  if (list.error) return <ApiErrorView error={list.error} onRetry={list.reload} />;
  return (
    <div className="stack">
      {msg && <p role="status">{msg}</p>}
      {err ? <ApiErrorView error={err} /> : null}
      {!list.data?.length ? <EmptyState title="No fee plans yet" /> : list.data.map((t) => (
        <section key={t.id} className="card" aria-label={t.name}>
          <h2 className="h4">{t.name} <span className="meta">{t.code}</span></h2>
          {t.versions.map((v) => (
            <div key={v.id} className="stack" style={{ marginBottom: 12 }}>
              <div className="filter-bar">
                <strong>Version {v.version_no}</strong> <StatusBadge status={v.status} /> <span className="meta">Total <MoneyText minor={v.total_minor} /> per student</span>
                {v.status === "draft" && canPublish && <button type="button" className="btn btn-ghost btn-sm" onClick={() => publish(v)}>Publish</button>}
                {v.status === "published" && canAssess && <button type="button" className="btn btn-primary btn-sm" onClick={() => preview(t, v)}>Raise invoices</button>}
              </div>
              <ul className="bed-list">{v.lines.map((l, i) => <li key={i}>{l.description ?? humanize(l.fee_head)} · <MoneyText minor={l.amount_minor} />{l.due_date ? <span className="meta"> · due {formatDate(l.due_date)}</span> : null}</li>)}</ul>
            </div>
          ))}
        </section>
      ))}
      <ConfirmDialog open={!!assess} title={`Raise invoices from ${assess?.t.name ?? ""}`} confirmLabel={`Raise ${assess?.p.to_invoice ?? 0} invoice${assess?.p.to_invoice === 1 ? "" : "s"}`} onCancel={() => setAssess(null)} onConfirm={run}
        body={assess ? <p>{assess.p.students} students are enrolled in this plan&apos;s year and class. {assess.p.already_invoiced} already have an invoice from this version and are skipped. Each new invoice is <MoneyText minor={assess.p.total_per_student_minor} />.</p> : null} />
    </div>
  );
}

function Concessions({ canDecide }: { canDecide: boolean }) {
  const list = useApi<Conc[]>("/finance/concessions?status=requested");
  const [err, setErr] = useState<unknown>(null);
  const [msg, setMsg] = useState("");
  async function decide(c: Conc, approve: boolean) {
    setErr(null);
    try { await api(`/finance/concessions/${c.id}/decide`, { body: { approve } }); setMsg(`Concession for ${c.student_name} ${approve ? "approved" : "rejected"}.`); list.reload(); } catch (x) { setErr(x); }
  }
  return (
    <div className="stack">
      {msg && <p role="status">{msg}</p>}
      {err ? <ApiErrorView error={err} /> : null}
      {list.loading ? <LoadingState /> : list.error ? <ApiErrorView error={list.error} /> : !list.data?.length ? <EmptyState title="No concessions waiting" /> : (
        <div className="table-wrap" tabIndex={0}><table className="data"><caption className="sr-only">Concessions</caption>
          <thead><tr><th scope="col">Student</th><th scope="col">Fee</th><th scope="col">Kind</th><th scope="col">Amount</th><th scope="col">Reason</th><th scope="col">Decision</th></tr></thead>
          <tbody>{list.data.map((c) => (
            <tr key={c.id}>
              <td>{c.student_name} <span className="meta">{c.admission_no}</span></td><td>{humanize(c.fee_head)}</td><td>{humanize(c.kind)}</td>
              <td><MoneyText minor={c.amount_minor} /></td><td>{c.reason}</td>
              <td>{c.requested_by_me ? <span className="meta">You requested this; someone else decides</span> : canDecide ? <div className="btn-row">
                <button type="button" className="btn btn-primary btn-sm" onClick={() => decide(c, true)}>Approve</button>
                <button type="button" className="btn btn-ghost btn-sm" onClick={() => decide(c, false)}>Reject</button>
              </div> : <StatusBadge status={c.status} />}</td>
            </tr>))}
          </tbody></table></div>
      )}
    </div>
  );
}

export default function Page() {
  return <ModuleGate slug="fees"><Fees /></ModuleGate>;
}
