"use client";

import { type FormEvent, useState } from "react";
import { ModuleGate } from "@/components/app/ModuleGate";
import { Field, PageHead, StatusBadge, Tabs } from "@/design/components";
import { ApiErrorView, EmptyState, LoadingState } from "@/design/states";
import { api, apiUpload } from "@/lib/api";
import { formatDateTime, formatMinor, humanize } from "@/lib/format";
import { useSession } from "@/lib/session";
import { useApi } from "@/lib/useApi";

type WriteOff = { id: string; student_id: string; invoice_line_id: string; amount_minor: number; reason: string; status: string; requested_by: string | null };
type Entry = { id: string; kind: string; amount_minor: number; description: string; counted_minor: number | null; variance_minor: number | null; status: string; at: string };
type Limit = { action: string; role: string; max_minor: number };

async function upload(file: File): Promise<string> {
  const fd = new FormData(); fd.append("file", file);
  return (await apiUpload<{ file_id: string }>("/finance/evidence", fd)).file_id;
}
const rupees = (v: string) => Math.round(Number(v || 0) * 100);

function Page() {
  const { caps } = useSession();
  const can = (p: string) => !!caps?.permissions.includes(p);
  const tabs = [
    ...(can("finance.pettycash.read") ? [{ id: "petty", label: "Petty cash" }] : []),
    ...(can("finance.writeoff.read") ? [{ id: "writeoffs", label: "Write-offs" }] : []),
    ...(can("finance.limit.read") ? [{ id: "limits", label: "Approval limits" }] : []),
  ];
  const [tab, setTab] = useState("");
  const active = tab || tabs[0]?.id || "";
  return (
    <>
      <PageHead title="Write-offs & petty cash" crumbs={[{ href: "/app", label: "Home" }, { label: "Write-offs & petty cash" }]}>
        <p className="muted">Exceptions to normal fee collection. Each one needs a voucher or a cash count, and a second person whose approval limit covers the amount. With no limit set, only the institution owner can approve. These are ledger records; no money is sent.</p>
      </PageHead>
      {!tabs.length ? <EmptyState title="Nothing to show">You do not have access to these records.</EmptyState> : (
        <>
          <Tabs tabs={tabs} active={active} onChange={setTab} label="Finance exceptions" />
          <div role="tabpanel" id={`panel-${active}`} aria-labelledby={`tab-${active}`} style={{ paddingTop: 12 }}>
            {active === "petty" && <Petty canOperate={can("finance.pettycash.operate")} canApprove={can("finance.pettycash.approve")} />}
            {active === "writeoffs" && <WriteOffs canApprove={can("finance.writeoff.approve")} />}
            {active === "limits" && <Limits canSet={can("finance.limit.administer")} />}
          </div>
        </>
      )}
    </>
  );
}

function Petty({ canOperate, canApprove }: { canOperate: boolean; canApprove: boolean }) {
  const book = useApi<{ book_balance_minor: number; entries: Entry[] }>("/finance/petty-cash");
  const [ex, setEx] = useState({ amount: "", description: "" });
  const [file, setFile] = useState<File | null>(null);
  const [rp, setRp] = useState({ amount: "", counted: "", description: "" });
  const [err, setErr] = useState<unknown>(null);
  const [msg, setMsg] = useState("");
  async function expense(e: FormEvent) {
    e.preventDefault(); setErr(null); setMsg("");
    try {
      const evidence_file_id = await upload(file!);
      await api("/finance/petty-cash/expenses", { body: { amount_minor: rupees(ex.amount), description: ex.description, evidence_file_id } });
      setEx({ amount: "", description: "" }); setFile(null); setMsg("Expense recorded."); book.reload();
    } catch (x) { setErr(x); }
  }
  async function replenish(e: FormEvent) {
    e.preventDefault(); setErr(null); setMsg("");
    try {
      await api("/finance/petty-cash/replenish", { body: { amount_minor: rupees(rp.amount), counted_minor: rupees(rp.counted), description: rp.description } });
      setRp({ amount: "", counted: "", description: "" }); setMsg("Top-up sent for approval."); book.reload();
    } catch (x) { setErr(x); }
  }
  async function decide(id: string, approve: boolean) {
    setErr(null); setMsg("");
    try { await api(`/finance/petty-cash/${id}/decide`, { body: { approve } }); setMsg(approve ? "Top-up approved." : "Top-up rejected."); book.reload(); } catch (x) { setErr(x); }
  }
  if (book.loading) return <LoadingState />;
  if (book.error) return <ApiErrorView error={book.error} onRetry={book.reload} />;
  return (
    <div className="stack">
      <div className="s360-kpis"><div className="s360-kpi"><div className="meta">Cash the book says is in the box</div><strong>{formatMinor(book.data!.book_balance_minor)}</strong></div></div>
      {err ? <ApiErrorView error={err} /> : null}
      {msg && <p role="status">{msg}</p>}
      {canOperate && (
        <div className="form-grid">
          <form onSubmit={expense} className="stack card" aria-labelledby="pc-ex"><h2 id="pc-ex" className="h3">Record an expense</h2>
            <Field id="pc-amt" label="Amount (₹)" required>{(a) => <input {...a} className="input" type="number" min={1} step="0.01" value={ex.amount} onChange={(e) => setEx({ ...ex, amount: e.target.value })} />}</Field>
            <Field id="pc-desc" label="What for" required>{(a) => <input {...a} className="input" maxLength={500} value={ex.description} onChange={(e) => setEx({ ...ex, description: e.target.value })} />}</Field>
            <Field id="pc-file" label="Bill or voucher" required hint="PDF, PNG or JPEG">{(a) => <input {...a} className="input" type="file" accept="application/pdf,image/png,image/jpeg" onChange={(e) => setFile(e.target.files?.[0] ?? null)} />}</Field>
            <button type="submit" className="btn btn-primary" disabled={!file || !ex.amount || ex.description.trim().length < 5}>Record expense</button>
          </form>
          <form onSubmit={replenish} className="stack card" aria-labelledby="pc-rp"><h2 id="pc-rp" className="h3">Ask for a top-up</h2>
            <Field id="pc-ramt" label="Top-up amount (₹)" required>{(a) => <input {...a} className="input" type="number" min={1} step="0.01" value={rp.amount} onChange={(e) => setRp({ ...rp, amount: e.target.value })} />}</Field>
            <Field id="pc-count" label="Cash counted in the box now (₹)" required>{(a) => <input {...a} className="input" type="number" min={0} step="0.01" value={rp.counted} onChange={(e) => setRp({ ...rp, counted: e.target.value })} />}</Field>
            <Field id="pc-note" label="Note" required hint="If the count differs from the book, explain why">{(a) => <input {...a} className="input" maxLength={500} value={rp.description} onChange={(e) => setRp({ ...rp, description: e.target.value })} />}</Field>
            <button type="submit" className="btn btn-primary" disabled={!rp.amount || rp.counted === "" || rp.description.trim().length < 5}>Send for approval</button>
          </form>
        </div>
      )}
      {!book.data!.entries.length ? <p className="meta">No petty cash entries yet.</p> : (
        <div className="table-wrap" tabIndex={0}><table className="data"><caption className="sr-only">Petty cash book</caption>
          <thead><tr><th scope="col">When</th><th scope="col">Entry</th><th scope="col">Amount</th><th scope="col">Count difference</th><th scope="col">Status</th><th scope="col">Decision</th></tr></thead>
          <tbody>{book.data!.entries.map((e) => (
            <tr key={e.id}><td>{formatDateTime(e.at)}</td><td>{humanize(e.kind)}: {e.description}</td><td>{formatMinor(e.amount_minor)}</td>
              <td>{e.variance_minor ? formatMinor(e.variance_minor) : "—"}</td><td><StatusBadge status={e.status} /></td>
              <td>{canApprove && e.status === "pending" && <div className="btn-row"><button type="button" className="btn btn-primary btn-sm" onClick={() => decide(e.id, true)}>Approve</button><button type="button" className="btn btn-ghost btn-sm" onClick={() => decide(e.id, false)}>Reject</button></div>}</td></tr>))}
          </tbody></table></div>
      )}
    </div>
  );
}

function WriteOffs({ canApprove }: { canApprove: boolean }) {
  const list = useApi<WriteOff[]>("/finance/write-offs");
  const [err, setErr] = useState<unknown>(null);
  async function decide(id: string, approve: boolean) {
    setErr(null);
    try { await api(`/finance/write-offs/${id}/decide`, { body: { approve } }); list.reload(); } catch (x) { setErr(x); }
  }
  if (list.loading) return <LoadingState />;
  if (list.error) return <ApiErrorView error={list.error} onRetry={list.reload} />;
  return (
    <div className="stack">
      <p className="meta">Accountants request a write-off from the student’s fee line, with the supporting letter attached.</p>
      {err ? <ApiErrorView error={err} /> : null}
      {!list.data!.length ? <EmptyState title="No write-offs">Nothing has been requested.</EmptyState> : (
        <ul className="item-list">{list.data!.map((w) => (
          <li key={w.id}><strong>{formatMinor(w.amount_minor)}</strong> <span className="meta">{w.reason}</span> <StatusBadge status={w.status} />
            {canApprove && w.status === "pending" && <span className="btn-row"><button type="button" className="btn btn-primary btn-sm" onClick={() => decide(w.id, true)}>Approve</button><button type="button" className="btn btn-ghost btn-sm" onClick={() => decide(w.id, false)}>Reject</button></span>}</li>))}
        </ul>
      )}
    </div>
  );
}

function Limits({ canSet }: { canSet: boolean }) {
  const list = useApi<Limit[]>("/finance/approval-limits");
  const [f, setF] = useState({ action: "write_off", role: "accountant", max: "", reason: "" });
  const [err, setErr] = useState<unknown>(null);
  async function save(e: FormEvent) {
    e.preventDefault(); setErr(null);
    try { await api("/finance/approval-limits", { method: "PUT", body: { action: f.action, role: f.role, max_minor: rupees(f.max), reason: f.reason } }); setF({ ...f, max: "", reason: "" }); list.reload(); } catch (x) { setErr(x); }
  }
  if (list.loading) return <LoadingState />;
  if (list.error) return <ApiErrorView error={list.error} onRetry={list.reload} />;
  return (
    <div className="stack">
      {!list.data!.length ? <p className="meta">No limits set: only the institution owner can approve write-offs and petty cash top-ups.</p> : (
        <div className="table-wrap" tabIndex={0}><table className="data"><caption className="sr-only">Approval limits</caption>
          <thead><tr><th scope="col">For</th><th scope="col">Role</th><th scope="col">Up to</th></tr></thead>
          <tbody>{list.data!.map((l) => <tr key={`${l.action}-${l.role}`}><td>{humanize(l.action)}</td><td>{humanize(l.role)}</td><td>{formatMinor(l.max_minor)}</td></tr>)}</tbody>
        </table></div>
      )}
      {canSet && (
        <form onSubmit={save} className="stack">
          <div className="form-grid">
            <Field id="lm-act" label="For" required>{(a) => <select {...a} className="select" value={f.action} onChange={(e) => setF({ ...f, action: e.target.value })}><option value="write_off">Write-offs</option><option value="petty_cash_replenish">Petty cash top-ups</option></select>}</Field>
            <Field id="lm-role" label="Role" required>{(a) => <select {...a} className="select" value={f.role} onChange={(e) => setF({ ...f, role: e.target.value })}>{["accountant", "principal", "campus_admin"].map((r) => <option key={r} value={r}>{humanize(r)}</option>)}</select>}</Field>
            <Field id="lm-max" label="Up to (₹)" required>{(a) => <input {...a} className="input" type="number" min={0} step="0.01" value={f.max} onChange={(e) => setF({ ...f, max: e.target.value })} />}</Field>
          </div>
          <Field id="lm-why" label="Reason or policy reference" required>{(a) => <input {...a} className="input" value={f.reason} onChange={(e) => setF({ ...f, reason: e.target.value })} />}</Field>
          {err ? <ApiErrorView error={err} /> : null}
          <button type="submit" className="btn btn-primary" disabled={f.max === "" || f.reason.trim().length < 5}>Save limit</button>
        </form>
      )}
    </div>
  );
}

export default function FinanceExceptions() {
  return <ModuleGate slug="finance-exceptions"><Page /></ModuleGate>;
}
