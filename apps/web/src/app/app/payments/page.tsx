"use client";

import { useState } from "react";
import { ModuleGate } from "@/components/app/ModuleGate";
import { StudentFinder } from "@/components/app/StudentFinder";
import { ConfirmDialog, Field, FileViewer, MoneyText, PageHead, StatusBadge } from "@/design/components";
import { ApiErrorView, EmptyState, LoadingState } from "@/design/states";
import { api, apiUpload } from "@/lib/api";
import { MODE_LABEL } from "@/lib/finance-labels";
import { formatDateTime, formatMinor, humanize } from "@/lib/format";
import { useSession } from "@/lib/session";
import { useApi } from "@/lib/useApi";

type Rec = { id: string; number: string; financial_status: string } | null;
type Pay = { id: string; student_id: string | null; student_name: string | null; admission_no: string | null; mode: string; status: string; amount_minor: number; unallocated_minor: number; refunded_minor: number; reference: string | null; provider_payment_id: string | null; captured_at: string | null; created_at: string; receipt: Rec };
type Line = { invoice_line_id: string; invoice_no: string; description: string; fee_head: string; allocated_minor: number; refundable_minor: number };
type Refund = { id: string; amount_minor: number; status: string; reason: string; source: string };
type Detail = Pay & { refundable_minor: number; lines: Line[]; refunds: Refund[] };

const openReceipt = async (id: string) => (await api<{ url: string }>(`/receipts/${id}/pdf`)).url;

function Payments() {
  const [student, setStudent] = useState<string | null>(null);
  const [status, setStatus] = useState("");
  const [mode, setMode] = useState("");
  const [sel, setSel] = useState<string | null>(null);
  const qs = new URLSearchParams({ limit: "200", ...(student ? { student_id: student } : {}), ...(status ? { status } : {}), ...(mode ? { mode } : {}) });
  const list = useApi<{ items: Pay[] }>(`/finance/payments?${qs}`);
  const items = list.data?.items ?? [];
  const total = items.filter((p) => p.status === "captured").reduce((a, p) => a + p.amount_minor - p.refunded_minor, 0);
  return (
    <>
      <PageHead title="Payments" crumbs={[{ href: "/app", label: "Home" }, { label: "Payments" }]}>
        <p className="muted">Every fee payment, whether paid online, at the counter or by cheque. Open one to see which fees it paid, its receipt and any refunds. Cheques count only once they clear.</p>
      </PageHead>
      <div className="card stack">
        <StudentFinder selected={student} onPick={(id) => { setStudent(id); setSel(null); }} />
        <div className="filter-bar">
          <label htmlFor="py-st">Status</label>
          <select id="py-st" className="input" style={{ maxWidth: 200 }} value={status} onChange={(e) => setStatus(e.target.value)}>
            <option value="">All</option>
            {["captured", "pending_clearance", "failed", "reversed", "cancelled", "disputed"].map((s) => <option key={s} value={s}>{humanize(s)}</option>)}
          </select>
          <label htmlFor="py-mode">Paid by</label>
          <select id="py-mode" className="input" style={{ maxWidth: 200 }} value={mode} onChange={(e) => setMode(e.target.value)}>
            <option value="">Any way</option>
            {Object.entries(MODE_LABEL).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
          </select>
          {!list.loading && items.length > 0 && <span className="meta">{items.length} payment{items.length === 1 ? "" : "s"} · {formatMinor(total)} kept after refunds</span>}
        </div>
        {list.loading ? <LoadingState /> : list.error ? <ApiErrorView error={list.error} onRetry={list.reload} /> : !items.length ? <EmptyState title="No payments match" /> : (
          <div className="table-wrap" tabIndex={0}><table className="data"><caption className="sr-only">Payments</caption>
            <thead><tr><th scope="col">Date</th><th scope="col">Student</th><th scope="col">Paid by</th><th scope="col" className="num">Amount</th><th scope="col">Receipt</th><th scope="col">Status</th></tr></thead>
            <tbody>{items.map((p) => (
              <tr key={p.id} className={p.status === "pending_clearance" || p.status === "disputed" ? "row-warn" : undefined}>
                <td><button type="button" className="linklike" aria-expanded={sel === p.id} onClick={() => setSel(sel === p.id ? null : p.id)}>{formatDateTime(p.captured_at ?? p.created_at)}</button></td>
                <td>{p.student_name ?? "—"}<div className="meta">{p.admission_no}</div></td>
                <td>{MODE_LABEL[p.mode] ?? humanize(p.mode)}{p.reference ? <div className="meta">{p.reference}</div> : null}</td>
                <td className="num"><MoneyText minor={p.amount_minor} />{p.refunded_minor ? <div className="meta">−{formatMinor(p.refunded_minor)} refunded</div> : null}</td>
                <td>{p.receipt ? p.receipt.number : <span className="meta">—</span>}</td>
                <td><StatusBadge status={p.status} /></td>
              </tr>))}
            </tbody></table></div>
        )}
      </div>
      {sel && <PaymentDetail id={sel} onChange={list.reload} />}
    </>
  );
}

function PaymentDetail({ id, onChange }: { id: string; onChange: () => void }) {
  const { caps } = useSession();
  const can = (p: string) => !!caps?.permissions.includes(p);
  const refundsOn = caps?.features["finance.refund"]?.state === "enabled";
  const d = useApi<Detail>(`/finance/payments/${id}`);
  const [bounce, setBounce] = useState(false);
  const [reason, setReason] = useState("");
  const [err, setErr] = useState<unknown>(null);
  const [msg, setMsg] = useState<string | null>(null);
  const reload = () => { d.reload(); onChange(); };
  async function clear() {
    setErr(null);
    try { const r = await api<{ receipt: { number: string } }>(`/finance/payments/${id}/clear-cheque`, { body: {} }); setMsg(`Cheque cleared. Receipt ${r.receipt.number} issued.`); reload(); } catch (x) { setErr(x); }
  }
  async function doBounce() {
    setErr(null);
    try { await api(`/finance/payments/${id}/bounce-cheque`, { body: { reason } }); setBounce(false); setMsg("Cheque marked as bounced. The fees are open again."); reload(); } catch (x) { setErr(x); }
  }
  if (d.loading || !d.data) return <section className="card">{d.error ? <ApiErrorView error={d.error} onRetry={d.reload} /> : <LoadingState />}</section>;
  const p = d.data;
  return (
    <section className="card stack" aria-labelledby="pd-h">
      <div className="filter-bar">
        <h2 id="pd-h" style={{ fontSize: 18, margin: 0, flex: 1 }}>{formatMinor(p.amount_minor)} from {p.student_name ?? "—"}</h2>
        <StatusBadge status={p.status} />
      </div>
      <p className="meta">{MODE_LABEL[p.mode] ?? humanize(p.mode)}{p.reference ? ` · ${p.reference}` : ""}{p.provider_payment_id ? ` · gateway ref ${p.provider_payment_id}` : ""} · {formatDateTime(p.captured_at ?? p.created_at)}</p>
      {msg && <p role="status" className="card next-step">{msg}</p>}
      {err ? <ApiErrorView error={err} /> : null}
      {p.status === "pending_clearance" && (
        <div className="card next-step">
          <p>This cheque has not cleared yet, so no receipt has been issued.</p>
          <div className="btn-row">
            {can("finance.payment.approve") && <button type="button" className="btn btn-primary btn-sm" onClick={clear}>Cheque cleared</button>}
            {can("finance.payment.reverse") && <button type="button" className="btn btn-ghost btn-sm" onClick={() => setBounce(true)}>Cheque bounced</button>}
          </div>
        </div>
      )}
      {p.receipt && <div className="btn-row"><span>Receipt <strong>{p.receipt.number}</strong></span> <StatusBadge status={p.receipt.financial_status} /> <FileViewer fetchLink={() => openReceipt(p.receipt!.id)} label="Open receipt" /></div>}
      <h3 style={{ fontSize: 15, margin: 0 }}>What it paid for</h3>
      {!p.lines.length ? <p className="meta">Not allocated to any fee yet.{p.unallocated_minor ? ` ${formatMinor(p.unallocated_minor)} is held as advance.` : ""}</p> : (
        <div className="table-wrap" tabIndex={0}><table className="data"><caption className="sr-only">Fees paid by this payment</caption>
          <thead><tr><th scope="col">Invoice</th><th scope="col">Fee</th><th scope="col" className="num">Paid</th><th scope="col" className="num">Can be refunded</th></tr></thead>
          <tbody>{p.lines.map((l) => (
            <tr key={l.invoice_line_id}><td>{l.invoice_no}</td><td>{l.description}</td><td className="num"><MoneyText minor={l.allocated_minor} /></td><td className="num"><MoneyText minor={l.refundable_minor} /></td></tr>))}
            {p.unallocated_minor > 0 && <tr><td>—</td><td>Advance (not yet used)</td><td className="num"><MoneyText minor={p.unallocated_minor} /></td><td className="num"><MoneyText minor={p.unallocated_minor} /></td></tr>}
          </tbody></table></div>
      )}
      {p.refunds.length > 0 && (
        <>
          <h3 style={{ fontSize: 15, margin: 0 }}>Refunds</h3>
          <div className="table-wrap" tabIndex={0}><table className="data"><caption className="sr-only">Refunds of this payment</caption>
            <thead><tr><th scope="col" className="num">Amount</th><th scope="col">Reason</th><th scope="col">Status</th></tr></thead>
            <tbody>{p.refunds.map((r) => <tr key={r.id}><td className="num"><MoneyText minor={r.amount_minor} /></td><td>{r.reason}</td><td><StatusBadge status={r.status} /></td></tr>)}</tbody>
          </table></div>
        </>
      )}
      {refundsOn && can("finance.refund.request") && p.status === "captured" && p.refundable_minor > 0 && <RefundForm p={p} onDone={(m) => { setMsg(m); reload(); }} />}
      <ConfirmDialog open={bounce} title="Mark this cheque as bounced?" confirmLabel="Mark bounced" destructive onConfirm={doBounce} onCancel={() => setBounce(false)}>
        <Field id="pd-reason" label="Bank's reason" required>{(a) => <input {...a} className="input" value={reason} onChange={(e) => setReason(e.target.value)} />}</Field>
      </ConfirmDialog>
    </section>
  );
}

function RefundForm({ p, onDone }: { p: Detail; onDone: (m: string) => void }) {
  const opts = [...p.lines.filter((l) => l.refundable_minor > 0).map((l) => ({ id: l.invoice_line_id, label: `${l.description} (${l.invoice_no})`, max: l.refundable_minor, deposit: l.fee_head === "DEPOSIT" })),
    ...(p.unallocated_minor > 0 ? [{ id: "advance", label: "Advance (not yet used)", max: p.unallocated_minor, deposit: false }] : [])];
  const [file, setFile] = useState<File | null>(null);
  const [line, setLine] = useState(opts[0]?.id ?? "");
  const [rupees, setRupees] = useState("");
  const [reason, setReason] = useState("");
  const [err, setErr] = useState<unknown>(null);
  const pick = opts.find((o) => o.id === line);
  async function submit(e: React.FormEvent) {
    e.preventDefault(); setErr(null);
    const amount = Math.round(parseFloat(rupees) * 100);
    try {
      let evidence_file_id: string | null = null;
      if (file) {
        const form = new FormData();
        form.append("file", file);
        evidence_file_id = (await apiUpload<{ file_id: string }>("/finance/evidence", form)).file_id;
      }
      await api("/finance/refunds", { body: { payment_id: p.id, amount_minor: amount, reason, source: line === "advance" ? "advance" : "line", invoice_line_id: line === "advance" ? null : line, evidence_file_id } });
      onDone(`Refund of ${formatMinor(amount)} requested. A second person must approve it on the Refunds page.`);
    } catch (x) { setErr(x); }
  }
  if (!opts.length) return null;
  return (
    <form className="card stack" onSubmit={submit} aria-labelledby="rf-h">
      <h3 id="rf-h" style={{ fontSize: 15, margin: 0 }}>Request a refund</h3>
      <div className="grid-2">
        <Field id="rf-line" label="Refund against">{(a) => (
          <select {...a} className="input" value={line} onChange={(e) => setLine(e.target.value)}>
            {opts.map((o) => <option key={o.id} value={o.id}>{o.label} · up to {formatMinor(o.max)}</option>)}
          </select>)}</Field>
        <Field id="rf-amt" label="Amount (₹)" required hint={pick ? `Up to ${formatMinor(pick.max)}` : undefined}>{(a) => (
          <input {...a} className="input" type="number" min="1" step="0.01" max={pick ? pick.max / 100 : undefined} value={rupees} onChange={(e) => setRupees(e.target.value)} />)}</Field>
      </div>
      <Field id="rf-reason" label="Reason" required>{(a) => <input {...a} className="input" minLength={3} maxLength={500} value={reason} onChange={(e) => setReason(e.target.value)} />}</Field>
      <Field id="rf-ev" label={pick?.deposit ? "Evidence (no-dues clearance or deduction note)" : "Evidence (optional)"} required={!!pick?.deposit} hint="PDF or image">{(a) => (
        <input {...a} className="input" type="file" accept="application/pdf,image/png,image/jpeg" onChange={(e) => setFile(e.target.files?.[0] ?? null)} />)}</Field>
      {err ? <ApiErrorView error={err} /> : null}
      <div className="btn-row"><button type="submit" className="btn btn-primary btn-sm">Request refund</button></div>
    </form>
  );
}

export default function Page() {
  return <ModuleGate slug="payments"><Payments /></ModuleGate>;
}
