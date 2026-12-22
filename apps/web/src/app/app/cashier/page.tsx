"use client";

import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { useState, type FormEvent } from "react";
import { ModuleGate } from "@/components/app/ModuleGate";
import { ConfirmDialog, Field, PageHead, StatusBadge, Tabs } from "@/design/components";
import { ApiErrorView, EmptyState, LoadingState } from "@/design/states";
import { api } from "@/lib/api";
import { formatDate, formatDateTime, formatMinor, humanize } from "@/lib/format";
import { useSession } from "@/lib/session";
import { useApi } from "@/lib/useApi";

type Shift = { id: string; counter: string; status: string; opening_float_minor: number; expected_cash_minor: number; counted_cash_minor: number | null; variance_minor: number | null; created_at: string; closed_at: string | null; note: string | null; cashier?: string | null; mine?: boolean };
type Col = { id: string; student_id: string; student_name: string; admission_no: string; mode: string; status: string; amount_minor: number; reference: string | null; receipt_id: string | null; receipt_no: string | null; created_at: string };
type Current = { shift: Shift | null; collections: Col[]; totals: Record<string, number> };
type Stu = { id: string; full_name: string; admission_no: string; status: string };
type Bal = { assessed_minor: number; paid_minor: number; due_minor: number; overdue_minor: number; currency: string };
type Inv = { id: string; number?: string; total_minor: number; paid_minor: number; due_minor: number; due_date: string | null; status: string };

const toMinor = (s: string) => Math.round(parseFloat(s || "0") * 100);

async function openReceipt(id: string) {
  const r = await api<{ url: string }>(`/receipts/${id}/pdf`);
  window.open(r.url, "_blank", "noopener");
}

function Cashier() {
  const { caps } = useSession();
  const can = (p: string) => !!caps?.permissions.includes(p);
  const [tab, setTab] = useState(useSearchParams().get("tab") || "counter");
  const tabs = [{ id: "counter", label: "Counter" }, { id: "shifts", label: can("finance.cashier.approve") ? "Shifts to approve" : "My shifts" }];
  return (
    <>
      <PageHead title="Cashier counter" crumbs={[{ href: "/app", label: "Home" }, { label: "Cashier counter" }]}>
        <p className="muted">Open your shift, find the student, take cash, cheque or bank transfer, and hand over the receipt. At day end count the cash and close the shift; an accountant approves it.</p>
      </PageHead>
      <Tabs tabs={tabs} active={tab} onChange={setTab} label="Cashier sections" />
      <div role="tabpanel" id={`panel-${tab}`} aria-labelledby={`tab-${tab}`} className="card">
        {tab === "counter" && <Counter canCollect={can("finance.payment.collect")} />}
        {tab === "shifts" && <Shifts canApprove={can("finance.cashier.approve")} />}
      </div>
    </>
  );
}

function Counter({ canCollect }: { canCollect: boolean }) {
  const cur = useApi<Current>("/finance/shifts/current");
  const sp = useSearchParams();
  const [student, setStudent] = useState<string | null>(sp.get("student"));
  const [closed, setClosed] = useState<Shift | null>(null);
  if (cur.loading && !cur.data) return <LoadingState />;
  if (cur.error) return <ApiErrorView error={cur.error} onRetry={cur.reload} />;
  const c = cur.data!;
  return (
    <div className="stack">
      {closed && <p role="status" className="next-step card">Shift closed. Counted {formatMinor(closed.counted_cash_minor ?? 0)}, variance {formatMinor(closed.variance_minor ?? 0)}. An accountant approves it under Shifts.</p>}
      {c.shift ? <ShiftBar c={c} onClosed={(x) => { setClosed(x); cur.reload(); }} /> : <OpenShift onDone={() => { setClosed(null); cur.reload(); }} />}
      {canCollect && (
        <section aria-labelledby="collect-h" className="stack">
          <h2 id="collect-h" className="h3">Collect a payment</h2>
          <StudentFinder selected={student} onPick={setStudent} />
          {student && <Collect key={student} studentId={student} shiftOpen={!!c.shift} onDone={cur.reload} />}
        </section>
      )}
      {c.shift && (
        <section aria-labelledby="today-h">
          <h2 id="today-h" className="h3">Collected in this shift</h2>
          {!c.collections.length ? <p className="meta">Nothing collected yet.</p> : (
            <div className="table-wrap" tabIndex={0}><table className="data"><caption className="sr-only">Collections in this shift</caption>
              <thead><tr><th scope="col">Time</th><th scope="col">Student</th><th scope="col">Mode</th><th scope="col">Amount</th><th scope="col">Status</th><th scope="col">Receipt</th></tr></thead>
              <tbody>{c.collections.map((x) => (
                <tr key={x.id}>
                  <td>{formatDateTime(x.created_at)}</td>
                  <td><Link href={`/app/students/${x.student_id}?tab=fees`}>{x.student_name}</Link> <span className="meta">{x.admission_no}</span></td>
                  <td>{humanize(x.mode)}{x.reference ? <span className="meta"> · {x.reference}</span> : null}</td>
                  <td>{formatMinor(x.amount_minor)}</td><td><StatusBadge status={x.status} /></td>
                  <td>{x.receipt_id ? <button type="button" className="btn btn-ghost btn-sm" onClick={() => openReceipt(x.receipt_id!)}>{x.receipt_no}</button> : <span className="meta">{x.mode === "cheque" ? "After clearance" : "—"}</span>}</td>
                </tr>))}
              </tbody></table></div>
          )}
        </section>
      )}
    </div>
  );
}

function OpenShift({ onDone }: { onDone: () => void }) {
  const [counter, setCounter] = useState("Counter 1");
  const [float, setFloat] = useState("0");
  const [err, setErr] = useState<unknown>(null);
  async function open(e: FormEvent) {
    e.preventDefault(); setErr(null);
    try { await api("/finance/shifts", { body: { counter, opening_float_minor: toMinor(float) } }); onDone(); } catch (x) { setErr(x); }
  }
  return (
    <form onSubmit={open} className="next-step card stack">
      <strong>No shift open.</strong>
      <p className="meta">Open a shift before taking cash. Cheques and bank transfers can be recorded without one.</p>
      <div className="form-grid">
        <Field id="sh-counter" label="Counter" required>{(a) => <input {...a} className="input" value={counter} onChange={(e) => setCounter(e.target.value)} maxLength={40} />}</Field>
        <Field id="sh-float" label="Opening cash in drawer (₹)" hint="Change kept in the drawer at the start">{(a) => <input {...a} className="input" inputMode="decimal" value={float} onChange={(e) => setFloat(e.target.value)} />}</Field>
      </div>
      {err ? <ApiErrorView error={err} /> : null}
      <div className="btn-row"><button type="submit" className="btn btn-primary">Open shift</button></div>
    </form>
  );
}

function ShiftBar({ c, onClosed }: { c: Current; onClosed: (s: Shift) => void }) {
  const s = c.shift!;
  const [closing, setClosing] = useState(false);
  const [counted, setCounted] = useState("");
  const [note, setNote] = useState("");
  const [err, setErr] = useState<unknown>(null);
  const expected = s.opening_float_minor + s.expected_cash_minor;
  async function close() {
    setErr(null);
    try { const x = await api<Shift>(`/finance/shifts/${s.id}/close`, { body: { counted_cash_minor: toMinor(counted), note: note || null } }); setClosing(false); onClosed(x); } catch (x) { setErr(x); }
  }
  return (
    <div className="stack">
      <div className="s360-kpis" aria-label="Shift summary">
        <div className="s360-kpi"><div className="meta">{s.counter} · opened {formatDateTime(s.created_at)}</div><strong><StatusBadge status={s.status} /></strong></div>
        <div className="s360-kpi"><div className="meta">Cash expected in drawer</div><strong>{formatMinor(expected)}</strong></div>
        <div className="s360-kpi"><div className="meta">Cash taken</div><strong>{formatMinor(c.totals.cash ?? 0)}</strong></div>
        <div className="s360-kpi"><div className="meta">Cheques</div><strong>{formatMinor(c.totals.cheque ?? 0)}</strong></div>
        <div className="s360-kpi"><div className="meta">Bank transfers</div><strong>{formatMinor(c.totals.transfer ?? 0)}</strong></div>
      </div>
      <div className="btn-row"><button type="button" className="btn btn-ghost" onClick={() => { setClosing(true); setErr(null); }}>Close shift (day end)</button></div>
      <ConfirmDialog open={closing} title="Close shift" confirmLabel="Close shift" onCancel={() => setClosing(false)} onConfirm={close}
        body={<p>Count the cash in the drawer. Expected: <strong>{formatMinor(expected)}</strong> (opening {formatMinor(s.opening_float_minor)} + cash taken {formatMinor(s.expected_cash_minor)}).</p>}>
        <Field id="cl-counted" label="Cash counted (₹)" required>{(a) => <input {...a} className="input" inputMode="decimal" value={counted} onChange={(e) => setCounted(e.target.value)} />}</Field>
        {counted && <p className={toMinor(counted) === expected ? "meta" : "error-text"}>Variance {formatMinor(toMinor(counted) - expected)}</p>}
        <Field id="cl-note" label="Note" hint="Explain any shortage or excess">{(a) => <input {...a} className="input" value={note} onChange={(e) => setNote(e.target.value)} maxLength={500} />}</Field>
        {err ? <ApiErrorView error={err} /> : null}
      </ConfirmDialog>
    </div>
  );
}

function StudentFinder({ selected, onPick }: { selected: string | null; onPick: (id: string | null) => void }) {
  const [q, setQ] = useState("");
  const [term, setTerm] = useState("");
  const res = useApi<{ items: Stu[] }>(term ? `/students?q=${encodeURIComponent(term)}&limit=10` : null);
  return (
    <div className="stack">
      <form className="filter-bar" role="search" onSubmit={(e) => { e.preventDefault(); setTerm(q.trim()); }}>
        <label htmlFor="cs-q">Student</label>
        <input id="cs-q" className="input" style={{ maxWidth: 320 }} placeholder="Name or admission no." value={q} onChange={(e) => setQ(e.target.value)} />
        <button type="submit" className="btn btn-primary btn-sm">Find</button>
        {selected && <button type="button" className="btn btn-ghost btn-sm" onClick={() => onPick(null)}>Clear</button>}
      </form>
      {term && (res.loading ? <LoadingState /> : res.error ? <ApiErrorView error={res.error} /> : !res.data?.items.length ? <p className="meta">No student matches “{term}”.</p> : (
        <ul className="pick-list">
          {res.data.items.map((s) => (
            <li key={s.id}><button type="button" className={`btn btn-sm ${selected === s.id ? "btn-primary" : "btn-ghost"}`} aria-pressed={selected === s.id} onClick={() => { onPick(s.id); setTerm(""); }}>{s.full_name} · {s.admission_no}</button></li>
          ))}
        </ul>
      ))}
    </div>
  );
}

function Collect({ studentId, shiftOpen, onDone }: { studentId: string; shiftOpen: boolean; onDone: () => void }) {
  const st = useApi<Stu>(`/students/${studentId}`);
  const bal = useApi<Bal>(`/finance/students/${studentId}/balance`);
  const inv = useApi<{ items: Inv[] }>(`/finance/invoices?student_id=${studentId}`);
  const [mode, setMode] = useState("cash");
  const [amount, setAmount] = useState("");
  const [ref, setRef] = useState("");
  const [confirm, setConfirm] = useState(false);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<unknown>(null);
  const [res, setRes] = useState<{ payments: { mode: string; status: string; receipt: { id: string; number: string } | null; note?: string }[] } | null>(null);
  if (st.loading || bal.loading) return <LoadingState />;
  if (st.error) return <ApiErrorView error={st.error} />;
  const due = bal.data?.due_minor ?? 0;
  const amt = amount === "" ? due : toMinor(amount);
  async function collect() {
    setConfirm(false); setBusy(true); setErr(null);
    try {
      setRes(await api("/finance/collections", { headers: { "Idempotency-Key": crypto.randomUUID() }, body: { student_id: studentId, tenders: [{ mode, amount_minor: amt, reference: ref || null }] } }));
      setAmount(""); setRef(""); bal.reload(); inv.reload(); onDone();
    } catch (x) { setErr(x); } finally { setBusy(false); }
  }
  const open = (inv.data?.items ?? []).filter((i) => i.due_minor > 0);
  return (
    <div className="card stack">
      <h3 className="h3">{st.data?.full_name} <span className="meta">{st.data?.admission_no}</span> <Link className="small" href={`/app/students/${studentId}?tab=fees`}>Student 360°</Link></h3>
      {bal.data && <p>Assessed {formatMinor(bal.data.assessed_minor)} · Paid {formatMinor(bal.data.paid_minor)} · <strong>Due {formatMinor(due)}</strong>{bal.data.overdue_minor ? <> · <span className="error-text">{formatMinor(bal.data.overdue_minor)} overdue</span></> : null}</p>}
      {open.length > 0 && (
        <div className="table-wrap" tabIndex={0}><table className="data"><caption className="sr-only">Open invoices</caption>
          <thead><tr><th scope="col">Invoice</th><th scope="col">Due date</th><th scope="col">Total</th><th scope="col">Due</th><th scope="col">Status</th></tr></thead>
          <tbody>{open.map((i) => <tr key={i.id}><td>{i.number ?? i.id.slice(0, 8)}</td><td>{i.due_date ? formatDate(`${i.due_date}T00:00:00`) : "—"}</td><td>{formatMinor(i.total_minor)}</td><td>{formatMinor(i.due_minor)}</td><td><StatusBadge status={i.status} /></td></tr>)}</tbody>
        </table></div>
      )}
      {res && (
        <div role="status" className="next-step card">
          {res.payments.map((p, n) => p.receipt
            ? <p key={n}>Payment recorded. Receipt <strong>{p.receipt.number}</strong> <button type="button" className="btn btn-primary btn-sm" onClick={() => openReceipt(p.receipt!.id)}>Open receipt PDF</button></p>
            : <p key={n}>{p.note ?? "Recorded."}</p>)}
        </div>
      )}
      {due <= 0 && !res ? <p className="meta">Nothing is due for this student.</p> : (
        <div className="form-grid">
          <Field id="co-mode" label="Mode">{(a) => (
            <select {...a} className="select" value={mode} onChange={(e) => setMode(e.target.value)}>
              <option value="cash">Cash</option><option value="cheque">Cheque</option><option value="transfer">Bank transfer / UPI at counter</option>
            </select>)}</Field>
          <Field id="co-amt" label="Amount (₹)" hint={`Leave blank to collect the full due ${formatMinor(due)}`}>{(a) => <input {...a} className="input" inputMode="decimal" placeholder={(due / 100).toFixed(2)} value={amount} onChange={(e) => setAmount(e.target.value)} />}</Field>
          {mode !== "cash" && <Field id="co-ref" label={mode === "cheque" ? "Cheque no. and bank" : "Transaction reference"} required>{(a) => <input {...a} className="input" value={ref} onChange={(e) => setRef(e.target.value)} maxLength={120} />}</Field>}
        </div>
      )}
      {mode === "cash" && !shiftOpen && due > 0 && <p className="error-text">Open a shift above before taking cash.</p>}
      {err ? <ApiErrorView error={err} /> : null}
      {due > 0 && <div className="btn-row"><button type="button" className="btn btn-primary" disabled={busy || amt <= 0 || (mode === "cash" && !shiftOpen) || (mode !== "cash" && !ref)} onClick={() => setConfirm(true)}>{busy ? "Recording…" : `Collect ${formatMinor(amt)}`}</button></div>}
      <ConfirmDialog open={confirm} title="Confirm payment" confirmLabel="Record payment" onCancel={() => setConfirm(false)} onConfirm={collect}
        body={<p>{formatMinor(amt)} by {humanize(mode)} from {st.data?.full_name}.{mode === "cheque" ? " The receipt is issued when the cheque clears." : " A receipt is issued now."}</p>} />
    </div>
  );
}

function Shifts({ canApprove }: { canApprove: boolean }) {
  const list = useApi<Shift[]>("/finance/shifts");
  const [err, setErr] = useState<unknown>(null);
  async function approve(id: string) {
    setErr(null);
    try { await api(`/finance/shifts/${id}/approve`, { body: {} }); list.reload(); } catch (x) { setErr(x); }
  }
  if (list.loading) return <LoadingState />;
  if (list.error) return <ApiErrorView error={list.error} onRetry={list.reload} />;
  if (!list.data?.length) return <EmptyState title="No shifts yet">Shifts appear here once a cashier opens one.</EmptyState>;
  return (
    <div className="stack">
      {err ? <ApiErrorView error={err} /> : null}
      <div className="table-wrap" tabIndex={0}><table className="data"><caption className="sr-only">Cashier shifts</caption>
        <thead><tr><th scope="col">Opened</th><th scope="col">Cashier</th><th scope="col">Counter</th><th scope="col">Expected cash</th><th scope="col">Counted</th><th scope="col">Variance</th><th scope="col">Status</th><th scope="col">Action</th></tr></thead>
        <tbody>{list.data.map((s) => (
          <tr key={s.id}>
            <td>{formatDateTime(s.created_at)}</td><td>{s.cashier ?? "—"}{s.mine ? " (you)" : ""}</td><td>{s.counter}</td>
            <td>{formatMinor(s.opening_float_minor + s.expected_cash_minor)}</td>
            <td>{s.counted_cash_minor == null ? "—" : formatMinor(s.counted_cash_minor)}</td>
            <td className={s.variance_minor ? "error-text" : undefined}>{s.variance_minor == null ? "—" : formatMinor(s.variance_minor)}</td>
            <td><StatusBadge status={s.status} /></td>
            <td>{canApprove && s.status === "closed" && !s.mine ? <button type="button" className="btn btn-primary btn-sm" onClick={() => approve(s.id)}>Approve</button> : s.status === "closed" && s.mine ? <span className="meta">Another person approves</span> : null}{s.note ? <div className="meta">{s.note}</div> : null}</td>
          </tr>))}
        </tbody></table></div>
    </div>
  );
}

export default function Page() {
  return <ModuleGate slug="cashier"><Cashier /></ModuleGate>;
}
