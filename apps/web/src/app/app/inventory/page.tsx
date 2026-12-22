"use client";

import { useState } from "react";
import { ModuleGate } from "@/components/app/ModuleGate";
import { ConfirmDialog, Field, MoneyText, PageHead, StatusBadge, Tabs } from "@/design/components";
import { ApiErrorView, EmptyState, LoadingState } from "@/design/states";
import { api } from "@/lib/api";
import { formatDateTime, formatMinor, humanize } from "@/lib/format";
import { useSession } from "@/lib/session";
import { useApi } from "@/lib/useApi";

type Item = { id: string; code: string; name: string; category: string; stock_qty: number; price_minor: number; reorder: boolean };
type Move = { qty: number; kind: string; reason: string | null; ref_type: string | null; at: string };
type Vendor = { id: string; name: string; gstin: string | null; bank_account_last4: string | null; status: string };
type NLine = { item_id: string; qty: number; code: string; name: string; unit: string; est_unit_minor?: number; unit_minor?: number; received?: number };
type PR = { id: string; title: string; status: string; estimate_minor: number; lines: NLine[]; quotations: { id: string; vendor: string | null; amount_minor: number; lines: NLine[] }[]; order: { id: string; number: string; status: string } | null; requested_by: string | null; requested_by_me: boolean; can_approve: boolean; created_at: string };
type Bill = { id: string; bill_no: string; amount_minor: number; match_status: string; status: string; recorded_by: string | null; can_approve: boolean };
type PO = { id: string; number: string; vendor: string | null; status: string; amount_minor: number; lines: NLine[]; created_at: string; bills: Bill[] };

const CATS = ["stationery", "uniform", "canteen", "consumable", "asset"];
const rupees = (s: string) => Math.round(parseFloat(s || "0") * 100);

function Inventory() {
  const { caps } = useSession();
  const can = (p: string) => !!caps?.permissions.includes(p);
  const procOn = caps?.features["campus.procurement"]?.state === "enabled" && can("campus.procurement.read");
  const tabs = [{ id: "stock", label: "Stock" }, ...(procOn ? [{ id: "requests", label: "Purchase requests" }, { id: "orders", label: "Orders & bills" }, { id: "vendors", label: "Vendors" }] : [])];
  const [tab, setTab] = useState("stock");
  return (
    <>
      <PageHead title="Inventory & procurement" crumbs={[{ href: "/app", label: "Home" }, { label: "Inventory & procurement" }]}>
        <p className="muted">Keep track of stock and buy what runs low. A purchase goes request → approval by a second person → quotations → order → goods received → supplier bill. A bill is approved only when it matches the order and what was received.</p>
      </PageHead>
      <Tabs tabs={tabs} active={tab} onChange={setTab} label="Inventory sections" />
      <div role="tabpanel" id={`panel-${tab}`} aria-labelledby={`tab-${tab}`} className="card stack">
        {tab === "stock" && <Stock canAdd={can("campus.inventory.administer")} canMove={can("campus.inventory.operate")} />}
        {tab === "requests" && <Requests can={can} />}
        {tab === "orders" && <Orders can={can} />}
        {tab === "vendors" && <Vendors canAdd={can("campus.procurement.approve")} />}
      </div>
    </>
  );
}

function Stock({ canAdd, canMove }: { canAdd: boolean; canMove: boolean }) {
  const list = useApi<Item[]>("/campus/inventory/items");
  const [lowOnly, setLowOnly] = useState(false);
  const [sel, setSel] = useState<Item | null>(null);
  const [adding, setAdding] = useState(false);
  const [f, setF] = useState({ code: "", name: "", category: "stationery", unit: "pc", price: "", reorder: "" });
  const [err, setErr] = useState<unknown>(null);
  async function add(e: React.FormEvent) {
    e.preventDefault(); setErr(null);
    try { await api("/campus/inventory/items", { body: { code: f.code, name: f.name, category: f.category, unit: f.unit, price_minor: rupees(f.price), reorder_level: Number(f.reorder || 0) } }); setAdding(false); setF({ code: "", name: "", category: "stationery", unit: "pc", price: "", reorder: "" }); list.reload(); } catch (x) { setErr(x); }
  }
  const items = (list.data ?? []).filter((i) => !lowOnly || i.reorder);
  const low = (list.data ?? []).filter((i) => i.reorder).length;
  return (
    <>
      <div className="filter-bar">
        <label className="radio-row"><input type="checkbox" checked={lowOnly} onChange={(e) => setLowOnly(e.target.checked)} /> Only items to reorder{low ? ` (${low})` : ""}</label>
        {canAdd && !adding && <button type="button" className="btn btn-primary btn-sm" onClick={() => setAdding(true)}>Add item</button>}
      </div>
      {adding && (
        <form className="card stack" onSubmit={add} aria-labelledby="ai-h">
          <h2 id="ai-h" style={{ fontSize: 16 }}>New stock item</h2>
          <div className="grid-2">
            <Field id="ai-code" label="Code" required>{(a) => <input {...a} className="input" maxLength={30} value={f.code} onChange={(e) => setF({ ...f, code: e.target.value })} />}</Field>
            <Field id="ai-name" label="Name" required>{(a) => <input {...a} className="input" value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} />}</Field>
            <Field id="ai-cat" label="Kind">{(a) => <select {...a} className="input" value={f.category} onChange={(e) => setF({ ...f, category: e.target.value })}>{CATS.map((c) => <option key={c} value={c}>{humanize(c)}</option>)}</select>}</Field>
            <Field id="ai-unit" label="Unit">{(a) => <input {...a} className="input" maxLength={10} value={f.unit} onChange={(e) => setF({ ...f, unit: e.target.value })} />}</Field>
            <Field id="ai-price" label="Selling price (₹)" hint="For items sold at the counter or canteen.">{(a) => <input {...a} className="input" type="number" min={0} step="0.01" value={f.price} onChange={(e) => setF({ ...f, price: e.target.value })} />}</Field>
            <Field id="ai-reorder" label="Reorder when stock falls to">{(a) => <input {...a} className="input" type="number" min={0} value={f.reorder} onChange={(e) => setF({ ...f, reorder: e.target.value })} />}</Field>
          </div>
          {err ? <ApiErrorView error={err} /> : null}
          <div className="btn-row"><button type="submit" className="btn btn-primary btn-sm">Add item</button><button type="button" className="btn btn-ghost btn-sm" onClick={() => setAdding(false)}>Cancel</button></div>
        </form>
      )}
      {list.loading ? <LoadingState /> : list.error ? <ApiErrorView error={list.error} onRetry={list.reload} /> : !items.length ? <EmptyState title={lowOnly ? "Nothing needs reordering" : "No stock items yet"} /> : (
        <div className="table-wrap" tabIndex={0}><table className="data"><caption className="sr-only">Stock items</caption>
          <thead><tr><th scope="col">Item</th><th scope="col">Kind</th><th scope="col" className="num">In stock</th><th scope="col" className="num">Price</th></tr></thead>
          <tbody>{items.map((i) => (
            <tr key={i.id} className={i.reorder ? "row-warn" : undefined}>
              <td><button type="button" className="linklike" aria-expanded={sel?.id === i.id} onClick={() => setSel(sel?.id === i.id ? null : i)}>{i.name}</button><div className="meta">{i.code}</div></td>
              <td>{humanize(i.category)}</td>
              <td className="num">{i.stock_qty}{i.reorder ? <div className="meta">reorder</div> : null}</td>
              <td className="num">{i.price_minor ? <MoneyText minor={i.price_minor} /> : "—"}</td>
            </tr>))}
          </tbody></table></div>
      )}
      {sel && <ItemPanel item={sel} canMove={canMove} onChange={list.reload} />}
    </>
  );
}

function ItemPanel({ item, canMove, onChange }: { item: Item; canMove: boolean; onChange: () => void }) {
  const mv = useApi<Move[]>(`/campus/inventory/items/${item.id}/movements`);
  const [f, setF] = useState({ kind: "issue", qty: "", reason: "" });
  const [err, setErr] = useState<unknown>(null);
  async function move(e: React.FormEvent) {
    e.preventDefault(); setErr(null);
    const n = Math.abs(Number(f.qty));
    const qty = f.kind === "issue" ? -n : f.kind === "adjustment" ? Number(f.qty) : n;
    try { await api(`/campus/inventory/items/${item.id}/movements`, { body: { kind: f.kind, qty, reason: f.reason } }); setF({ kind: "issue", qty: "", reason: "" }); mv.reload(); onChange(); } catch (x) { setErr(x); }
  }
  return (
    <section className="card stack" aria-labelledby="ip-h">
      <h2 id="ip-h" style={{ fontSize: 18, margin: 0 }}>{item.name} <span className="meta">{item.code}</span></h2>
      {canMove && (
        <form className="filter-bar" onSubmit={move}>
          <label htmlFor="mv-kind">Record</label>
          <select id="mv-kind" className="input" style={{ maxWidth: 180 }} value={f.kind} onChange={(e) => setF({ ...f, kind: e.target.value })}>
            <option value="issue">Issued out</option><option value="receipt">Received in</option><option value="return">Returned</option><option value="adjustment">Count correction (+/−)</option>
          </select>
          <label htmlFor="mv-qty">Quantity</label>
          <input id="mv-qty" className="input" style={{ maxWidth: 110 }} type="number" required value={f.qty} onChange={(e) => setF({ ...f, qty: e.target.value })} />
          <label htmlFor="mv-reason">Reason</label>
          <input id="mv-reason" className="input" style={{ maxWidth: 260 }} required minLength={2} value={f.reason} onChange={(e) => setF({ ...f, reason: e.target.value })} />
          <button type="submit" className="btn btn-primary btn-sm">Save</button>
        </form>
      )}
      {err ? <ApiErrorView error={err} /> : null}
      {mv.loading || !mv.data ? (mv.error ? <ApiErrorView error={mv.error} /> : <LoadingState />) : !mv.data.length ? <p className="meta">No stock movements yet.</p> : (
        <div className="table-wrap" tabIndex={0}><table className="data"><caption className="sr-only">Stock movements</caption>
          <thead><tr><th scope="col">When</th><th scope="col">What</th><th scope="col" className="num">Change</th><th scope="col">Reason</th></tr></thead>
          <tbody>{mv.data.map((m, i) => <tr key={i}><td>{formatDateTime(m.at)}</td><td>{humanize(m.kind)}</td><td className="num">{m.qty > 0 ? `+${m.qty}` : m.qty}</td><td>{m.reason ?? (m.ref_type ? humanize(m.ref_type) : "—")}</td></tr>)}</tbody>
        </table></div>
      )}
    </section>
  );
}

function Requests({ can }: { can: (p: string) => boolean }) {
  const list = useApi<PR[]>("/campus/procurement/requests");
  const items = useApi<Item[]>("/campus/inventory/items");
  const vendors = useApi<Vendor[]>("/campus/procurement/vendors");
  const [creating, setCreating] = useState(false);
  const [nf, setNf] = useState({ title: "", item_id: "", qty: "", est: "" });
  const [quoteFor, setQuoteFor] = useState<PR | null>(null);
  const [qf, setQf] = useState<{ vendor_id: string; prices: Record<string, string> }>({ vendor_id: "", prices: {} });
  const [rejecting, setRejecting] = useState<PR | null>(null);
  const [reason, setReason] = useState("");
  const [err, setErr] = useState<unknown>(null);
  const [msg, setMsg] = useState<string | null>(null);
  const run = async (fn: () => Promise<unknown>, done: string) => { setErr(null); setMsg(null); try { await fn(); setMsg(done); list.reload(); } catch (x) { setErr(x); } };
  return (
    <>
      {can("campus.procurement.request") && !creating && <div><button type="button" className="btn btn-primary btn-sm" onClick={() => setCreating(true)}>New purchase request</button></div>}
      {creating && (
        <form className="card stack" aria-labelledby="pr-h" onSubmit={(e) => { e.preventDefault(); run(() => api("/campus/procurement/requests", { body: { title: nf.title, lines: [{ item_id: nf.item_id, qty: Number(nf.qty), est_unit_minor: rupees(nf.est) }] } }), "Request sent. Someone else must approve it.").then(() => setCreating(false)); }}>
          <h2 id="pr-h" style={{ fontSize: 16 }}>New purchase request</h2>
          <div className="grid-2">
            <Field id="pr-title" label="What is it for" required>{(a) => <input {...a} className="input" minLength={2} value={nf.title} onChange={(e) => setNf({ ...nf, title: e.target.value })} />}</Field>
            <Field id="pr-item" label="Item" required>{(a) => <select {...a} className="input" value={nf.item_id} onChange={(e) => setNf({ ...nf, item_id: e.target.value })}><option value="">Choose…</option>{(items.data ?? []).map((i) => <option key={i.id} value={i.id}>{i.name} ({i.stock_qty} in stock)</option>)}</select>}</Field>
            <Field id="pr-qty" label="Quantity" required>{(a) => <input {...a} className="input" type="number" min={1} value={nf.qty} onChange={(e) => setNf({ ...nf, qty: e.target.value })} />}</Field>
            <Field id="pr-est" label="Expected price each (₹)" required>{(a) => <input {...a} className="input" type="number" min={0} step="0.01" value={nf.est} onChange={(e) => setNf({ ...nf, est: e.target.value })} />}</Field>
          </div>
          <div className="btn-row"><button type="submit" className="btn btn-primary btn-sm">Send for approval</button><button type="button" className="btn btn-ghost btn-sm" onClick={() => setCreating(false)}>Cancel</button></div>
        </form>
      )}
      {msg && <p role="status" className="card next-step">{msg}</p>}
      {err ? <ApiErrorView error={err} /> : null}
      {list.loading ? <LoadingState /> : list.error ? <ApiErrorView error={list.error} onRetry={list.reload} /> : !list.data?.length ? <EmptyState title="No purchase requests yet" /> : (
        <ul className="item-list">{list.data.map((p) => (
          <li key={p.id}>
            <div style={{ flex: 1, minWidth: 280 }}>
              <strong>{p.title}</strong> · about {formatMinor(p.estimate_minor)}
              <div className="meta">{p.lines.map((l) => `${l.qty} × ${l.name}`).join(", ")} · asked by {p.requested_by_me ? "you" : p.requested_by ?? "—"} · {formatDateTime(p.created_at)}</div>
              {p.quotations.length > 0 && <div className="meta">Quotes: {p.quotations.map((q) => `${q.vendor} ${formatMinor(q.amount_minor)}`).join(" · ")}</div>}
              {p.order && <div className="meta">Order {p.order.number} ({humanize(p.order.status)})</div>}
            </div>
            <StatusBadge status={p.status} />
            <div className="btn-row">
              {p.can_approve && <button type="button" className="btn btn-primary btn-sm" onClick={() => run(() => api(`/campus/procurement/requests/${p.id}/approve`, { body: {} }), `Approved “${p.title}”. Collect quotations next.`)}>Approve</button>}
              {p.status === "submitted" && p.requested_by_me && <span className="meta">Another person must approve</span>}
              {can("campus.procurement.approve") && ["submitted", "approved"].includes(p.status) && <button type="button" className="btn btn-ghost btn-sm" onClick={() => setRejecting(p)}>Reject</button>}
              {can("campus.procurement.request") && ["submitted", "approved"].includes(p.status) && <button type="button" className="btn btn-ghost btn-sm" onClick={() => { setQf({ vendor_id: "", prices: {} }); setQuoteFor(p); }}>Add quotation</button>}
              {can("campus.procurement.approve") && p.status === "approved" && p.quotations.map((q) => (
                <button key={q.id} type="button" className="btn btn-primary btn-sm" onClick={() => run(() => api(`/campus/procurement/requests/${p.id}/order`, { body: { quotation_id: q.id } }), `Order raised with ${q.vendor}.`)}>Order from {q.vendor}</button>
              ))}
            </div>
          </li>))}
        </ul>
      )}
      <ConfirmDialog open={!!quoteFor} title={`Quotation for “${quoteFor?.title ?? ""}”`} confirmLabel="Save quotation" onCancel={() => setQuoteFor(null)}
        onConfirm={() => quoteFor && run(() => api(`/campus/procurement/requests/${quoteFor.id}/quotations`, { body: { vendor_id: qf.vendor_id, lines: quoteFor.lines.map((l) => ({ item_id: l.item_id, qty: l.qty, unit_minor: rupees(qf.prices[l.item_id] ?? "0") })) } }), "Quotation saved.").then(() => setQuoteFor(null))}>
        <Field id="qt-vendor" label="Vendor" required>{(a) => <select {...a} className="input" value={qf.vendor_id} onChange={(e) => setQf({ ...qf, vendor_id: e.target.value })}><option value="">Choose…</option>{(vendors.data ?? []).map((v) => <option key={v.id} value={v.id}>{v.name}</option>)}</select>}</Field>
        {quoteFor?.lines.map((l) => (
          <Field key={l.item_id} id={`qt-${l.item_id}`} label={`${l.qty} × ${l.name}: price each (₹)`}>{(a) => <input {...a} className="input" type="number" min={0} step="0.01" value={qf.prices[l.item_id] ?? ""} onChange={(e) => setQf({ ...qf, prices: { ...qf.prices, [l.item_id]: e.target.value } })} />}</Field>
        ))}
      </ConfirmDialog>
      <ConfirmDialog open={!!rejecting} title="Reject this purchase request?" confirmLabel="Reject" destructive onCancel={() => setRejecting(null)}
        onConfirm={() => rejecting && run(() => api(`/campus/procurement/requests/${rejecting.id}/reject`, { body: { reason } }), "Request rejected.").then(() => { setRejecting(null); setReason(""); })}>
        <Field id="pr-reason" label="Reason" required>{(a) => <input {...a} className="input" minLength={3} value={reason} onChange={(e) => setReason(e.target.value)} />}</Field>
      </ConfirmDialog>
    </>
  );
}

function Orders({ can }: { can: (p: string) => boolean }) {
  const list = useApi<PO[]>("/campus/procurement/orders");
  const [grn, setGrn] = useState<PO | null>(null);
  const [qty, setQty] = useState<Record<string, string>>({});
  const [bill, setBill] = useState<PO | null>(null);
  const [bf, setBf] = useState({ no: "", amount: "" });
  const [err, setErr] = useState<unknown>(null);
  const [msg, setMsg] = useState<string | null>(null);
  const run = async (fn: () => Promise<unknown>, done: string | ((r: unknown) => string)) => { setErr(null); setMsg(null); try { const r = await fn(); setMsg(typeof done === "string" ? done : done(r)); list.reload(); } catch (x) { setErr(x); } };
  return (
    <>
      {msg && <p role="status" className="card next-step">{msg}</p>}
      {err ? <ApiErrorView error={err} /> : null}
      {list.loading ? <LoadingState /> : list.error ? <ApiErrorView error={list.error} onRetry={list.reload} /> : !list.data?.length ? <EmptyState title="No purchase orders yet" /> : (
        <ul className="item-list">{list.data.map((o) => (
          <li key={o.id}>
            <div style={{ flex: 1, minWidth: 280 }}>
              <strong>{o.number}</strong> · {o.vendor} · {formatMinor(o.amount_minor)}
              <div className="meta">{o.lines.map((l) => `${l.name}: ${l.received ?? 0} of ${l.qty} received`).join(" · ")}</div>
              {o.bills.map((b) => (
                <div key={b.id} className="meta">Bill {b.bill_no} · {formatMinor(b.amount_minor)} · {b.match_status === "matched" ? "matches order and goods received" : "does not match: on hold"} · {humanize(b.status)}{b.recorded_by ? ` · recorded by ${b.recorded_by}` : ""}
                  {b.can_approve && <> <button type="button" className="btn btn-primary btn-sm" onClick={() => run(() => api(`/campus/procurement/bills/${b.id}/approve`, { body: {} }), `Bill ${b.bill_no} approved and sent to accounts for payment.`)}>Approve bill</button></>}
                </div>
              ))}
            </div>
            <StatusBadge status={o.status} />
            <div className="btn-row">
              {can("campus.procurement.receive") && ["issued", "received"].includes(o.status) && o.lines.some((l) => (l.received ?? 0) < l.qty) && <button type="button" className="btn btn-ghost btn-sm" onClick={() => { setQty({}); setGrn(o); }}>Goods received</button>}
              {can("campus.procurement.approve") && o.status === "received" && <button type="button" className="btn btn-ghost btn-sm" onClick={() => { setBf({ no: "", amount: "" }); setBill(o); }}>Record bill</button>}
            </div>
          </li>))}
        </ul>
      )}
      <ConfirmDialog open={!!grn} title={`Goods received for ${grn?.number ?? ""}`} confirmLabel="Save" onCancel={() => setGrn(null)}
        onConfirm={() => grn && run(() => api(`/campus/procurement/orders/${grn.id}/receipts`, { body: { lines: grn.lines.filter((l) => Number(qty[l.item_id] || 0) > 0).map((l) => ({ item_id: l.item_id, qty: Number(qty[l.item_id]) })) } }), "Goods received. Stock updated.").then(() => setGrn(null))}>
        {grn?.lines.map((l) => (
          <Field key={l.item_id} id={`gr-${l.item_id}`} label={`${l.name} (${l.qty - (l.received ?? 0)} still due)`}>{(a) => <input {...a} className="input" type="number" min={0} max={l.qty - (l.received ?? 0)} value={qty[l.item_id] ?? ""} onChange={(e) => setQty({ ...qty, [l.item_id]: e.target.value })} />}</Field>
        ))}
      </ConfirmDialog>
      <ConfirmDialog open={!!bill} title={`Supplier bill for ${bill?.number ?? ""}`} confirmLabel="Record bill" onCancel={() => setBill(null)}
        onConfirm={() => bill && run(() => api<{ match_status: string; expected_minor: number }>(`/campus/procurement/orders/${bill.id}/bills`, { body: { bill_no: bf.no, amount_minor: rupees(bf.amount) } }),
          (r) => { const x = r as { match_status: string; expected_minor: number }; return x.match_status === "matched" ? "Bill recorded and matches. A second person approves it." : `Bill does not match what was received (expected ${formatMinor(x.expected_minor)}). It is on hold.`; }).then(() => setBill(null))}>
        <Field id="bl-no" label="Bill number" required>{(a) => <input {...a} className="input" value={bf.no} onChange={(e) => setBf({ ...bf, no: e.target.value })} />}</Field>
        <Field id="bl-amt" label="Bill amount (₹)" required>{(a) => <input {...a} className="input" type="number" min={0} step="0.01" value={bf.amount} onChange={(e) => setBf({ ...bf, amount: e.target.value })} />}</Field>
      </ConfirmDialog>
    </>
  );
}

function Vendors({ canAdd }: { canAdd: boolean }) {
  const list = useApi<Vendor[]>("/campus/procurement/vendors");
  const [f, setF] = useState({ name: "", gstin: "", last4: "" });
  const [err, setErr] = useState<unknown>(null);
  async function add(e: React.FormEvent) {
    e.preventDefault(); setErr(null);
    try { await api("/campus/procurement/vendors", { body: { name: f.name, gstin: f.gstin || null, bank_account_last4: f.last4 || null } }); setF({ name: "", gstin: "", last4: "" }); list.reload(); } catch (x) { setErr(x); }
  }
  return (
    <>
      {canAdd && (
        <form className="filter-bar" onSubmit={add} aria-label="Add vendor">
          <label htmlFor="vd-name">Vendor</label><input id="vd-name" className="input" style={{ maxWidth: 260 }} required minLength={2} value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} />
          <label htmlFor="vd-gst">GSTIN</label><input id="vd-gst" className="input" style={{ maxWidth: 180 }} maxLength={20} value={f.gstin} onChange={(e) => setF({ ...f, gstin: e.target.value })} />
          <label htmlFor="vd-l4">Bank a/c last 4</label><input id="vd-l4" className="input" style={{ maxWidth: 90 }} pattern="\d{4}" value={f.last4} onChange={(e) => setF({ ...f, last4: e.target.value })} />
          <button type="submit" className="btn btn-primary btn-sm">Add vendor</button>
        </form>
      )}
      {err ? <ApiErrorView error={err} /> : null}
      {list.loading ? <LoadingState /> : list.error ? <ApiErrorView error={list.error} onRetry={list.reload} /> : !list.data?.length ? <EmptyState title="No vendors yet" /> : (
        <div className="table-wrap" tabIndex={0}><table className="data"><caption className="sr-only">Vendors</caption>
          <thead><tr><th scope="col">Vendor</th><th scope="col">GSTIN</th><th scope="col">Bank account</th><th scope="col">Status</th></tr></thead>
          <tbody>{list.data.map((v) => <tr key={v.id}><td>{v.name}</td><td>{v.gstin ?? "—"}</td><td>{v.bank_account_last4 ? `…${v.bank_account_last4}` : "—"}</td><td><StatusBadge status={v.status} /></td></tr>)}</tbody>
        </table></div>
      )}
    </>
  );
}

export default function Page() {
  return <ModuleGate slug="inventory"><Inventory /></ModuleGate>;
}
