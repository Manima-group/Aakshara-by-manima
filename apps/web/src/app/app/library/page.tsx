"use client";

import { Fragment, useState } from "react";
import { ModuleGate } from "@/components/app/ModuleGate";
import { StudentFinder } from "@/components/app/StudentFinder";
import { ConfirmDialog, Field, MoneyText, PageHead, StatusBadge, Tabs } from "@/design/components";
import { ApiErrorView, EmptyState, LoadingState } from "@/design/states";
import { api } from "@/lib/api";
import { formatDate } from "@/lib/format";
import { useSession } from "@/lib/session";
import { useApi } from "@/lib/useApi";

type Book = { id: string; title: string; author: string | null; isbn: string | null; subject: string | null; available: number; copies: number };
type Copy = { id: string; barcode: string; shelf: string | null; status: string };
type Loan = { id: string; title: string; barcode: string; borrower: string | null; borrower_ref: string | null; borrower_type: string; due_on: string; late_days: number; accrued_fine_minor: number; returned_at: string | null; fine_minor: number; fine_waived: boolean };

function Library() {
  const { caps } = useSession();
  const can = (p: string) => !!caps?.permissions.includes(p);
  const operate = can("campus.library.operate");
  const [tab, setTab] = useState(operate ? "desk" : "catalogue");
  const tabs = [
    ...(operate ? [{ id: "desk", label: "Issue & return" }, { id: "overdue", label: "Overdue" }] : []),
    { id: "catalogue", label: "Catalogue" },
  ];
  return (
    <>
      <PageHead title="Library" crumbs={[{ href: "/app", label: "Home" }, { label: "Library" }]}>
        <p className="muted">Issue books by barcode, take returns, and follow up overdue loans. Overdue fines are added to the student&apos;s fee account automatically; waiving one needs a library administrator and a reason.</p>
      </PageHead>
      <Tabs tabs={tabs} active={tab} onChange={setTab} label="Library sections" />
      <div role="tabpanel" id={`panel-${tab}`} aria-labelledby={`tab-${tab}`} className="card">
        {tab === "desk" && <Desk canWaive={can("campus.library.administer")} />}
        {tab === "overdue" && <LoanTable status="open" overdueOnly canWaive={can("campus.library.administer")} />}
        {tab === "catalogue" && <Catalogue canAdd={can("campus.library.administer")} />}
      </div>
    </>
  );
}

function Desk({ canWaive }: { canWaive: boolean }) {
  const [student, setStudent] = useState<string | null>(null);
  const [barcode, setBarcode] = useState("");
  const [days, setDays] = useState("14");
  const [err, setErr] = useState<unknown>(null);
  const [msg, setMsg] = useState("");
  const [tick, setTick] = useState(0);
  async function issue(e: React.FormEvent) {
    e.preventDefault(); setErr(null); setMsg("");
    try {
      const r = await api<{ due_on: string }>("/campus/library/loans", { body: { barcode: barcode.trim(), borrower_type: "student", borrower_id: student, days: Number(days) } });
      setMsg(`Issued ${barcode.trim()}. Due back ${formatDate(r.due_on)}.`); setBarcode(""); setTick((t) => t + 1);
    } catch (x) { setErr(x); }
  }
  return (
    <div className="stack">
      <h2 className="h4">Issue a book</h2>
      <StudentFinder selected={student} onPick={setStudent} />
      {student && (
        <form className="filter-bar" onSubmit={issue}>
          <label htmlFor="lb-code">Copy barcode</label>
          <input id="lb-code" className="input" style={{ maxWidth: 220 }} required value={barcode} onChange={(e) => setBarcode(e.target.value)} placeholder="Scan or type" />
          <label htmlFor="lb-days">Days</label>
          <input id="lb-days" className="input" type="number" min={1} max={120} style={{ width: 90 }} value={days} onChange={(e) => setDays(e.target.value)} />
          <button type="submit" className="btn btn-primary btn-sm">Issue</button>
        </form>
      )}
      {msg && <p role="status">{msg}</p>}
      {err ? <ApiErrorView error={err} /> : null}
      <h2 className="h4">{student ? "This student's books" : "Books out now"}</h2>
      <LoanTable key={`${student}-${tick}`} status="open" borrowerId={student} canWaive={canWaive} />
    </div>
  );
}

function LoanTable({ status, borrowerId, overdueOnly, canWaive }: { status: string; borrowerId?: string | null; overdueOnly?: boolean; canWaive: boolean }) {
  const list = useApi<Loan[]>(`/campus/library/loans?status=${status}${borrowerId ? `&borrower_id=${borrowerId}` : ""}`);
  const [ret, setRet] = useState<Loan | null>(null);
  const [condition, setCondition] = useState("ok");
  const [waive, setWaive] = useState(false);
  const [reason, setReason] = useState("");
  const [err, setErr] = useState<unknown>(null);
  const [msg, setMsg] = useState("");
  async function doReturn() {
    const l = ret!; setRet(null); setErr(null);
    try {
      const r = await api<{ fine_minor: number; fine_waived: boolean; copy_status: string }>(`/campus/library/loans/${l.id}/return`, { body: { condition, waive_fine: waive, waive_reason: waive ? reason : null } });
      setMsg(`${l.title} returned.${r.fine_minor ? (r.fine_waived ? " Fine waived." : ` Fine of ₹${(r.fine_minor / 100).toFixed(2)} added to the fee account.`) : ""}${r.copy_status === "reserved" ? " Copy held for the next reservation." : ""}`);
      setCondition("ok"); setWaive(false); setReason(""); list.reload();
    } catch (x) { setErr(x); }
  }
  const rows = (list.data ?? []).filter((l) => !overdueOnly || l.late_days > 0);
  return (
    <div className="stack">
      {msg && <p role="status">{msg}</p>}
      {err ? <ApiErrorView error={err} /> : null}
      {list.loading ? <LoadingState /> : list.error ? <ApiErrorView error={list.error} onRetry={list.reload} /> : !rows.length ? <EmptyState title={overdueOnly ? "No overdue books" : "No books out"} /> : (
        <div className="table-wrap" tabIndex={0}><table className="data"><caption className="sr-only">Loans</caption>
          <thead><tr><th scope="col">Book</th><th scope="col">Copy</th><th scope="col">Borrower</th><th scope="col">Due</th><th scope="col">Fine so far</th><th scope="col">Action</th></tr></thead>
          <tbody>{rows.map((l) => (
            <tr key={l.id} className={l.late_days ? "row-warn" : undefined}>
              <td>{l.title}</td><td>{l.barcode}</td><td>{l.borrower ?? "—"} <span className="meta">{l.borrower_ref}</span></td>
              <td>{formatDate(l.due_on)}{l.late_days ? <span className="meta"> · {l.late_days} days late</span> : null}</td>
              <td>{l.accrued_fine_minor ? <MoneyText minor={l.accrued_fine_minor} /> : "—"}</td>
              <td><button type="button" className="btn btn-ghost btn-sm" onClick={() => setRet(l)}>Return</button></td>
            </tr>))}
          </tbody></table></div>
      )}
      <ConfirmDialog open={!!ret} title={`Return ${ret?.title ?? ""}`} confirmLabel="Record return" onCancel={() => setRet(null)} onConfirm={doReturn}>
        <div className="stack">
          <Field id="lb-cond" label="Condition">{(a) => <select {...a} className="select" value={condition} onChange={(e) => setCondition(e.target.value)}><option value="ok">Good</option><option value="damaged">Damaged</option><option value="lost">Lost</option></select>}</Field>
          {!!ret?.late_days && canWaive && <label><input type="checkbox" checked={waive} onChange={(e) => setWaive(e.target.checked)} /> Waive the {ret.late_days}-day fine</label>}
          {waive && <Field id="lb-why" label="Reason for waiver" required>{(a) => <input {...a} className="input" value={reason} onChange={(e) => setReason(e.target.value)} />}</Field>}
        </div>
      </ConfirmDialog>
    </div>
  );
}

function Catalogue({ canAdd }: { canAdd: boolean }) {
  const [q, setQ] = useState("");
  const [term, setTerm] = useState("");
  const list = useApi<Book[]>(`/campus/library/books${term ? `?q=${encodeURIComponent(term)}` : ""}`);
  const [open, setOpen] = useState<string | null>(null);
  const [adding, setAdding] = useState(false);
  return (
    <div className="stack">
      <div className="filter-bar">
        <form role="search" className="filter-bar" onSubmit={(e) => { e.preventDefault(); setTerm(q.trim()); }}>
          <label htmlFor="lb-q">Title</label>
          <input id="lb-q" className="input" style={{ maxWidth: 280 }} value={q} onChange={(e) => setQ(e.target.value)} />
          <button type="submit" className="btn btn-ghost btn-sm">Search</button>
        </form>
        {canAdd && <button type="button" className="btn btn-primary btn-sm" onClick={() => setAdding(!adding)}>{adding ? "Cancel" : "Add book"}</button>}
      </div>
      {adding && <AddBook onDone={() => { setAdding(false); list.reload(); }} />}
      {list.loading ? <LoadingState /> : list.error ? <ApiErrorView error={list.error} onRetry={list.reload} /> : !list.data?.length ? <EmptyState title="No books found" /> : (
        <div className="table-wrap" tabIndex={0}><table className="data"><caption className="sr-only">Catalogue</caption>
          <thead><tr><th scope="col">Title</th><th scope="col">Author</th><th scope="col">Subject</th><th scope="col">Available</th><th scope="col">Copies</th></tr></thead>
          <tbody>{list.data.map((b) => (
            <Fragment key={b.id}>
              <tr>
                <td><button type="button" className="linklike" aria-expanded={open === b.id} onClick={() => setOpen(open === b.id ? null : b.id)}>{b.title}</button></td>
                <td>{b.author ?? "—"}</td><td>{b.subject ?? "—"}</td><td>{b.available}</td><td>{b.copies}</td>
              </tr>
              {open === b.id && <tr><td colSpan={5}><Copies bookId={b.id} /></td></tr>}
            </Fragment>))}
          </tbody></table></div>
      )}
    </div>
  );
}

function Copies({ bookId }: { bookId: string }) {
  const c = useApi<{ reservations_waiting: number; copies: Copy[] }>(`/campus/library/books/${bookId}/copies`);
  if (c.loading) return <LoadingState />;
  if (c.error) return <ApiErrorView error={c.error} />;
  return (
    <div>
      <ul className="pick-list">{c.data!.copies.map((x) => <li key={x.id}>{x.barcode} <StatusBadge status={x.status} /></li>)}</ul>
      {c.data!.reservations_waiting > 0 && <p className="meta">{c.data!.reservations_waiting} reservation(s) waiting</p>}
    </div>
  );
}

function AddBook({ onDone }: { onDone: () => void }) {
  const [f, setF] = useState({ title: "", author: "", isbn: "", subject: "", copies: "" });
  const [err, setErr] = useState<unknown>(null);
  async function save(e: React.FormEvent) {
    e.preventDefault(); setErr(null);
    try {
      await api("/campus/library/books", { body: { title: f.title, author: f.author || null, isbn: f.isbn || null, subject: f.subject || null,
        copies: f.copies.split(/[\s,]+/).map((x) => x.trim()).filter(Boolean) } });
      onDone();
    } catch (x) { setErr(x); }
  }
  const set = (k: keyof typeof f) => (e: React.ChangeEvent<HTMLInputElement>) => setF({ ...f, [k]: e.target.value });
  return (
    <form className="card stack" onSubmit={save}>
      <Field id="nb-title" label="Title" required>{(a) => <input {...a} className="input" required value={f.title} onChange={set("title")} />}</Field>
      <div className="grid-2">
        <Field id="nb-author" label="Author">{(a) => <input {...a} className="input" value={f.author} onChange={set("author")} />}</Field>
        <Field id="nb-subject" label="Subject">{(a) => <input {...a} className="input" value={f.subject} onChange={set("subject")} />}</Field>
        <Field id="nb-isbn" label="ISBN">{(a) => <input {...a} className="input" value={f.isbn} onChange={set("isbn")} />}</Field>
        <Field id="nb-copies" label="Copy barcodes" hint="Separate with spaces or commas">{(a) => <input {...a} className="input" value={f.copies} onChange={set("copies")} />}</Field>
      </div>
      {err ? <ApiErrorView error={err} /> : null}
      <div><button type="submit" className="btn btn-primary btn-sm">Save book</button></div>
    </form>
  );
}

export default function Page() {
  return <ModuleGate slug="library"><Library /></ModuleGate>;
}
