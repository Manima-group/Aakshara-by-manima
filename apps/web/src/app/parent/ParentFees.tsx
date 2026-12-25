"use client";

import { useState } from "react";
import { MoneyText, StatusBadge } from "@/design/components";
import { ApiErrorView, LoadingState } from "@/design/states";
import { api } from "@/lib/api";
import { formatDate, formatDateTime } from "@/lib/format";
import { useApi } from "@/lib/useApi";

type Line = { id: string; fee_head: string; description: string; collectible_minor: number; due_date: string | null; disputed?: boolean };
type Plan = { id: string; status: string; total_minor: number; paid_minor: number; due_minor: number; currency: string;
  installments: { id: string; seq: number; due_date: string; amount_minor: number; paid_minor: number; status: string }[] };
type Balance = { due_minor: number; overdue_minor: number; paid_minor: number; advance_minor: number; currency: string };
type Summary = { students: { student_id: string; name: string; balance: Balance; can_pay: boolean; open_lines: Line[]; plans?: Plan[] }[] };
type Receipt = { id: string; number: string; amount_minor: number; currency: string; financial_status: string; issued_at: string };
type Order = { id: string; order_number?: string; amount_minor: number; provider: string; checkout_url?: string; sandbox?: boolean };

/**
 * Guardian fees and receipts (V4-01 outcome "parents can pay and retrieve institution-branded receipts").
 * Amounts come from the server (SEC-03): the order request carries only line ids, never an amount.
 * Sandbox orders are labelled as such; no live payment is implied (V4-01 product boundaries).
 */
export function ParentFees({ studentId, payEnabled }: { studentId: string; payEnabled: boolean }) {
  const summary = useApi<Summary>("/finance/guardian/fee-summary");
  const receipts = useApi<{ items: Receipt[] }>(`/receipts?student_id=${studentId}`);
  const [order, setOrder] = useState<Order | null>(null);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<string | null>(null);
  const [err, setErr] = useState<unknown>(null);

  if (summary.loading) return <LoadingState />;
  if (summary.error) return <ApiErrorView error={summary.error} onRetry={summary.reload} />;
  const s = summary.data?.students.find((x) => x.student_id === studentId);
  if (!s) return null;

  async function pay() {
    setBusy(true); setErr(null); setMsg(null);
    try {
      const o = await api<Order>("/finance/orders", {
        body: { student_id: studentId, invoice_line_ids: s!.open_lines.map((l) => l.id), channel: "link" },
        headers: { "Idempotency-Key": crypto.randomUUID() },
      });
      setOrder(o);
      if (o.provider !== "sandbox" && o.checkout_url) window.location.assign(o.checkout_url);
    } catch (e) { setErr(e); } finally { setBusy(false); }
  }

  async function completeSandbox() {
    if (!order) return;
    setBusy(true); setErr(null);
    try {
      await api(`/finance/orders/${order.id}/sandbox-complete`, { body: { outcome: "captured" } });
      setMsg("Sandbox payment recorded. Your receipt is issued automatically and appears below within a few seconds.");
      setOrder(null);
      window.setTimeout(() => { summary.reload(); receipts.reload(); }, 12000);
    } catch (e) { setErr(e); } finally { setBusy(false); }
  }

  async function download(id: string) {
    setErr(null);
    try {
      const r = await api<{ url: string }>(`/receipts/${id}/pdf`);
      window.open(r.url, "_blank", "noopener");
    } catch (e) { setErr(e); }
  }

  return (
    <section className="card" aria-labelledby="fees-h">
      <h2 id="fees-h" className="h3">Fees &amp; receipts</h2>
      <dl className="dl">
        <dt>Due now</dt><dd><MoneyText minor={s.balance.due_minor} currency={s.balance.currency} /></dd>
        <dt>Overdue</dt><dd><MoneyText minor={s.balance.overdue_minor} currency={s.balance.currency} /></dd>
        <dt>Paid to date</dt><dd><MoneyText minor={s.balance.paid_minor} currency={s.balance.currency} /></dd>
      </dl>
      {s.open_lines.length > 0 && (
        <div className="table-wrap" tabIndex={0}>
          <table className="data">
            <caption className="sr-only">Open fee items</caption>
            <thead><tr><th scope="col">Item</th><th scope="col">Due date</th><th scope="col">Amount</th></tr></thead>
            <tbody>
              {s.open_lines.map((l) => (
                <tr key={l.id}><td>{l.description}{l.disputed ? <div className="meta">Under review after your query: reminders are paused</div> : null}</td><td>{l.due_date ? formatDate(`${l.due_date}T00:00:00`) : "—"}</td>
                  <td><MoneyText minor={l.collectible_minor} currency={s.balance.currency} /></td></tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {(s.plans ?? []).map((p) => (
        <div key={p.id} className="stack">
          <h3 className="h4">Payment schedule{p.status === "paused" ? " (paused)" : ""}</h3>
          <p className="meta">Paid <MoneyText minor={p.paid_minor} currency={p.currency} /> of <MoneyText minor={p.total_minor} currency={p.currency} /></p>
          <div className="table-wrap" tabIndex={0}>
            <table className="data">
              <caption className="sr-only">Instalments</caption>
              <thead><tr><th scope="col">No.</th><th scope="col">Due date</th><th scope="col">Amount</th><th scope="col">Paid</th><th scope="col">Status</th></tr></thead>
              <tbody>{p.installments.map((i) => (
                <tr key={i.id}><td>{i.seq}</td><td>{formatDate(`${i.due_date}T00:00:00`)}</td><td><MoneyText minor={i.amount_minor} currency={p.currency} /></td>
                  <td><MoneyText minor={i.paid_minor} currency={p.currency} /></td><td><StatusBadge status={i.status} /></td></tr>
              ))}</tbody>
            </table>
          </div>
        </div>
      ))}
      {payEnabled && s.can_pay && s.balance.due_minor > 0 && !order && (
        <div className="btn-row"><button className="btn btn-primary" disabled={busy} onClick={pay}>Pay online</button></div>
      )}
      {order && order.provider === "sandbox" && (
        <div role="status" className="card" style={{ background: "var(--warning-bg)" }}>
          <p><strong>Sandbox checkout (no real money moves).</strong> Live payments are enabled only after Manima approval.</p>
          <p>Order amount: <MoneyText minor={order.amount_minor} /></p>
          <div className="btn-row">
            <button className="btn btn-primary" disabled={busy} onClick={completeSandbox}>Complete sandbox payment</button>
            <button className="btn btn-ghost" disabled={busy} onClick={() => setOrder(null)}>Cancel</button>
          </div>
        </div>
      )}
      {msg && <p role="status" className="muted">{msg}</p>}
      {err ? <ApiErrorView error={err} /> : null}
      <h3 className="h4">Receipts</h3>
      {receipts.loading ? <LoadingState /> : receipts.error ? <ApiErrorView error={receipts.error} onRetry={receipts.reload} /> :
        !receipts.data?.items.length ? <p className="muted">No receipts yet.</p> : (
          <div className="table-wrap" tabIndex={0}>
            <table className="data">
              <caption className="sr-only">Receipts</caption>
              <thead><tr><th scope="col">Receipt</th><th scope="col">Date</th><th scope="col">Amount</th><th scope="col">Status</th><th scope="col"><span className="sr-only">Actions</span></th></tr></thead>
              <tbody>
                {receipts.data.items.map((r) => (
                  <tr key={r.id}>
                    <td>{r.number}</td><td>{formatDateTime(r.issued_at)}</td>
                    <td><MoneyText minor={r.amount_minor} currency={r.currency} /></td>
                    <td><StatusBadge status={r.financial_status} /></td>
                    <td><button className="btn btn-ghost btn-sm" onClick={() => download(r.id)} aria-label={`Download PDF of receipt ${r.number}`}>Download PDF</button></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
    </section>
  );
}
