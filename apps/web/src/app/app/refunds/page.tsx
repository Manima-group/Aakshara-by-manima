"use client";

import { useState } from "react";
import { ModuleGate } from "@/components/app/ModuleGate";
import { ConfirmDialog, Field, MoneyText, PageHead, StatusBadge, Tabs } from "@/design/components";
import { ApiErrorView, EmptyState, LoadingState } from "@/design/states";
import { api } from "@/lib/api";
import { MODE_LABEL } from "@/lib/finance-labels";
import { formatDateTime, formatMinor, humanize } from "@/lib/format";
import { useSession } from "@/lib/session";
import { useApi } from "@/lib/useApi";

type Refund = { id: string; payment_id: string; amount_minor: number; status: string; reason: string; source: string; version: number; acknowledgement_no: string | null; provider_refund_id: string | null; created_at: string; student_name: string | null; admission_no: string | null; payment_mode: string; payment_reference: string | null; requested_by_name: string | null; approved_by_name: string | null; requested_by_me: boolean; can_approve: boolean };

const VIEWS: Record<string, { label: string; status: string; empty: string }> = {
  requested: { label: "Waiting for approval", status: "requested", empty: "No refunds waiting for approval" },
  submitted: { label: "Waiting to be paid out", status: "submitted", empty: "No refunds waiting to be paid out" },
  all: { label: "All refunds", status: "", empty: "No refunds yet" },
};

function Refunds() {
  const { caps } = useSession();
  const canApprove = !!caps?.permissions.includes("finance.refund.approve");
  const [view, setView] = useState("requested");
  const list = useApi<Refund[]>(`/finance/refunds${VIEWS[view].status ? `?status=${VIEWS[view].status}` : ""}`);
  const [rejecting, setRejecting] = useState<Refund | null>(null);
  const [payout, setPayout] = useState<{ r: Refund; failed: boolean } | null>(null);
  const [reason, setReason] = useState("");
  const [err, setErr] = useState<unknown>(null);
  const [msg, setMsg] = useState<string | null>(null);
  async function approve(r: Refund) {
    setErr(null); setMsg(null);
    try {
      const out = await api<Refund>(`/finance/refunds/${r.id}/approve`, { body: { version: r.version } });
      setMsg(out.status === "succeeded" ? `Refund of ${formatMinor(r.amount_minor)} sent back through the payment gateway (sandbox).` : `Approved. Pay ${formatMinor(r.amount_minor)} back to the family, then mark it as paid out.`);
      list.reload();
    } catch (x) { setErr(x); }
  }
  async function reject() {
    if (!rejecting) return; setErr(null);
    try { await api(`/finance/refunds/${rejecting.id}/reject`, { body: { reason } }); setRejecting(null); setReason(""); setMsg("Refund rejected."); list.reload(); } catch (x) { setErr(x); }
  }
  async function confirm() {
    if (!payout) return; setErr(null);
    try { await api(`/finance/refunds/${payout.r.id}/confirm`, { body: { failed: payout.failed } }); setMsg(payout.failed ? "Marked as failed. The payment can be refunded again." : "Marked as paid out. The fee is open again for the family."); setPayout(null); list.reload(); } catch (x) { setErr(x); }
  }
  return (
    <>
      <PageHead title="Refunds" crumbs={[{ href: "/app", label: "Home" }, { label: "Refunds" }]}>
        <p className="muted">Refunds are requested from a payment on the Payments page. Someone other than the requester approves each one. Online payments are refunded through the gateway; counter and bank payments are paid back by the accounts team and then marked as paid out.</p>
      </PageHead>
      <Tabs tabs={Object.entries(VIEWS).map(([id, v]) => ({ id, label: v.label }))} active={view} onChange={(v) => { setView(v); setMsg(null); }} label="Refund views" />
      <div role="tabpanel" id={`panel-${view}`} aria-labelledby={`tab-${view}`} className="card stack">
        {msg && <p role="status" className="card next-step">{msg}</p>}
        {err ? <ApiErrorView error={err} /> : null}
        {list.loading || !list.data ? (list.error ? <ApiErrorView error={list.error} onRetry={list.reload} /> : <LoadingState />) : !list.data.length ? <EmptyState title={VIEWS[view].empty} /> : (
          <div className="table-wrap" tabIndex={0}><table className="data"><caption className="sr-only">{VIEWS[view].label}</caption>
            <thead><tr><th scope="col">Student</th><th scope="col" className="num">Amount</th><th scope="col">Original payment</th><th scope="col">Reason</th><th scope="col">Requested</th><th scope="col">Status</th>{canApprove && <th scope="col"><span className="sr-only">Actions</span></th>}</tr></thead>
            <tbody>{list.data.map((r) => (
              <tr key={r.id}>
                <td>{r.student_name ?? "—"}<div className="meta">{r.admission_no}</div></td>
                <td className="num"><MoneyText minor={r.amount_minor} /><div className="meta">{r.source === "advance" ? "from advance" : "from a fee"}</div></td>
                <td>{MODE_LABEL[r.payment_mode] ?? humanize(r.payment_mode)}{r.payment_reference ? <div className="meta">{r.payment_reference}</div> : null}</td>
                <td style={{ maxWidth: 260 }}>{r.reason}</td>
                <td>{formatDateTime(r.created_at)}<div className="meta">by {r.requested_by_me ? "you" : r.requested_by_name ?? "—"}{r.approved_by_name ? ` · decided by ${r.approved_by_name}` : ""}</div></td>
                <td><StatusBadge status={r.status} />{r.acknowledgement_no ? <div className="meta">{r.acknowledgement_no}</div> : null}</td>
                {canApprove && <td><div className="btn-row">
                  {r.can_approve && <button type="button" className="btn btn-primary btn-sm" onClick={() => approve(r)}>Approve</button>}
                  {r.status === "requested" && <button type="button" className="btn btn-ghost btn-sm" onClick={() => setRejecting(r)}>{r.requested_by_me ? "Withdraw" : "Reject"}</button>}
                  {r.status === "requested" && r.requested_by_me && <span className="meta">Another person must approve</span>}
                  {r.status === "submitted" && !r.provider_refund_id && <>
                    <button type="button" className="btn btn-primary btn-sm" onClick={() => setPayout({ r, failed: false })}>Paid out</button>
                    <button type="button" className="btn btn-ghost btn-sm" onClick={() => setPayout({ r, failed: true })}>Could not pay</button>
                  </>}
                </div></td>}
              </tr>))}
            </tbody></table></div>
        )}
      </div>
      <ConfirmDialog open={!!rejecting} title={rejecting?.requested_by_me ? "Withdraw this refund request?" : "Reject this refund?"} confirmLabel={rejecting?.requested_by_me ? "Withdraw" : "Reject"} destructive onConfirm={reject} onCancel={() => setRejecting(null)}>
        <Field id="rr-reason" label="Reason" required>{(a) => <input {...a} className="input" minLength={3} value={reason} onChange={(e) => setReason(e.target.value)} />}</Field>
      </ConfirmDialog>
      <ConfirmDialog open={!!payout} title={payout?.failed ? "Mark this refund as failed?" : "Confirm the money has been paid back?"} confirmLabel={payout?.failed ? "Mark failed" : "Confirm paid out"} destructive={payout?.failed}
        body={payout ? `${formatMinor(payout.r.amount_minor)} to ${payout.r.student_name ?? "the family"}. This updates the ledger and the student's fees.` : null} onConfirm={confirm} onCancel={() => setPayout(null)} />
    </>
  );
}

export default function Page() {
  return <ModuleGate slug="refunds"><Refunds /></ModuleGate>;
}
