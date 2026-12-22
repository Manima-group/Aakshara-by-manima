"use client";

import { useState } from "react";
import { ModuleGate } from "@/components/app/ModuleGate";
import { StudentFinder } from "@/components/app/StudentFinder";
import { ConfirmDialog, Field, FileViewer, MoneyText, PageHead, StatusBadge } from "@/design/components";
import { ApiErrorView, EmptyState, LoadingState } from "@/design/states";
import { api } from "@/lib/api";
import { formatDateTime, humanize } from "@/lib/format";
import { useSession } from "@/lib/session";
import { useApi } from "@/lib/useApi";

type Receipt = { id: string; number: string; student_name: string | null; admission_no: string | null; amount_minor: number; financial_status: string; issued_at: string; print_count: number; corrects_receipt_id: string | null; status_reason: string | null };

const openPdf = async (id: string) => (await api<{ url: string }>(`/receipts/${id}/pdf`)).url;

function Receipts() {
  const { caps } = useSession();
  const can = (p: string) => !!caps?.permissions.includes(p);
  const [student, setStudent] = useState<string | null>(null);
  const [num, setNum] = useState("");
  const [term, setTerm] = useState("");
  const [status, setStatus] = useState("");
  const qs = new URLSearchParams({ limit: "200", ...(student ? { student_id: student } : {}), ...(term.length >= 2 ? { number: term } : {}), ...(status ? { status } : {}) });
  const list = useApi<{ items: Receipt[] }>(`/receipts?${qs}`);
  const [act, setAct] = useState<{ r: Receipt; kind: "cancel" | "correct" } | null>(null);
  const [reason, setReason] = useState("");
  const [err, setErr] = useState<unknown>(null);
  const [msg, setMsg] = useState<string | null>(null);
  async function run() {
    if (!act) return; setErr(null);
    try {
      if (act.kind === "cancel") {
        await api(`/receipts/${act.r.id}/cancel`, { body: { reason } });
        setMsg(`Receipt ${act.r.number} cancelled. The payment was reversed and the fees are open again.`);
      } else {
        const n = await api<{ number: string }>(`/receipts/${act.r.id}/correct`, { body: { reason } });
        setMsg(`Corrected receipt ${n.number} issued. ${act.r.number} is kept and marked as replaced.`);
      }
      setAct(null); setReason(""); list.reload();
    } catch (x) { setErr(x); }
  }
  return (
    <>
      <PageHead title="Receipts" crumbs={[{ href: "/app", label: "Home" }, { label: "Receipts" }]}>
        <p className="muted">Every fee receipt issued. A receipt is never edited or deleted: a mistake is fixed by issuing a corrected receipt, and a cancelled receipt reverses its payment. Each PDF carries a code anyone can use to check it is genuine.</p>
      </PageHead>
      <div className="card stack">
        <StudentFinder selected={student} onPick={setStudent} />
        <form className="filter-bar" role="search" onSubmit={(e) => { e.preventDefault(); setTerm(num.trim()); }}>
          <label htmlFor="rc-num">Receipt number</label>
          <input id="rc-num" className="input" style={{ maxWidth: 220 }} value={num} onChange={(e) => setNum(e.target.value)} placeholder="e.g. RCT/2026" />
          <button type="submit" className="btn btn-ghost btn-sm">Search</button>
          <label htmlFor="rc-st">Status</label>
          <select id="rc-st" className="input" style={{ maxWidth: 180 }} value={status} onChange={(e) => setStatus(e.target.value)}>
            <option value="">All</option>
            {["valid", "cancelled", "superseded", "reversed"].map((s) => <option key={s} value={s}>{humanize(s)}</option>)}
          </select>
        </form>
        {msg && <p role="status" className="card next-step">{msg}</p>}
        {err ? <ApiErrorView error={err} /> : null}
        {list.loading ? <LoadingState /> : list.error ? <ApiErrorView error={list.error} onRetry={list.reload} /> : !list.data?.items.length ? <EmptyState title="No receipts match" /> : (
          <div className="table-wrap" tabIndex={0}><table className="data"><caption className="sr-only">Receipts</caption>
            <thead><tr><th scope="col">Receipt</th><th scope="col">Student</th><th scope="col" className="num">Amount</th><th scope="col">Issued</th><th scope="col">Status</th><th scope="col"><span className="sr-only">Actions</span></th></tr></thead>
            <tbody>{list.data.items.map((r) => (
              <tr key={r.id} className={r.financial_status !== "valid" ? "row-warn" : undefined}>
                <td><strong>{r.number}</strong>{r.corrects_receipt_id ? <div className="meta">correction</div> : null}</td>
                <td>{r.student_name ?? "—"}<div className="meta">{r.admission_no}</div></td>
                <td className="num"><MoneyText minor={r.amount_minor} /></td>
                <td>{formatDateTime(r.issued_at)}{r.print_count ? <div className="meta">printed {r.print_count}×</div> : null}</td>
                <td><StatusBadge status={r.financial_status} />{r.status_reason ? <div className="meta">{r.status_reason}</div> : null}</td>
                <td><div className="btn-row">
                  <FileViewer fetchLink={() => openPdf(r.id)} label="Open PDF" />
                  {r.financial_status === "valid" && can("documents.receipt.reissue") && <button type="button" className="btn btn-ghost btn-sm" onClick={() => setAct({ r, kind: "correct" })}>Correct</button>}
                  {r.financial_status === "valid" && can("documents.receipt.cancel") && <button type="button" className="btn btn-ghost btn-sm" onClick={() => setAct({ r, kind: "cancel" })}>Cancel</button>}
                </div></td>
              </tr>))}
            </tbody></table></div>
        )}
      </div>
      <ConfirmDialog open={!!act} title={act?.kind === "cancel" ? `Cancel receipt ${act?.r.number}?` : `Issue a corrected copy of ${act?.r.number}?`}
        confirmLabel={act?.kind === "cancel" ? "Cancel receipt" : "Issue correction"} destructive={act?.kind === "cancel"} onConfirm={run} onCancel={() => setAct(null)}
        body={act?.kind === "cancel" ? "This reverses the payment in the ledger and reopens the fees it paid. Use Refunds instead if money is being returned." : "The original stays on record and is marked as replaced."}>
        <Field id="rc-reason" label="Reason" required>{(a) => <input {...a} className="input" minLength={3} value={reason} onChange={(e) => setReason(e.target.value)} />}</Field>
      </ConfirmDialog>
    </>
  );
}

export default function Page() {
  return <ModuleGate slug="receipts"><Receipts /></ModuleGate>;
}
