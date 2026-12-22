"use client";

import { useState } from "react";
import { ModuleGate } from "@/components/app/ModuleGate";
import { Field, PageHead, StatusBadge } from "@/design/components";
import { ApiErrorView, EmptyState, LoadingState } from "@/design/states";
import { api } from "@/lib/api";
import { formatDateTime, humanize } from "@/lib/format";
import { useSession } from "@/lib/session";
import { useApi } from "@/lib/useApi";

type Ticket = { id: string; category: string; subject: string; status: string; priority: string; sensitive: boolean; assigned_to: string | null; sla_due_at: string; escalated: boolean; redacted: boolean; created_at: string; raised_by_me: boolean; assigned_to_me: boolean };
type Detail = Ticket & { raised_by: string | null; assignee: string | null; messages: { body: string; internal: boolean; at: string; author: string | null; mine: boolean }[] };
type Assignee = { user_id: string; name: string };

const PRIORITY: Record<string, string> = { p1: "Urgent (4 hours)", p2: "High (1 day)", p3: "Normal (3 days)" };
const CATEGORIES = ["fees", "academics", "transport", "it_support", "facilities", "general", "safeguarding", "health", "counselling", "harassment"];
const catLabel = (c: string) => (c === "it_support" ? "IT support" : humanize(c));
const OPEN = new Set(["open", "assigned", "reopened"]);

function Helpdesk() {
  const { caps } = useSession();
  const can = (p: string) => !!caps?.permissions.includes(p);
  const staff = can("connect.ticket.update");
  const admin = can("connect.ticket.administer");
  const list = useApi<{ items: Ticket[] }>("/connect/tickets");
  const [filter, setFilter] = useState(staff ? "open" : "mine");
  const [sel, setSel] = useState<string | null>(null);
  const [newOpen, setNewOpen] = useState(false);
  const [msg, setMsg] = useState<string | null>(null);
  const [err, setErr] = useState<unknown>(null);
  const [now] = useState(() => Date.now());
  async function escalate() {
    setErr(null);
    try { const r = await api<{ escalated: number }>("/connect/tickets/escalations/run", { body: {} }); setMsg(r.escalated ? `${r.escalated} overdue ticket${r.escalated === 1 ? "" : "s"} flagged.` : "No tickets are past their due time."); list.reload(); } catch (x) { setErr(x); }
  }
  const items = (list.data?.items ?? []).filter((t) =>
    filter === "mine" ? t.raised_by_me : filter === "assigned" ? t.assigned_to_me : filter === "open" ? OPEN.has(t.status) : true);
  const overdue = (t: Ticket) => OPEN.has(t.status) && new Date(t.sla_due_at).getTime() < now;
  return (
    <>
      <PageHead title="Helpdesk" crumbs={[{ href: "/app", label: "Home" }, { label: "Helpdesk" }]}
        actions={can("connect.ticket.create") ? <button type="button" className="btn btn-primary btn-sm" onClick={() => { setNewOpen(true); setSel(null); }}>Raise a request</button> : undefined}>
        <p className="muted">Raise a question or problem and follow the replies in one place. Each request has a due time set by its priority. Safeguarding, health and counselling requests are kept private: only the person who raised it and the person handling it can read them.</p>
      </PageHead>
      {msg && <p role="status" className="card next-step">{msg}</p>}
      {err ? <ApiErrorView error={err} /> : null}
      {newOpen && <NewTicket onDone={(t) => { setNewOpen(false); setMsg(`Request raised. It is due for a first answer by ${formatDateTime(t.sla_due_at)}.`); setFilter("mine"); setSel(t.id); list.reload(); }} onCancel={() => setNewOpen(false)} />}
      <div className="card stack">
        <div className="filter-bar">
          <label htmlFor="hd-f">Show</label>
          <select id="hd-f" className="input" style={{ maxWidth: 220 }} value={filter} onChange={(e) => setFilter(e.target.value)}>
            {staff && <option value="open">All open requests</option>}
            {staff && <option value="assigned">Assigned to me</option>}
            <option value="mine">Raised by me</option>
            <option value="all">Everything I can see</option>
          </select>
          {admin && <button type="button" className="btn btn-ghost btn-sm" onClick={escalate}>Flag overdue requests</button>}
        </div>
        {list.loading ? <LoadingState /> : list.error ? <ApiErrorView error={list.error} onRetry={list.reload} /> : !items.length ? (
          <EmptyState title="No requests here" />
        ) : (
          <div className="table-wrap" tabIndex={0}><table className="data"><caption className="sr-only">Helpdesk requests</caption>
            <thead><tr><th scope="col">Request</th><th scope="col">Category</th><th scope="col">Priority</th><th scope="col">Due</th><th scope="col">Status</th></tr></thead>
            <tbody>{items.map((t) => (
              <tr key={t.id} className={overdue(t) || t.escalated ? "row-warn" : undefined}>
                <td>{t.redacted ? <span>🔒 {t.subject}</span> : <button type="button" className="linklike" aria-expanded={sel === t.id} onClick={() => setSel(sel === t.id ? null : t.id)}>{t.sensitive ? "🔒 " : ""}{t.subject}</button>}
                  <div className="meta">Opened {formatDateTime(t.created_at)}{t.raised_by_me ? " by you" : ""}{t.assigned_to_me ? " · assigned to you" : ""}</div></td>
                <td>{catLabel(t.category)}</td>
                <td>{PRIORITY[t.priority] ?? t.priority}</td>
                <td>{formatDateTime(t.sla_due_at)}{overdue(t) ? <span className="meta"> · overdue</span> : null}{t.escalated ? <span className="meta"> · escalated</span> : null}</td>
                <td><StatusBadge status={t.status} /></td>
              </tr>))}
            </tbody></table></div>
        )}
        {admin && (list.data?.items ?? []).some((t) => t.redacted) && (
          <p className="meta">🔒 Private requests show no details to you. Assign them to the right person from the list below.</p>
        )}
      </div>
      {admin && <RedactedRouting items={(list.data?.items ?? []).filter((t) => t.redacted && OPEN.has(t.status))} onChange={list.reload} />}
      {sel && <TicketDetail id={sel} staff={staff} admin={admin} onChange={list.reload} />}
    </>
  );
}

function NewTicket({ onDone, onCancel }: { onDone: (t: Ticket) => void; onCancel: () => void }) {
  const [f, setF] = useState({ category: "general", subject: "", body: "", priority: "p3" });
  const [err, setErr] = useState<unknown>(null);
  async function submit(e: React.FormEvent) {
    e.preventDefault(); setErr(null);
    try { onDone(await api<Ticket>("/connect/tickets", { body: f })); } catch (x) { setErr(x); }
  }
  const sensitive = ["safeguarding", "health", "counselling", "harassment"].includes(f.category);
  return (
    <form className="card stack" onSubmit={submit} aria-labelledby="nt-h">
      <h2 id="nt-h" style={{ fontSize: 16 }}>Raise a request</h2>
      <div className="grid-2">
        <Field id="nt-cat" label="About">{(a) => (
          <select {...a} className="input" value={f.category} onChange={(e) => setF({ ...f, category: e.target.value })}>
            {CATEGORIES.map((c) => <option key={c} value={c}>{catLabel(c)}</option>)}
          </select>)}</Field>
        <Field id="nt-pri" label="How urgent">{(a) => (
          <select {...a} className="input" value={f.priority} onChange={(e) => setF({ ...f, priority: e.target.value })}>
            {Object.entries(PRIORITY).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
          </select>)}</Field>
      </div>
      {sensitive && <p className="meta">🔒 This will be a private request.</p>}
      <Field id="nt-subj" label="Short summary" required>{(a) => <input {...a} className="input" maxLength={200} value={f.subject} onChange={(e) => setF({ ...f, subject: e.target.value })} />}</Field>
      <Field id="nt-body" label="Details" required>{(a) => <textarea {...a} className="input" rows={4} maxLength={5000} value={f.body} onChange={(e) => setF({ ...f, body: e.target.value })} />}</Field>
      {err ? <ApiErrorView error={err} /> : null}
      <div className="btn-row"><button type="submit" className="btn btn-primary btn-sm">Send request</button><button type="button" className="btn btn-ghost btn-sm" onClick={onCancel}>Cancel</button></div>
    </form>
  );
}

function AssignControl({ id, current, onAssigned }: { id: string; current: string | null; onAssigned: () => void }) {
  const people = useApi<Assignee[]>("/connect/ticket-assignees");
  const [who, setWho] = useState(current ?? "");
  const [err, setErr] = useState<unknown>(null);
  async function assign() {
    setErr(null);
    try { await api(`/connect/tickets/${id}/assign`, { body: { user_id: who } }); onAssigned(); } catch (x) { setErr(x); }
  }
  return (
    <div className="filter-bar">
      <label htmlFor={`as-${id}`}>Assign to</label>
      <select id={`as-${id}`} className="input" style={{ maxWidth: 240 }} value={who} onChange={(e) => setWho(e.target.value)}>
        <option value="">Choose…</option>
        {(people.data ?? []).map((p) => <option key={p.user_id} value={p.user_id}>{p.name}</option>)}
      </select>
      <button type="button" className="btn btn-ghost btn-sm" disabled={!who || who === current} onClick={assign}>Assign</button>
      {err ? <ApiErrorView error={err} /> : null}
    </div>
  );
}

function RedactedRouting({ items, onChange }: { items: Ticket[]; onChange: () => void }) {
  if (!items.length) return null;
  return (
    <section className="card stack" aria-labelledby="rr-h">
      <h2 id="rr-h" style={{ fontSize: 16 }}>Private requests to route</h2>
      <ul className="item-list">{items.map((t) => (
        <li key={t.id}><div style={{ flex: 1 }}>🔒 {catLabel(t.category)} · {PRIORITY[t.priority]} · due {formatDateTime(t.sla_due_at)}</div>
          <AssignControl id={t.id} current={t.assigned_to} onAssigned={onChange} /></li>))}
      </ul>
    </section>
  );
}

function TicketDetail({ id, staff, admin, onChange }: { id: string; staff: boolean; admin: boolean; onChange: () => void }) {
  const d = useApi<Detail>(`/connect/tickets/${id}`);
  const [reply, setReply] = useState("");
  const [internal, setInternal] = useState(false);
  const [err, setErr] = useState<unknown>(null);
  const reload = () => { d.reload(); onChange(); };
  async function send(e: React.FormEvent) {
    e.preventDefault(); setErr(null);
    try { await api(`/connect/tickets/${id}/messages`, { body: { body: reply, internal } }); setReply(""); setInternal(false); reload(); } catch (x) { setErr(x); }
  }
  async function status(s: string) {
    setErr(null);
    try { await api(`/connect/tickets/${id}/status`, { body: { status: s } }); reload(); } catch (x) { setErr(x); }
  }
  if (d.loading || !d.data) return d.error ? <ApiErrorView error={d.error} onRetry={d.reload} /> : <LoadingState />;
  const t = d.data;
  return (
    <section className="card stack" aria-labelledby="td-h">
      <div className="filter-bar">
        <h2 id="td-h" style={{ fontSize: 18, margin: 0, flex: 1 }}>{t.sensitive ? "🔒 " : ""}{t.subject}</h2>
        <StatusBadge status={t.status} />
      </div>
      <p className="meta">{catLabel(t.category)} · {PRIORITY[t.priority]} · raised by {t.raised_by_me ? "you" : t.raised_by ?? "—"} · {t.assignee ? `handled by ${t.assignee}` : "not assigned yet"}</p>
      {admin && <AssignControl id={t.id} current={t.assigned_to} onAssigned={reload} />}
      <ol className="stack" style={{ listStyle: "none", padding: 0 }} aria-label="Conversation">
        {t.messages.map((m, i) => (
          <li key={i} className={`card ${m.internal ? "next-step" : ""}`} style={{ marginLeft: m.mine ? 32 : 0, marginRight: m.mine ? 0 : 32 }}>
            <div className="meta">{m.mine ? "You" : m.author ?? "—"} · {formatDateTime(m.at)}{m.internal ? " · staff-only note" : ""}</div>
            <p style={{ whiteSpace: "pre-wrap", margin: "4px 0 0" }}>{m.body}</p>
          </li>
        ))}
      </ol>
      {t.status !== "closed" && (
        <form className="stack" onSubmit={send}>
          <Field id="td-reply" label="Reply" required>{(a) => <textarea {...a} className="input" rows={3} maxLength={5000} value={reply} onChange={(e) => setReply(e.target.value)} />}</Field>
          {staff && <label className="radio-row"><input type="checkbox" checked={internal} onChange={(e) => setInternal(e.target.checked)} /> Staff-only note (the person who raised it will not see this)</label>}
          <div className="btn-row">
            <button type="submit" className="btn btn-primary btn-sm">Send reply</button>
            {staff && t.status !== "resolved" && <button type="button" className="btn btn-ghost btn-sm" onClick={() => status("resolved")}>Mark resolved</button>}
            {(staff || t.raised_by_me) && <button type="button" className="btn btn-ghost btn-sm" onClick={() => status("closed")}>Close</button>}
          </div>
        </form>
      )}
      {t.status === "closed" && staff && <div><button type="button" className="btn btn-ghost btn-sm" onClick={() => status("open")}>Reopen</button></div>}
      {err ? <ApiErrorView error={err} /> : null}
    </section>
  );
}

export default function Page() {
  return <ModuleGate slug="helpdesk"><Helpdesk /></ModuleGate>;
}
