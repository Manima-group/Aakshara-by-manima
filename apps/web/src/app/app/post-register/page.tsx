"use client";

import { type FormEvent, useState } from "react";
import { ModuleGate } from "@/components/app/ModuleGate";
import { Field, PageHead, StatusBadge } from "@/design/components";
import { ApiErrorView, EmptyState, LoadingState } from "@/design/states";
import { api } from "@/lib/api";
import { formatDateTime, humanize } from "@/lib/format";
import { useSession } from "@/lib/session";
import { useApi } from "@/lib/useApi";

type Entry = { id: string; ref_no: string; direction: string; kind: string; party: string; addressee: string | null; carrier: string | null; tracking_no: string | null;
  note: string | null; status: string; handed_to: string | null; handed_at: string | null; logged_at: string };

function PostRegister() {
  const { caps } = useSession();
  const canOperate = !!caps?.permissions.includes("campus.postal.operate");
  const [direction, setDirection] = useState("");
  const [q, setQ] = useState("");
  const [term, setTerm] = useState("");
  const list = useApi<Entry[]>(`/campus/postal?${new URLSearchParams({ ...(direction ? { direction } : {}), ...(term ? { q: term } : {}) })}`);
  const [f, setF] = useState({ direction: "inward", kind: "courier", party: "", addressee: "", carrier: "", tracking_no: "", note: "" });
  const [hand, setHand] = useState<Record<string, string>>({});
  const [err, setErr] = useState<unknown>(null);
  const [msg, setMsg] = useState("");
  async function log(e: FormEvent) {
    e.preventDefault(); setErr(null); setMsg("");
    try {
      const r = await api<Entry>("/campus/postal", { body: { ...f, addressee: f.addressee || null, carrier: f.carrier || null, tracking_no: f.tracking_no || null, note: f.note || null } });
      setMsg(`Logged as ${r.ref_no}. Write this number on the item.`); setF({ ...f, party: "", addressee: "", tracking_no: "", note: "" }); list.reload();
    } catch (x) { setErr(x); }
  }
  async function act(e: Entry, path: string, body: unknown) {
    setErr(null);
    try { await api(`/campus/postal/${e.id}/${path}`, { body }); list.reload(); } catch (x) { setErr(x); }
  }
  const set = (k: keyof typeof f) => (e: { target: { value: string } }) => setF({ ...f, [k]: e.target.value });
  return (
    <>
      <PageHead title="Post and courier register" crumbs={[{ href: "/app", label: "Home" }, { label: "Post register" }]}>
        <p className="muted">Log every letter, parcel and courier that comes in or goes out, then record who collected it.</p>
      </PageHead>
      <div className="grid-2">
        {canOperate && (
          <form className="card stack" aria-labelledby="po-new" onSubmit={log}>
            <h2 id="po-new" className="h3">Log an item</h2>
            <div className="form-grid">
              <Field id="po-dir" label="Direction" required>{(a) => <select {...a} className="select" value={f.direction} onChange={set("direction")}><option value="inward">Received</option><option value="outward">Sent</option></select>}</Field>
              <Field id="po-kind" label="Type" required>{(a) => <select {...a} className="select" value={f.kind} onChange={set("kind")}>{["letter", "parcel", "courier", "legal", "cheque"].map((k) => <option key={k} value={k}>{humanize(k)}</option>)}</select>}</Field>
              <Field id="po-party" label={f.direction === "inward" ? "From" : "To"} required>{(a) => <input {...a} className="input" value={f.party} onChange={set("party")} />}</Field>
              <Field id="po-add" label={f.direction === "inward" ? "For (person or office)" : "Sent by (person or office)"}>{(a) => <input {...a} className="input" value={f.addressee} onChange={set("addressee")} />}</Field>
              <Field id="po-car" label="Carrier">{(a) => <input {...a} className="input" value={f.carrier} onChange={set("carrier")} placeholder="India Post, DTDC, by hand…" />}</Field>
              <Field id="po-trk" label="Tracking number">{(a) => <input {...a} className="input" value={f.tracking_no} onChange={set("tracking_no")} />}</Field>
            </div>
            <Field id="po-note" label="Note">{(a) => <input {...a} className="input" value={f.note} onChange={set("note")} />}</Field>
            {err ? <ApiErrorView error={err} /> : null}
            {msg && <p role="status" className="next-step">{msg}</p>}
            <div className="btn-row"><button type="submit" className="btn btn-primary" disabled={f.party.trim().length < 2}>Log item</button></div>
          </form>
        )}
        <section className="card stack" aria-labelledby="po-list">
          <h2 id="po-list" className="h3">Register</h2>
          <form className="filter-bar" role="search" onSubmit={(e) => { e.preventDefault(); setTerm(q.trim()); }}>
            <label htmlFor="po-f">Show</label>
            <select id="po-f" className="select" value={direction} onChange={(e) => setDirection(e.target.value)}><option value="">All</option><option value="inward">Received</option><option value="outward">Sent</option></select>
            <label htmlFor="po-q">Find</label>
            <input id="po-q" className="input" style={{ maxWidth: 220 }} value={q} onChange={(e) => setQ(e.target.value)} placeholder="Number, name or tracking" />
            <button type="submit" className="btn btn-primary btn-sm">Search</button>
          </form>
          {list.loading ? <LoadingState /> : list.error ? <ApiErrorView error={list.error} onRetry={list.reload} /> : !list.data?.length ? <EmptyState title="Nothing logged yet" /> : (
            <ul className="item-list">{list.data.map((e) => (
              <li key={e.id}><div style={{ flex: "1 1 100%" }} className="stack">
                <div><strong>{e.ref_no}</strong> <StatusBadge status={e.status} /> <span className="meta">· {humanize(e.kind)} · {formatDateTime(e.logged_at)}</span></div>
                <div>{e.direction === "inward" ? "From" : "To"} {e.party}{e.addressee ? <span className="meta"> · {e.direction === "inward" ? "for" : "by"} {e.addressee}</span> : null}</div>
                {(e.carrier || e.tracking_no) && <div className="meta">{[e.carrier, e.tracking_no].filter(Boolean).join(" · ")}</div>}
                {e.handed_to && <div className="meta">Collected by {e.handed_to}{e.handed_at ? ` on ${formatDateTime(e.handed_at)}` : ""}</div>}
                {canOperate && e.direction === "inward" && e.status === "received" && (
                  <form className="filter-bar" onSubmit={(ev) => { ev.preventDefault(); act(e, "hand-over", { handed_to: hand[e.id] ?? "" }); }}>
                    <label htmlFor={`ho-${e.id}`}>Collected by</label>
                    <input id={`ho-${e.id}`} className="input" style={{ maxWidth: 220 }} value={hand[e.id] ?? ""} onChange={(ev) => setHand({ ...hand, [e.id]: ev.target.value })} />
                    <button type="submit" className="btn btn-ghost btn-sm" disabled={(hand[e.id] ?? "").trim().length < 2}>Hand over</button>
                    <button type="button" className="btn btn-ghost btn-sm" onClick={() => act(e, "returned", {})}>Return to sender</button>
                  </form>
                )}
              </div></li>))}
            </ul>
          )}
        </section>
      </div>
    </>
  );
}

export default function Page() {
  return <ModuleGate slug="post-register"><PostRegister /></ModuleGate>;
}
