"use client";

import { useState } from "react";
import { ModuleGate } from "@/components/app/ModuleGate";
import { StudentFinder } from "@/components/app/StudentFinder";
import { Field, MoneyText, PageHead, StatusBadge, Tabs } from "@/design/components";
import { ApiErrorView, EmptyState, LoadingState } from "@/design/states";
import { api } from "@/lib/api";
import { formatDate, formatMinor } from "@/lib/format";
import { useSession } from "@/lib/session";
import { useApi } from "@/lib/useApi";

type Variance = {
  settlements: { settlement_ref: string; gross_minor: number; matched_minor: number; variance_minor: number; status: string; exceptions: { provider_payment_id: string; status: string }[] }[];
  unsettled_payments: { payment_id: string; provider_payment_id: string | null; amount_minor: number }[];
  suspense: { id: string; bank_ref: string; amount_minor: number }[];
};
type BankLine = { id: string; bank_ref: string; amount_minor: number; value_date: string; narration: string | null; status: string; matched_payment_id: string | null };

function Reconciliation() {
  const { caps } = useSession();
  const admin = !!caps?.permissions.includes("finance.reconcile.administer");
  const [tab, setTab] = useState("bank");
  return (
    <>
      <PageHead title="Reconciliation" crumbs={[{ href: "/app", label: "Home" }, { label: "Reconciliation" }]}>
        <p className="muted">Match money that reached the bank with fees. Bank credits that nobody has claimed sit in a holding account until you match them to a student; a receipt is issued when you do. Gateway settlements are checked against the online payments they cover.</p>
      </PageHead>
      <Tabs tabs={[{ id: "bank", label: "Bank credits" }, { id: "gateway", label: "Gateway settlements" }, { id: "tieout", label: "Tie-out" }]} active={tab} onChange={setTab} label="Reconciliation sections" />
      <div role="tabpanel" id={`panel-${tab}`} aria-labelledby={`tab-${tab}`} className="card stack">
        {tab === "bank" && <BankCredits admin={admin} />}
        {tab === "gateway" && <Gateway />}
        {tab === "tieout" && <TieOut />}
      </div>
    </>
  );
}

function parseLines(text: string) {
  // One credit per line: reference, amount in rupees, date (YYYY-MM-DD), narration (optional)
  return text.split(/\r?\n/).map((l) => l.trim()).filter(Boolean).map((l) => {
    const [bank_ref, amt, value_date, ...rest] = l.split(",").map((x) => x.trim());
    return { bank_ref, amount_minor: Math.round(parseFloat(amt) * 100), value_date, narration: rest.join(", ") || null };
  });
}

function BankCredits({ admin }: { admin: boolean }) {
  const [status, setStatus] = useState("suspense");
  const list = useApi<BankLine[]>(`/finance/bank-lines?status=${status}`);
  const [text, setText] = useState("");
  const [sel, setSel] = useState<BankLine | null>(null);
  const [student, setStudent] = useState<string | null>(null);
  const [err, setErr] = useState<unknown>(null);
  const [msg, setMsg] = useState<string | null>(null);
  async function importLines(e: React.FormEvent) {
    e.preventDefault(); setErr(null); setMsg(null);
    const items = parseLines(text);
    if (items.some((i) => !i.bank_ref || !(i.amount_minor > 0) || !/^\d{4}-\d{2}-\d{2}$/.test(i.value_date ?? ""))) { setErr(new Error("Each line needs: reference, amount, date as YYYY-MM-DD")); return; }
    try {
      const r = await api<{ imported: unknown[]; duplicates: string[] }>("/finance/bank-lines/import", { body: { items } });
      setMsg(`${r.imported.length} credit${r.imported.length === 1 ? "" : "s"} added${r.duplicates.length ? `; ${r.duplicates.length} already on file skipped` : ""}.`); setText(""); list.reload();
    } catch (x) { setErr(x); }
  }
  async function match() {
    if (!sel || !student) return; setErr(null);
    try {
      const r = await api<{ receipt: { number: string } }>(`/finance/bank-lines/${sel.id}/match`, { body: { student_id: student } });
      setMsg(`${formatMinor(sel.amount_minor)} matched. Receipt ${r.receipt.number} issued.`); setSel(null); setStudent(null); list.reload();
    } catch (x) { setErr(x); }
  }
  return (
    <>
      {admin && (
        <form className="card stack" onSubmit={importLines} aria-labelledby="bi-h">
          <h2 id="bi-h" style={{ fontSize: 16 }}>Add bank credits from your statement</h2>
          <Field id="bi-text" label="One credit per line" hint="Reference, amount in rupees, date (YYYY-MM-DD), narration. Example: UTR8812, 25000, 2026-12-20, NEFT from R Kumar">{(a) => <textarea {...a} className="input" rows={4} value={text} onChange={(e) => setText(e.target.value)} />}</Field>
          <div className="btn-row"><button type="submit" className="btn btn-primary btn-sm" disabled={!text.trim()}>Add credits</button></div>
        </form>
      )}
      <div className="filter-bar">
        <label htmlFor="bl-st">Show</label>
        <select id="bl-st" className="input" style={{ maxWidth: 220 }} value={status} onChange={(e) => { setStatus(e.target.value); setSel(null); }}><option value="suspense">Not yet matched</option><option value="matched">Matched</option></select>
      </div>
      {msg && <p role="status" className="card next-step">{msg}</p>}
      {err ? <ApiErrorView error={err} /> : null}
      {list.loading ? <LoadingState /> : list.error ? <ApiErrorView error={list.error} onRetry={list.reload} /> : !list.data?.length ? <EmptyState title={status === "suspense" ? "Every bank credit is matched" : "Nothing matched yet"} /> : (
        <div className="table-wrap" tabIndex={0}><table className="data"><caption className="sr-only">Bank credits</caption>
          <thead><tr><th scope="col">Date</th><th scope="col">Reference</th><th scope="col">Narration</th><th scope="col" className="num">Amount</th><th scope="col">Status</th>{admin && status === "suspense" && <th scope="col"><span className="sr-only">Actions</span></th>}</tr></thead>
          <tbody>{list.data.map((b) => (
            <tr key={b.id}><td>{formatDate(b.value_date)}</td><td>{b.bank_ref}</td><td>{b.narration ?? "—"}</td><td className="num"><MoneyText minor={b.amount_minor} /></td><td><StatusBadge status={b.status === "suspense" ? "pending" : "matched"} /></td>
              {admin && status === "suspense" && <td><button type="button" className="btn btn-ghost btn-sm" aria-pressed={sel?.id === b.id} onClick={() => { setSel(sel?.id === b.id ? null : b); setStudent(null); }}>Match to student</button></td>}
            </tr>))}
          </tbody></table></div>
      )}
      {sel && (
        <section className="card stack" aria-labelledby="mt-h">
          <h2 id="mt-h" style={{ fontSize: 16, margin: 0 }}>Match {formatMinor(sel.amount_minor)} ({sel.bank_ref}) to a student</h2>
          <p className="meta">{sel.narration ?? "No narration"} · the money pays the student&apos;s oldest open fees first; anything left is kept as advance.</p>
          <StudentFinder selected={student} onPick={setStudent} />
          <div className="btn-row"><button type="button" className="btn btn-primary btn-sm" disabled={!student} onClick={match}>Match and issue receipt</button><button type="button" className="btn btn-ghost btn-sm" onClick={() => setSel(null)}>Cancel</button></div>
        </section>
      )}
    </>
  );
}

function Gateway() {
  const v = useApi<Variance>("/finance/reconciliation/variance");
  if (v.loading || !v.data) return v.error ? <ApiErrorView error={v.error} onRetry={v.reload} /> : <LoadingState />;
  const { settlements, unsettled_payments: un } = v.data;
  const total = un.reduce((a, p) => a + p.amount_minor, 0);
  return (
    <>
      <div className="kpi-grid">
        <div className="card"><div className="meta">Settlements received</div><strong style={{ fontSize: 24 }}>{settlements.length}</strong></div>
        <div className={`card ${settlements.some((s) => s.variance_minor) ? "next-step" : ""}`}><div className="meta">With a difference</div><strong style={{ fontSize: 24 }}>{settlements.filter((s) => s.variance_minor).length}</strong></div>
        <div className="card"><div className="meta">Online payments not yet settled</div><strong style={{ fontSize: 24 }}>{un.length}</strong><div className="meta">{formatMinor(total)}</div></div>
      </div>
      <p className="meta">Settlement files come from the payment gateway. In this sandbox they are simulated; nothing is fetched from a live gateway.</p>
      {!settlements.length ? <EmptyState title="No settlements received yet" /> : (
        <div className="table-wrap" tabIndex={0}><table className="data"><caption className="sr-only">Gateway settlements</caption>
          <thead><tr><th scope="col">Settlement</th><th scope="col" className="num">Paid out</th><th scope="col" className="num">Matched to payments</th><th scope="col" className="num">Difference</th><th scope="col">Status</th></tr></thead>
          <tbody>{settlements.map((s) => (
            <tr key={s.settlement_ref} className={s.variance_minor ? "row-warn" : undefined}><td>{s.settlement_ref}{s.exceptions.length ? <div className="meta">{s.exceptions.length} payment{s.exceptions.length === 1 ? "" : "s"} not found</div> : null}</td>
              <td className="num"><MoneyText minor={s.gross_minor} /></td><td className="num"><MoneyText minor={s.matched_minor} /></td><td className="num"><MoneyText minor={s.variance_minor} /></td><td><StatusBadge status={s.status} /></td></tr>))}
          </tbody></table></div>
      )}
      {un.length > 0 && (
        <details><summary>Online payments waiting for settlement ({un.length})</summary>
          <ul className="item-list">{un.map((p) => <li key={p.payment_id}><span style={{ flex: 1 }}>{p.provider_payment_id ?? p.payment_id}</span><MoneyText minor={p.amount_minor} /></li>)}</ul>
        </details>
      )}
    </>
  );
}

export default function Page() {
  return <ModuleGate slug="reconciliation"><Reconciliation /></ModuleGate>;
}

type TieItem = Record<string, string | number | string[] | null>;
type TieCheck = { check: string; left: { label: string; amount_minor: number }; right: { label: string; amount_minor: number }; difference_minor: number; unexplained_minor: number; ties: boolean; explained: { reason: string; amount_minor: number; item_count: number; items: TieItem[] }[] };

function TieOut() {
  const t = useApi<{ currency: string; all_tie: boolean; checks: TieCheck[] }>("/finance/reconciliation/tie-out");
  if (t.loading) return <LoadingState />;
  if (t.error) return <ApiErrorView error={t.error} onRetry={t.reload} />;
  const d = t.data!;
  return (
    <>
      <p className="muted">Totals from the ledger, invoices, payments, receipts, gateway settlements and bank statements, side by side. Every difference is listed with the items that cause it.</p>
      <p role="status"><StatusBadge status={d.all_tie ? "balanced" : "attention"} /> {d.all_tie ? "Every difference is explained." : "Some differences are not explained. Review the items below."}</p>
      {d.checks.map((c) => (
        <section key={c.check} className="card" aria-labelledby={`tie-${c.check}`}>
          <h2 id={`tie-${c.check}`} className="h3">{c.left.label} vs {c.right.label}</h2>
          <p><MoneyText minor={c.left.amount_minor} /> vs <MoneyText minor={c.right.amount_minor} /> · difference <MoneyText minor={c.difference_minor} />{c.unexplained_minor ? <> · <strong>unexplained <MoneyText minor={c.unexplained_minor} /></strong></> : null}</p>
          {c.explained.filter((e) => e.item_count > 0).map((e) => (
            <details key={e.reason}><summary>{e.reason}: <MoneyText minor={e.amount_minor} /> ({e.item_count})</summary>
              <ul className="item-list">{e.items.map((i, n) => <li key={n}>{Object.entries(i).filter(([k]) => !k.endsWith("_id")).map(([k, v]) => `${k.replace(/_/g, " ")}: ${k.endsWith("_minor") ? formatMinor(Number(v)) : Array.isArray(v) ? v.join(", ") : String(v ?? "")}`).join(" · ")}</li>)}</ul>
            </details>))}
        </section>))}
    </>
  );
}
