"use client";

import { useState } from "react";
import { ModuleGate } from "@/components/app/ModuleGate";
import { StudentFinder } from "@/components/app/StudentFinder";
import { ConfirmDialog, PageHead, StatusBadge } from "@/design/components";
import { ApiErrorView, EmptyState, LoadingState } from "@/design/states";
import { api } from "@/lib/api";
import { formatMinor, humanize } from "@/lib/format";
import { useSession } from "@/lib/session";
import { useApi } from "@/lib/useApi";

type Item = { id: string; code: string; name: string; category: string; price_minor: number; stock_qty: number; allow_negative: boolean; allergens: string[] };
type Order = { id: string; at: string; total_minor: number; status: string; payment_mode: string; items: number };
type Day = { orders: Order[]; totals_minor: Record<string, number> };

function Counter() {
  const { caps } = useSession();
  const canSell = !!caps?.permissions.includes("campus.canteen.operate");
  const canCancel = !!caps?.permissions.includes("campus.canteen.administer");
  const menu = useApi<Item[]>("/campus/canteen/menu");
  const day = useApi<Day>("/campus/canteen/orders");
  const [cart, setCart] = useState<Record<string, number>>({});
  const [mode, setMode] = useState<"cash" | "institution_account">("cash");
  const [student, setStudent] = useState<string | null>(null);
  const [err, setErr] = useState<unknown>(null);
  const [msg, setMsg] = useState("");
  const [cancel, setCancel] = useState<Order | null>(null);
  const items = menu.data ?? [];
  const lines = Object.entries(cart).filter(([, q]) => q > 0);
  const total = lines.reduce((n, [id, q]) => n + (items.find((i) => i.id === id)?.price_minor ?? 0) * q, 0);
  const add = (i: Item, d: number) => setCart((c) => ({ ...c, [i.id]: Math.max(0, Math.min((c[i.id] ?? 0) + d, i.allow_negative ? 1000 : i.stock_qty)) }));
  async function sell() {
    setErr(null); setMsg("");
    try {
      const r = await api<{ total_minor: number; status: string }>("/campus/canteen/orders", { headers: { "Idempotency-Key": crypto.randomUUID() },
        body: { lines: lines.map(([item_id, qty]) => ({ item_id, qty })), payment_mode: mode, student_id: mode === "institution_account" ? student : null } });
      setMsg(mode === "cash" ? `Sold for ${formatMinor(r.total_minor)} cash.` : `${formatMinor(r.total_minor)} added to the student's fee account.`);
      setCart({}); menu.reload(); day.reload();
    } catch (x) { setErr(x); }
  }
  async function doCancel() {
    const o = cancel!; setCancel(null); setErr(null);
    try { await api(`/campus/canteen/orders/${o.id}/cancel`, { body: {} }); setMsg("Sale cancelled and stock returned."); menu.reload(); day.reload(); } catch (x) { setErr(x); }
  }
  return (
    <>
      <PageHead title="Canteen counter" crumbs={[{ href: "/app", label: "Home" }, { label: "Canteen counter" }]}>
        <p className="muted">Sell canteen, uniform and stationery items. Stock falls as you sell. Account sales go to the student&apos;s fee account; allergens are shown on each item.</p>
      </PageHead>
      {msg && <p role="status" className="card next-step">{msg}</p>}
      {err ? <ApiErrorView error={err} /> : null}
      <div className="grid-2">
        <section className="card" aria-labelledby="cn-menu">
          <h2 id="cn-menu" className="h3">Items</h2>
          {menu.loading ? <LoadingState /> : menu.error ? <ApiErrorView error={menu.error} onRetry={menu.reload} /> : !items.length ? <EmptyState title="No saleable items">Add canteen, uniform or stationery items with a selling price under Inventory.</EmptyState> : (
            <ul className="item-list">{items.map((i) => (
              <li key={i.id}>
                <strong>{i.name}</strong> <span className="meta">{formatMinor(i.price_minor)} · {i.stock_qty} in stock · {humanize(i.category)}</span>
                {i.allergens.length > 0 && <div><span className="badge badge-warn">Contains {i.allergens.join(", ")}</span></div>}
                {canSell && <div className="btn-row">
                  <button type="button" className="btn btn-ghost btn-sm" aria-label={`One less ${i.name}`} disabled={!cart[i.id]} onClick={() => add(i, -1)}>−</button>
                  <span aria-live="polite" style={{ minWidth: 24, textAlign: "center" }}>{cart[i.id] ?? 0}</span>
                  <button type="button" className="btn btn-ghost btn-sm" aria-label={`One more ${i.name}`} disabled={!i.allow_negative && (cart[i.id] ?? 0) >= i.stock_qty} onClick={() => add(i, 1)}>+</button>
                </div>}
              </li>))}
            </ul>
          )}
        </section>
        <div className="stack">
          {canSell && (
            <section className="card stack" aria-labelledby="cn-bill">
              <h2 id="cn-bill" className="h3">Bill</h2>
              {!lines.length ? <p className="meta">Add items with +.</p> : (
                <ul className="item-list">{lines.map(([id, q]) => { const i = items.find((x) => x.id === id)!; return <li key={id}>{q} × {i.name} <span className="meta">{formatMinor(i.price_minor * q)}</span></li>; })}</ul>
              )}
              <p><strong>Total {formatMinor(total)}</strong></p>
              <fieldset className="btn-row"><legend className="sr-only">Payment</legend>
                <label className="check"><input type="radio" name="cn-mode" checked={mode === "cash"} onChange={() => setMode("cash")} /> Cash</label>
                <label className="check"><input type="radio" name="cn-mode" checked={mode === "institution_account"} onChange={() => setMode("institution_account")} /> Student account</label>
              </fieldset>
              {mode === "institution_account" && <StudentFinder selected={student} onPick={setStudent} />}
              <div className="btn-row"><button type="button" className="btn btn-primary" disabled={!lines.length || (mode === "institution_account" && !student)} onClick={sell}>Complete sale</button></div>
            </section>
          )}
          <section className="card" aria-labelledby="cn-day">
            <h2 id="cn-day" className="h3">Today&apos;s sales</h2>
            {day.loading ? <LoadingState /> : day.error ? <ApiErrorView error={day.error} onRetry={day.reload} /> : (
              <>
                <p className="meta">{Object.entries(day.data!.totals_minor).map(([m, v]) => `${humanize(m)} ${formatMinor(v)}`).join(" · ") || "No sales yet today."}</p>
                {day.data!.orders.length > 0 && (
                  <div className="table-wrap" tabIndex={0}><table className="data"><caption className="sr-only">Today&apos;s sales</caption>
                    <thead><tr><th scope="col">Time</th><th scope="col" className="num">Items</th><th scope="col" className="num">Total</th><th scope="col">Paid by</th><th scope="col">Status</th>{canCancel && <th scope="col"><span className="sr-only">Action</span></th>}</tr></thead>
                    <tbody>{day.data!.orders.map((o) => <tr key={o.id}><td>{new Date(o.at).toLocaleTimeString("en-IN", { hour: "numeric", minute: "2-digit" })}</td><td className="num">{o.items}</td><td className="num">{formatMinor(o.total_minor)}</td><td>{humanize(o.payment_mode)}</td><td><StatusBadge status={o.status} /></td>
                      {canCancel && <td>{o.status !== "cancelled" && <button type="button" className="btn btn-ghost btn-sm" onClick={() => setCancel(o)}>Cancel</button>}</td>}</tr>)}</tbody>
                  </table></div>
                )}
              </>
            )}
          </section>
        </div>
      </div>
      <ConfirmDialog open={!!cancel} title="Cancel this sale?" destructive confirmLabel="Cancel sale" onCancel={() => setCancel(null)} onConfirm={doCancel}
        body={<p>The items go back into stock. Refund any cash by hand; account charges are reversed by the accounts office.</p>} />
    </>
  );
}

export default function Page() {
  return <ModuleGate slug="canteen"><Counter /></ModuleGate>;
}
