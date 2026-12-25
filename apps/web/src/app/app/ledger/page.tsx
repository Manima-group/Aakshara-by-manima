"use client";

import { useState } from "react";
import { ModuleGate } from "@/components/app/ModuleGate";
import { ConfirmDialog, Field, MoneyText, PageHead, StatusBadge, Tabs } from "@/design/components";
import { ApiErrorView, EmptyState, LoadingState } from "@/design/states";
import { api } from "@/lib/api";
import { formatDate, formatDateTime, formatMinor, humanize } from "@/lib/format";
import { useSession } from "@/lib/session";
import { useApi } from "@/lib/useApi";

type Period = { id: string; code: string; start_date: string; end_date: string; status: string; reopen_until: string | null; checklist: Checklist | Record<string, never> };
type Checklist = { pending_cheques: number; unmatched_bank_lines: number; trial_balance_balanced: boolean; unposted_journal_requests?: number; pending_adjustments?: number;
  receivables_minor?: number; advances_minor?: number; deposits_held_minor?: number };
type TB = { rows: { account: string; name: string; currency: string; debit_minor: number; credit_minor: number; balance_minor: number }[]; totals: Record<string, { debit_minor: number; credit_minor: number }>; balanced: boolean };
type Acct = { code: string; name: string; kind: string; active: boolean };
type JLine = { account: string; name: string; debit_minor: number; credit_minor: number };
type Journal = { id: string; ref: string; entry_date: string; period: string; memo: string; source_type: string; reverses: string | null; lines: JLine[] };
type JReq = { id: string; memo: string; status: string; created_at: string; lines: JLine[]; total_minor: number; requested_by: string | null; decided_by: string | null; requested_by_me: boolean; can_approve: boolean };

const SOURCE: Record<string, string> = { manual: "Manual journal", payment: "Fee payment", invoice: "Fee invoice", refund: "Refund", bank_line: "Bank credit", reversal: "Reversal", concession: "Concession", migration: "Migrated balance", payroll: "Payroll", settlement: "Gateway settlement" };

function usePeriods() {
  const p = useApi<Period[]>("/finance/periods");
  const open = (p.data ?? []).find((x) => x.status === "open") ?? (p.data ?? []).at(-1);
  return { ...p, current: open };
}

function Ledger() {
  const { caps } = useSession();
  const can = (x: string) => !!caps?.permissions.includes(x);
  const accountsOn = caps?.features["finance.accounts"]?.state === "enabled";
  const tabs = [
    { id: "tb", label: "Trial balance" },
    { id: "journals", label: "Journals" },
    ...(accountsOn ? [{ id: "manual", label: "Manual journals" }] : []),
    ...(can("finance.close.read") ? [{ id: "periods", label: "Periods & close" }] : []),
  ];
  const [tab, setTab] = useState("tb");
  return (
    <>
      <PageHead title="Ledger & close" crumbs={[{ href: "/app", label: "Home" }, { label: "Ledger & close" }]}>
        <p className="muted">Every fee, payment, refund and concession posts a balanced double-entry journal automatically. Manual journals need a second person. Close each financial year once cheques are cleared and bank credits are matched.</p>
      </PageHead>
      <Tabs tabs={tabs} active={tab} onChange={setTab} label="Ledger sections" />
      <div role="tabpanel" id={`panel-${tab}`} aria-labelledby={`tab-${tab}`} className="card stack">
        {tab === "tb" && <TrialBalance canExport={accountsOn && can("finance.ledger.export")} />}
        {tab === "journals" && <Journals />}
        {tab === "manual" && <ManualJournals canPost={can("finance.ledger.post")} canApprove={can("finance.ledger.approve")} />}
        {tab === "periods" && <Periods canClose={can("finance.close.administer")} canReopen={can("finance.close.reopen")} />}
      </div>
    </>
  );
}

function PeriodPicker({ value, onChange, periods }: { value: string; onChange: (v: string) => void; periods: Period[] }) {
  return (
    <>
      <label htmlFor="pp-period">Financial year</label>
      <select id="pp-period" className="input" style={{ maxWidth: 200 }} value={value} onChange={(e) => onChange(e.target.value)}>
        <option value="">All years</option>
        {periods.map((p) => <option key={p.id} value={p.code}>{p.code}{p.status !== "open" ? ` (${p.status})` : ""}</option>)}
      </select>
    </>
  );
}

function TrialBalance({ canExport }: { canExport: boolean }) {
  const periods = usePeriods();
  const [period, setPeriod] = useState<string | null>(null);
  const code = period ?? periods.current?.code ?? "";
  const tb = useApi<TB>(periods.loading ? null : `/finance/ledger/trial-balance${code ? `?period=${encodeURIComponent(code)}` : ""}`);
  return (
    <>
      <div className="filter-bar">
        <PeriodPicker value={code} onChange={setPeriod} periods={periods.data ?? []} />
        {canExport && <a className="btn btn-ghost btn-sm" href={`/api/v1/finance/ledger/export/tally${code ? `?period=${encodeURIComponent(code)}` : ""}`} download>Download for Tally (CSV)</a>}
      </div>
      {tb.loading || !tb.data ? (tb.error ? <ApiErrorView error={tb.error} onRetry={tb.reload} /> : <LoadingState />) : !tb.data.rows.length ? <EmptyState title="Nothing posted in this year yet" /> : (
        <>
          <p role="status" className={tb.data.balanced ? "meta" : "card next-step"}>{tb.data.balanced ? "✓ Debits equal credits." : "Debits and credits do not match. Tell Manima support."}</p>
          <div className="table-wrap" tabIndex={0}><table className="data"><caption className="sr-only">Trial balance</caption>
            <thead><tr><th scope="col">Account</th><th scope="col" className="num">Debits</th><th scope="col" className="num">Credits</th><th scope="col" className="num">Balance</th></tr></thead>
            <tbody>{tb.data.rows.map((r) => (
              <tr key={`${r.account}-${r.currency}`}><td>{r.name} <span className="meta">{r.account}</span></td><td className="num"><MoneyText minor={r.debit_minor} /></td><td className="num"><MoneyText minor={r.credit_minor} /></td>
                <td className="num">{r.balance_minor >= 0 ? <><MoneyText minor={r.balance_minor} /> Dr</> : <><MoneyText minor={-r.balance_minor} /> Cr</>}</td></tr>))}
              {Object.entries(tb.data.totals).map(([cur, t]) => <tr key={cur}><th scope="row">Total</th><td className="num"><strong><MoneyText minor={t.debit_minor} /></strong></td><td className="num"><strong><MoneyText minor={t.credit_minor} /></strong></td><td /></tr>)}
            </tbody></table></div>
        </>
      )}
    </>
  );
}

function Journals() {
  const periods = usePeriods();
  const accts = useApi<Acct[]>("/finance/ledger/accounts");
  const [period, setPeriod] = useState<string | null>(null);
  const [account, setAccount] = useState("");
  const [open, setOpen] = useState<string | null>(null);
  const code = period ?? periods.current?.code ?? "";
  const qs = new URLSearchParams({ limit: "100", ...(code ? { period: code } : {}), ...(account ? { account } : {}) });
  const list = useApi<Journal[]>(periods.loading ? null : `/finance/ledger/journals?${qs}`);
  return (
    <>
      <div className="filter-bar">
        <PeriodPicker value={code} onChange={setPeriod} periods={periods.data ?? []} />
        <label htmlFor="jr-acct">Account</label>
        <select id="jr-acct" className="input" style={{ maxWidth: 260 }} value={account} onChange={(e) => setAccount(e.target.value)}>
          <option value="">Any account</option>{(accts.data ?? []).map((a) => <option key={a.code} value={a.code}>{a.code} · {a.name}</option>)}
        </select>
      </div>
      {list.loading || !list.data ? (list.error ? <ApiErrorView error={list.error} onRetry={list.reload} /> : <LoadingState />) : !list.data.length ? <EmptyState title="No journals match" /> : (
        <div className="table-wrap" tabIndex={0}><table className="data"><caption className="sr-only">Journals, newest first</caption>
          <thead><tr><th scope="col">Date</th><th scope="col">What</th><th scope="col">Reference</th><th scope="col" className="num">Amount</th></tr></thead>
          <tbody>{list.data.map((j) => {
            const amt = j.lines.reduce((a, l) => a + l.debit_minor, 0);
            return [
              <tr key={j.id}>
                <td>{formatDate(j.entry_date)}</td>
                <td><button type="button" className="linklike" aria-expanded={open === j.id} onClick={() => setOpen(open === j.id ? null : j.id)}>{j.memo}</button><div className="meta">{SOURCE[j.source_type] ?? humanize(j.source_type)}{j.reverses ? " · reversal" : ""}</div></td>
                <td className="meta">{j.ref}</td>
                <td className="num"><MoneyText minor={amt} /></td>
              </tr>,
              open === j.id ? <tr key={`${j.id}-l`}><td colSpan={4}>
                <table className="data"><caption className="sr-only">Lines of {j.memo}</caption><thead><tr><th scope="col">Account</th><th scope="col" className="num">Debit</th><th scope="col" className="num">Credit</th></tr></thead>
                  <tbody>{j.lines.map((l, i) => <tr key={i}><td>{l.name} <span className="meta">{l.account}</span></td><td className="num">{l.debit_minor ? <MoneyText minor={l.debit_minor} /> : ""}</td><td className="num">{l.credit_minor ? <MoneyText minor={l.credit_minor} /> : ""}</td></tr>)}</tbody></table>
              </td></tr> : null,
            ];
          })}
          </tbody></table></div>
      )}
    </>
  );
}

type Draft = { account: string; side: "dr" | "cr"; amount: string };

function ManualJournals({ canPost, canApprove }: { canPost: boolean; canApprove: boolean }) {
  const accts = useApi<Acct[]>("/finance/ledger/accounts");
  const list = useApi<JReq[]>("/finance/ledger/journal-requests");
  const [memo, setMemo] = useState("");
  const [lines, setLines] = useState<Draft[]>([{ account: "", side: "dr", amount: "" }, { account: "", side: "cr", amount: "" }]);
  const [rejecting, setRejecting] = useState<JReq | null>(null);
  const [reason, setReason] = useState("");
  const [err, setErr] = useState<unknown>(null);
  const [msg, setMsg] = useState<string | null>(null);
  const minor = (s: string) => Math.round(parseFloat(s || "0") * 100);
  const dr = lines.filter((l) => l.side === "dr").reduce((a, l) => a + minor(l.amount), 0);
  const cr = lines.filter((l) => l.side === "cr").reduce((a, l) => a + minor(l.amount), 0);
  const run = async (fn: () => Promise<unknown>, done: string) => { setErr(null); setMsg(null); try { await fn(); setMsg(done); list.reload(); } catch (x) { setErr(x); } };
  const set = (i: number, patch: Partial<Draft>) => setLines(lines.map((l, j) => (j === i ? { ...l, ...patch } : l)));
  return (
    <>
      {canPost && (
        <form className="card stack" aria-labelledby="mj-h" onSubmit={(e) => { e.preventDefault(); run(() => api("/finance/ledger/journal-requests", { body: { memo, lines: lines.map((l) => ({ account: l.account, debit_minor: l.side === "dr" ? minor(l.amount) : 0, credit_minor: l.side === "cr" ? minor(l.amount) : 0 })) } }), "Journal sent for approval. Someone else must approve it before it is posted.").then(() => { setMemo(""); setLines([{ account: "", side: "dr", amount: "" }, { account: "", side: "cr", amount: "" }]); }); }}>
          <h2 id="mj-h" style={{ fontSize: 16 }}>New manual journal</h2>
          <Field id="mj-memo" label="Why" required>{(a) => <input {...a} className="input" minLength={3} maxLength={300} value={memo} onChange={(e) => setMemo(e.target.value)} />}</Field>
          {lines.map((l, i) => (
            <div key={i} className="filter-bar">
              <label htmlFor={`mj-a${i}`}>Account</label>
              <select id={`mj-a${i}`} className="input" style={{ maxWidth: 280 }} required value={l.account} onChange={(e) => set(i, { account: e.target.value })}><option value="">Choose…</option>{(accts.data ?? []).filter((a) => a.active).map((a) => <option key={a.code} value={a.code}>{a.code} · {a.name}</option>)}</select>
              <label htmlFor={`mj-s${i}`}>Side</label>
              <select id={`mj-s${i}`} className="input" style={{ maxWidth: 120 }} value={l.side} onChange={(e) => set(i, { side: e.target.value as "dr" | "cr" })}><option value="dr">Debit</option><option value="cr">Credit</option></select>
              <label htmlFor={`mj-m${i}`}>₹</label>
              <input id={`mj-m${i}`} className="input" style={{ maxWidth: 140 }} type="number" min={0.01} step="0.01" required value={l.amount} onChange={(e) => set(i, { amount: e.target.value })} />
              {lines.length > 2 && <button type="button" className="btn btn-ghost btn-sm" onClick={() => setLines(lines.filter((_, j) => j !== i))}>Remove</button>}
            </div>
          ))}
          <div className="filter-bar">
            <button type="button" className="btn btn-ghost btn-sm" onClick={() => setLines([...lines, { account: "", side: "dr", amount: "" }])}>Add line</button>
            <span className={dr === cr ? "meta" : "err"} role="status">Debits {formatMinor(dr)} · Credits {formatMinor(cr)}{dr === cr ? " · balanced" : " · must be equal"}</span>
          </div>
          <div className="btn-row"><button type="submit" className="btn btn-primary btn-sm" disabled={dr !== cr || dr === 0}>Send for approval</button></div>
        </form>
      )}
      {msg && <p role="status" className="card next-step">{msg}</p>}
      {err ? <ApiErrorView error={err} /> : null}
      {list.loading ? <LoadingState /> : list.error ? <ApiErrorView error={list.error} onRetry={list.reload} /> : !list.data?.length ? <EmptyState title="No manual journals yet" /> : (
        <ul className="item-list">{list.data.map((m) => (
          <li key={m.id}>
            <div style={{ flex: 1, minWidth: 280 }}><strong>{m.memo}</strong> · {formatMinor(m.total_minor)}
              <div className="meta">{m.lines.map((l) => `${l.debit_minor ? "Dr" : "Cr"} ${l.name} ${formatMinor(l.debit_minor || l.credit_minor)}`).join(" · ")}</div>
              <div className="meta">by {m.requested_by_me ? "you" : m.requested_by ?? "—"} · {formatDateTime(m.created_at)}{m.decided_by ? ` · decided by ${m.decided_by}` : ""}</div></div>
            <StatusBadge status={m.status} />
            {canApprove && m.status === "requested" && <div className="btn-row">
              {m.can_approve && <button type="button" className="btn btn-primary btn-sm" onClick={() => run(() => api(`/finance/ledger/journal-requests/${m.id}/approve`, { body: {} }), "Journal posted to the ledger.")}>Approve and post</button>}
              <button type="button" className="btn btn-ghost btn-sm" onClick={() => setRejecting(m)}>{m.requested_by_me ? "Withdraw" : "Reject"}</button>
            </div>}
            {m.status === "requested" && m.requested_by_me && <span className="meta">Another person must approve</span>}
          </li>))}
        </ul>
      )}
      <ConfirmDialog open={!!rejecting} title="Reject this journal?" confirmLabel="Reject" destructive onCancel={() => setRejecting(null)}
        onConfirm={() => rejecting && run(() => api(`/finance/ledger/journal-requests/${rejecting.id}/reject`, { body: { reason } }), "Journal rejected.").then(() => { setRejecting(null); setReason(""); })}>
        <Field id="mj-reason" label="Reason" required>{(a) => <input {...a} className="input" minLength={3} value={reason} onChange={(e) => setReason(e.target.value)} />}</Field>
      </ConfirmDialog>
    </>
  );
}

function Periods({ canClose, canReopen }: { canClose: boolean; canReopen: boolean }) {
  const list = useApi<Period[]>("/finance/periods");
  const [closing, setClosing] = useState<{ p: Period; c: Checklist; lock: boolean } | null>(null);
  const [reopen, setReopen] = useState<Period | null>(null);
  const [rf, setRf] = useState({ until: "", reason: "" });
  const [ack, setAck] = useState("");
  const [err, setErr] = useState<unknown>(null);
  const [msg, setMsg] = useState<string | null>(null);
  const run = async (fn: () => Promise<unknown>, done: string) => { setErr(null); setMsg(null); try { await fn(); setMsg(done); list.reload(); } catch (x) { setErr(x); } };
  async function startClose(p: Period, lock: boolean) {
    setErr(null);
    try { setClosing({ p, c: await api<Checklist>(`/finance/periods/${p.id}/checklist`), lock }); } catch (x) { setErr(x); }
  }
  const issues = (c: Checklist) => [c.pending_cheques ? `${c.pending_cheques} cheque${c.pending_cheques === 1 ? "" : "s"} not yet cleared` : null, c.unmatched_bank_lines ? `${c.unmatched_bank_lines} bank credit${c.unmatched_bank_lines === 1 ? "" : "s"} not matched to a student` : null, c.unposted_journal_requests ? `${c.unposted_journal_requests} manual journal(s) waiting for approval` : null, c.pending_adjustments ? `${c.pending_adjustments} write-off or petty cash request(s) waiting` : null, c.trial_balance_balanced ? null : "trial balance does not balance"].filter(Boolean) as string[];
  return (
    <>
      {msg && <p role="status" className="card next-step">{msg}</p>}
      {err ? <ApiErrorView error={err} /> : null}
      {list.loading ? <LoadingState /> : list.error ? <ApiErrorView error={list.error} onRetry={list.reload} /> : !list.data?.length ? <EmptyState title="No financial years set up" /> : (
        <div className="table-wrap" tabIndex={0}><table className="data"><caption className="sr-only">Financial years</caption>
          <thead><tr><th scope="col">Year</th><th scope="col">From</th><th scope="col">To</th><th scope="col">Status</th><th scope="col">At close</th><th scope="col"><span className="sr-only">Actions</span></th></tr></thead>
          <tbody>{list.data.map((p) => {
            const c = p.checklist as Checklist;
            return (
              <tr key={p.id}>
                <td><strong>{p.code}</strong></td><td>{formatDate(p.start_date)}</td><td>{formatDate(p.end_date)}</td>
                <td><StatusBadge status={p.status} />{p.reopen_until ? <div className="meta">open for corrections until {formatDate(p.reopen_until)}</div> : null}</td>
                <td className="meta">{"pending_cheques" in c ? (issues(c).join("; ") || "All clear") : "—"}</td>
                <td><div className="btn-row">
                  {canClose && p.status === "open" && <button type="button" className="btn btn-ghost btn-sm" onClick={() => startClose(p, false)}>Close year</button>}
                  {canClose && p.status === "closed" && <button type="button" className="btn btn-ghost btn-sm" onClick={() => startClose(p, true)}>Lock for good</button>}
                  {canReopen && p.status === "closed" && <button type="button" className="btn btn-ghost btn-sm" onClick={() => { setRf({ until: "", reason: "" }); setReopen(p); }}>Allow corrections</button>}
                </div></td>
              </tr>);
          })}
          </tbody></table></div>
      )}
      <ConfirmDialog open={!!closing} title={closing ? `${closing.lock ? "Lock" : "Close"} ${closing.p.code}?` : ""} confirmLabel={closing?.lock ? "Lock for good" : "Close year"} destructive={closing?.lock}
        onCancel={() => setClosing(null)} onConfirm={() => closing && run(() => api(`/finance/periods/${closing.p.id}/close`, { body: { lock: closing.lock, acknowledge_open_items: !!ack, reason: ack || null } }), `${closing.p.code} ${closing.lock ? "locked" : "closed"}.`).then(() => { setClosing(null); setAck(""); })}
        body={closing ? (issues(closing.c).length ? <div className="card next-step"><strong>Still open:</strong> {issues(closing.c).join("; ")}. {closing.c.trial_balance_balanced ? (closing.lock ? "Clear these before locking." : "To close anyway, explain below; the open items are recorded with the close.") : "The books must balance before the year can close."}</div> : <p>All clear: cheques cleared, bank credits matched, no requests waiting and the books balance.</p>) : null}>
        {closing && "receivables_minor" in closing.c && <p className="meta">Confirm these balances: fees receivable {formatMinor(closing.c.receivables_minor ?? 0)}, advances held {formatMinor(closing.c.advances_minor ?? 0)}, deposits held {formatMinor(closing.c.deposits_held_minor ?? 0)}.</p>}
        {closing && !closing.lock && issues(closing.c).length > 0 && closing.c.trial_balance_balanced && <Field id="cl-ack" label="Why close with open items" hint="At least 15 characters">{(a) => <input {...a} className="input" value={ack} onChange={(e) => setAck(e.target.value)} />}</Field>}
        {closing?.lock && <p className="meta">A locked year can never be reopened.</p>}
      </ConfirmDialog>
      <ConfirmDialog open={!!reopen} title={`Allow corrections in ${reopen?.code ?? ""}?`} confirmLabel="Allow corrections" onCancel={() => setReopen(null)}
        onConfirm={() => reopen && run(() => api(`/finance/periods/${reopen.id}/reopen`, { body: rf }), `${reopen.code} open for corrections until ${formatDate(rf.until)}.`).then(() => setReopen(null))}
        body="Someone other than the person who closed the year must allow this, for at most 30 days.">
        <Field id="rp-until" label="Until" required>{(a) => <input {...a} className="input" type="date" value={rf.until} onChange={(e) => setRf({ ...rf, until: e.target.value })} />}</Field>
        <Field id="rp-reason" label="Reason" required>{(a) => <input {...a} className="input" minLength={3} value={rf.reason} onChange={(e) => setRf({ ...rf, reason: e.target.value })} />}</Field>
      </ConfirmDialog>
    </>
  );
}

export default function Page() {
  return <ModuleGate slug="ledger"><Ledger /></ModuleGate>;
}
