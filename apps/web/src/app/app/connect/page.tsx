"use client";

import { useMemo, useState } from "react";
import { ModuleGate } from "@/components/app/ModuleGate";
import { ConfirmDialog, Field, PageHead, StatusBadge, Tabs } from "@/design/components";
import { ApiErrorView, EmptyState, LoadingState } from "@/design/states";
import { api } from "@/lib/api";
import { formatDateTime, humanize } from "@/lib/format";
import { useSession } from "@/lib/session";
import { useApi } from "@/lib/useApi";

type Notice = { id: string; title: string; body: string; audience: string; emergency: boolean; publish_at: string; expires_at: string | null };
type Template = { id: string; key: string; channel: string; language: string; version_no: number; status: string; purpose: string; subject: string | null; body: string };
type Bulk = { id: string; template_key: string; channel: string; audience: string; purpose: string | null; status: string; preview: { recipients: number; sample: string; sandbox?: boolean }; reason: string | null; requested_by: string | null; requested_by_me: boolean; created_at: string };
type Delivery = { id: string; event: string; recipient_type: string; recipient: string | null; channel: string; template_key: string; status: string; suppressed_reason: string | null; attempts: number; sandbox: boolean; bulk_id: string | null };
type Year = { id: string; status: string };
type Sec = { id: string; name: string; enrolled: number };

const CHANNEL_LABEL: Record<string, string> = { inapp: "In-app", email: "Email", sms: "SMS", whatsapp: "WhatsApp", push: "Push" };
const AUDIENCE_LABEL: Record<string, string> = { all: "Everyone", staff: "Staff", guardians: "Parents and guardians", students: "Students" };

function Connect() {
  const { caps } = useSession();
  const can = (p: string) => !!caps?.permissions.includes(p);
  const tabs = [
    { id: "notices", label: "Notices" },
    ...(can("connect.message.send") || can("connect.message.approve_bulk") ? [{ id: "bulk", label: "Bulk messages" }] : []),
    ...(can("connect.message.read") ? [{ id: "log", label: "Delivery log" }] : []),
    ...(can("connect.template.read") ? [{ id: "templates", label: "Message wording" }] : []),
  ];
  const [tab, setTab] = useState("notices");
  return (
    <>
      <PageHead title="Notices & messages" crumbs={[{ href: "/app", label: "Home" }, { label: "Notices & messages" }]}>
        <p className="muted">Publish notices to the notice board and send messages to parents. A message to many families is previewed first and goes out only after a second person approves it. Messaging runs in sandbox mode: nothing reaches a real phone or inbox until Manima switches on a live provider.</p>
      </PageHead>
      <Tabs tabs={tabs} active={tab} onChange={setTab} label="Notices and messages sections" />
      <div role="tabpanel" id={`panel-${tab}`} aria-labelledby={`tab-${tab}`} className="card">
        {tab === "notices" && <Notices canPublish={can("connect.notice.publish")} />}
        {tab === "bulk" && <BulkMessages canSend={can("connect.message.send")} canApprove={can("connect.message.approve_bulk")} canList={can("connect.message.read")} />}
        {tab === "log" && <DeliveryLog />}
        {tab === "templates" && <Templates canEdit={can("connect.template.administer")} />}
      </div>
    </>
  );
}

function noticeState(n: Notice, now: number): string {
  if (new Date(n.publish_at).getTime() > now) return "scheduled";
  if (n.expires_at && new Date(n.expires_at).getTime() <= now) return "expired";
  return "published";
}

function Notices({ canPublish }: { canPublish: boolean }) {
  const list = useApi<{ items: Notice[] }>(`/connect/notices${canPublish ? "?include_all=true" : ""}`);
  const [open, setOpen] = useState<string | null>(null);
  const [form, setForm] = useState({ title: "", body: "", audience: "all", expires: "", emergency: false });
  const [showForm, setShowForm] = useState(false);
  const [now] = useState(() => Date.now());
  const [err, setErr] = useState<unknown>(null);
  const [done, setDone] = useState<string | null>(null);
  async function publish(e: React.FormEvent) {
    e.preventDefault(); setErr(null); setDone(null);
    try {
      const n = await api<Notice>("/connect/notices", { body: { title: form.title, body: form.body, audience: form.audience, emergency: form.emergency, expires_at: form.expires ? new Date(`${form.expires}T23:59:00+05:30`).toISOString() : null } });
      setDone(`“${n.title}” is on the notice board.`); setForm({ title: "", body: "", audience: "all", expires: "", emergency: false }); setShowForm(false); list.reload();
    } catch (x) { setErr(x); }
  }
  return (
    <div className="stack">
      {canPublish && !showForm && <div><button type="button" className="btn btn-primary btn-sm" onClick={() => setShowForm(true)}>New notice</button></div>}
      {done && <p role="status" className="card next-step">{done}</p>}
      {showForm && (
        <form className="card stack" onSubmit={publish} aria-labelledby="nn-h">
          <h2 id="nn-h" style={{ fontSize: 16 }}>New notice</h2>
          <Field id="nn-title" label="Title" required>{(a) => <input {...a} className="input" maxLength={200} value={form.title} onChange={(e) => setForm({ ...form, title: e.target.value })} />}</Field>
          <Field id="nn-body" label="Notice text" required>{(a) => <textarea {...a} className="input" rows={5} maxLength={20000} value={form.body} onChange={(e) => setForm({ ...form, body: e.target.value })} />}</Field>
          <div className="grid-2">
            <Field id="nn-aud" label="Who should see it">{(a) => (
              <select {...a} className="input" value={form.audience} onChange={(e) => setForm({ ...form, audience: e.target.value })}>
                {Object.entries(AUDIENCE_LABEL).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
              </select>)}</Field>
            <Field id="nn-exp" label="Take down after" hint="Leave empty to keep it up until removed.">{(a) => <input {...a} type="date" className="input" value={form.expires} onChange={(e) => setForm({ ...form, expires: e.target.value })} />}</Field>
          </div>
          <label className="radio-row"><input type="checkbox" checked={form.emergency} onChange={(e) => setForm({ ...form, emergency: e.target.checked })} /> Emergency notice (pinned to the top for everyone it reaches)</label>
          {err ? <ApiErrorView error={err} /> : null}
          <div className="btn-row"><button type="submit" className="btn btn-primary btn-sm">Publish now</button><button type="button" className="btn btn-ghost btn-sm" onClick={() => setShowForm(false)}>Cancel</button></div>
        </form>
      )}
      {list.loading ? <LoadingState /> : list.error ? <ApiErrorView error={list.error} onRetry={list.reload} /> : !list.data?.items.length ? (
        <EmptyState title="No notices on the board" />
      ) : (
        <ul className="item-list">
          {list.data.items.map((n) => (
            <li key={n.id} className={n.emergency ? "row-warn" : undefined}>
              <div style={{ flex: 1 }}>
                <button type="button" className="linklike" aria-expanded={open === n.id} onClick={() => setOpen(open === n.id ? null : n.id)}>
                  {n.emergency ? "⚠ " : ""}{n.title}
                </button>
                <div className="meta">{AUDIENCE_LABEL[n.audience] ?? humanize(n.audience)} · from {formatDateTime(n.publish_at)}{n.expires_at ? ` until ${formatDateTime(n.expires_at)}` : ""}</div>
                {open === n.id && <div className="notice-body" style={{ marginTop: 8 }} dangerouslySetInnerHTML={{ __html: n.body }} />}
              </div>
              {canPublish && <StatusBadge status={noticeState(n, now)} />}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

function placeholders(body: string): string[] {
  return Array.from(new Set(Array.from(body.matchAll(/\{\{\s*([a-zA-Z0-9_]+)\s*\}\}/g)).map((m) => m[1])));
}

function BulkMessages({ canSend, canApprove, canList }: { canSend: boolean; canApprove: boolean; canList: boolean }) {
  const [view, setView] = useState<"queue" | "history">("queue");
  const queue = useApi<{ items: Bulk[] }>(canList ? `/connect/bulk?status=${view === "queue" ? "pending_approval" : ""}` : null);
  const [rejecting, setRejecting] = useState<Bulk | null>(null);
  const [reason, setReason] = useState("");
  const [err, setErr] = useState<unknown>(null);
  const [msg, setMsg] = useState<string | null>(null);
  async function approve(b: Bulk) {
    setErr(null); setMsg(null);
    try {
      const r = await api<{ counts: Record<string, number> }>(`/connect/bulk/${b.id}/approve`, { body: {} });
      setMsg(`Sent. ${Object.entries(r.counts).map(([k, v]) => `${v} ${humanize(k).toLowerCase()}`).join(", ") || "No recipients"}.`); queue.reload();
    } catch (x) { setErr(x); }
  }
  async function reject() {
    if (!rejecting) return;
    setErr(null);
    try { await api(`/connect/bulk/${rejecting.id}/reject`, { body: { reason } }); setRejecting(null); setReason(""); setMsg("Rejected. The sender can see your reason."); queue.reload(); } catch (x) { setErr(x); }
  }
  return (
    <div className="stack">
      {canSend && <Compose onQueued={() => { setView("queue"); queue.reload(); }} />}
      {canList && (
        <section aria-labelledby="bq-h" className="stack">
          <div className="filter-bar">
            <h2 id="bq-h" style={{ fontSize: 16, margin: 0 }}>{view === "queue" ? "Waiting for approval" : "All bulk messages"}</h2>
            <button type="button" className="btn btn-ghost btn-sm" onClick={() => setView(view === "queue" ? "history" : "queue")}>{view === "queue" ? "Show all" : "Show waiting only"}</button>
          </div>
          {msg && <p role="status" className="card next-step">{msg}</p>}
          {err ? <ApiErrorView error={err} /> : null}
          {queue.loading || !queue.data ? (queue.error ? <ApiErrorView error={queue.error} onRetry={queue.reload} /> : <LoadingState />) : !queue.data.items.length ? (
            <EmptyState title={view === "queue" ? "Nothing waiting for approval" : "No bulk messages yet"} />
          ) : (
            <ul className="item-list">
              {queue.data.items.map((b) => (
                <li key={b.id}>
                  <div style={{ flex: 1 }}>
                    <strong>{humanize(b.template_key)}</strong> · {CHANNEL_LABEL[b.channel] ?? b.channel} · {b.audience} ({b.preview.recipients} {b.preview.recipients === 1 ? "family" : "families"})
                    <div className="meta">Asked by {b.requested_by_me ? "you" : b.requested_by ?? "—"} · {formatDateTime(b.created_at)}{b.purpose ? ` · ${humanize(b.purpose)}` : ""}</div>
                    <blockquote className="meta" style={{ margin: "6px 0 0" }}>{b.preview.sample}</blockquote>
                    {b.reason && <div className="meta">Reason: {b.reason}</div>}
                  </div>
                  <div className="btn-row">
                    <StatusBadge status={b.status} />
                    {b.status === "pending_approval" && canApprove && !b.requested_by_me && (
                      <>
                        <button type="button" className="btn btn-primary btn-sm" onClick={() => approve(b)}>Approve and send</button>
                        <button type="button" className="btn btn-ghost btn-sm" onClick={() => setRejecting(b)}>Reject</button>
                      </>
                    )}
                    {b.status === "pending_approval" && b.requested_by_me && <span className="meta">Another person must approve</span>}
                  </div>
                </li>
              ))}
            </ul>
          )}
        </section>
      )}
      <ConfirmDialog open={!!rejecting} title="Reject this bulk message?" confirmLabel="Reject" destructive onConfirm={reject} onCancel={() => setRejecting(null)}>
        <Field id="bq-reason" label="Reason for the sender">{(a) => <textarea {...a} className="input" rows={3} value={reason} onChange={(e) => setReason(e.target.value)} />}</Field>
      </ConfirmDialog>
    </div>
  );
}

function Compose({ onQueued }: { onQueued: () => void }) {
  const { caps } = useSession();
  const tpls = useApi<{ items: Template[] }>("/connect/templates");
  const years = useApi<Year[]>("/academics/years");
  const active = (years.data ?? []).find((y) => y.status === "active");
  const secs = useApi<Sec[]>(active ? `/academics/sections?academic_year_id=${active.id}` : null);
  const approved = useMemo(() => (tpls.data?.items ?? []).filter((t) => t.status === "approved" && t.language === "en" && (t.channel === "inapp" || caps?.features[`connect.${t.channel}`]?.state === "enabled")), [tpls.data, caps]);
  const [tid, setTid] = useState("");
  const [aud, setAud] = useState("all_guardians");
  const [sec, setSec] = useState("");
  const [purpose, setPurpose] = useState("transactional");
  const [data, setData] = useState<Record<string, string>>({});
  const [err, setErr] = useState<unknown>(null);
  const [queued, setQueued] = useState<{ recipients: number; sample: string } | null>(null);
  const tpl = approved.find((t) => t.id === tid);
  const fields = tpl ? placeholders(`${tpl.subject ?? ""} ${tpl.body}`) : [];
  async function preview(e: React.FormEvent) {
    e.preventDefault(); setErr(null); setQueued(null);
    if (!tpl) return;
    try {
      const r = await api<{ preview: { recipients: number; sample: string } }>("/connect/bulk/preview", { body: {
        template_key: tpl.key, channel: tpl.channel, purpose, data,
        audience: aud === "all_guardians" ? { type: "all_guardians" } : { type: "guardians_of_section", section_id: sec },
      } });
      setQueued(r.preview); setData({}); onQueued();
    } catch (x) { setErr(x); }
  }
  if (tpls.loading) return <LoadingState />;
  if (tpls.error) return <ApiErrorView error={tpls.error} onRetry={tpls.reload} />;
  return (
    <form className="card stack" onSubmit={preview} aria-labelledby="bc-h">
      <h2 id="bc-h" style={{ fontSize: 16 }}>Message many families</h2>
      <div className="grid-2">
        <Field id="bc-tpl" label="Message" required hint="Only approved wording can be sent.">{(a) => (
          <select {...a} className="input" value={tid} onChange={(e) => { setTid(e.target.value); setData({}); }}>
            <option value="">Choose…</option>
            {approved.map((t) => <option key={t.id} value={t.id}>{humanize(t.key)} · {CHANNEL_LABEL[t.channel] ?? t.channel}</option>)}
          </select>)}</Field>
        <Field id="bc-aud" label="Send to">{(a) => (
          <select {...a} className="input" value={aud} onChange={(e) => setAud(e.target.value)}>
            <option value="all_guardians">All parents and guardians</option>
            <option value="guardians_of_section">Parents of one class</option>
          </select>)}</Field>
        {aud === "guardians_of_section" && (
          <Field id="bc-sec" label="Class" required>{(a) => (
            <select {...a} className="input" value={sec} onChange={(e) => setSec(e.target.value)}>
              <option value="">Choose…</option>
              {(secs.data ?? []).filter((s) => s.enrolled > 0).map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}
            </select>)}</Field>
        )}
        <Field id="bc-purpose" label="Kind of message" hint="Marketing respects each family's opt-out; emergency ignores quiet hours.">{(a) => (
          <select {...a} className="input" value={purpose} onChange={(e) => setPurpose(e.target.value)}>
            <option value="transactional">School business</option>
            <option value="marketing">Promotional</option>
            <option value="emergency">Emergency</option>
          </select>)}</Field>
      </div>
      {tpl && (
        <>
          <p className="meta">Wording: <q>{tpl.body}</q></p>
          {fields.length > 0 && <div className="grid-2">{fields.map((f) => (
            <Field key={f} id={`bc-f-${f}`} label={humanize(f)}>{(a) => <input {...a} className="input" value={data[f] ?? ""} onChange={(e) => setData({ ...data, [f]: e.target.value })} />}</Field>
          ))}</div>}
        </>
      )}
      {err ? <ApiErrorView error={err} /> : null}
      {queued && <p role="status" className="card next-step">Preview saved for {queued.recipients} {queued.recipients === 1 ? "family" : "families"}: <q>{queued.sample}</q> It now waits for a second person to approve.</p>}
      <div className="btn-row"><button type="submit" className="btn btn-primary btn-sm" disabled={!tpl || (aud === "guardians_of_section" && !sec)}>Preview and ask for approval</button></div>
    </form>
  );
}

function DeliveryLog() {
  const [status, setStatus] = useState("");
  const list = useApi<{ items: Delivery[] }>(`/connect/deliveries${status ? `?status=${status}` : ""}`);
  return (
    <div className="stack">
      <div className="filter-bar">
        <label htmlFor="dl-st">Status</label>
        <select id="dl-st" className="input" style={{ maxWidth: 200 }} value={status} onChange={(e) => setStatus(e.target.value)}>
          <option value="">All</option>
          {["queued", "sent", "delivered", "failed", "suppressed"].map((s) => <option key={s} value={s}>{humanize(s)}</option>)}
        </select>
      </div>
      {list.loading ? <LoadingState /> : list.error ? <ApiErrorView error={list.error} onRetry={list.reload} /> : !list.data?.items.length ? (
        <EmptyState title="No messages yet" />
      ) : (
        <div className="table-wrap" tabIndex={0}><table className="data"><caption className="sr-only">Message delivery log</caption>
          <thead><tr><th scope="col">Message</th><th scope="col">To</th><th scope="col">Channel</th><th scope="col">Status</th><th scope="col">Tries</th></tr></thead>
          <tbody>{list.data.items.map((d) => (
            <tr key={d.id} className={d.status === "failed" ? "row-warn" : undefined}>
              <td>{humanize(d.template_key)}{d.bulk_id ? <span className="meta"> · bulk</span> : null}</td>
              <td>{humanize(d.recipient_type)} {d.recipient ?? ""}</td>
              <td>{CHANNEL_LABEL[d.channel] ?? d.channel}{d.sandbox ? <span className="meta"> · sandbox</span> : null}</td>
              <td><StatusBadge status={d.status} />{d.suppressed_reason ? <span className="meta"> · {humanize(d.suppressed_reason)}</span> : null}</td>
              <td>{d.attempts}</td>
            </tr>))}
          </tbody></table></div>
      )}
    </div>
  );
}

function Templates({ canEdit }: { canEdit: boolean }) {
  const list = useApi<{ items: Template[] }>("/connect/templates");
  const [form, setForm] = useState<{ key: string; channel: string; language: string; subject: string; body: string } | null>(null);
  const [err, setErr] = useState<unknown>(null);
  const [msg, setMsg] = useState<string | null>(null);
  async function save(e: React.FormEvent) {
    e.preventDefault(); if (!form) return; setErr(null);
    try {
      const t = await api<Template>("/connect/templates", { body: { ...form, subject: form.subject || null } });
      setMsg(`Version ${t.version_no} of “${humanize(t.key)}” saved as a draft. Another person must approve it before it is used.`); setForm(null); list.reload();
    } catch (x) { setErr(x); }
  }
  async function approve(t: Template) {
    setErr(null); setMsg(null);
    try { await api(`/connect/templates/${t.id}/approve`, { body: {} }); setMsg(`Version ${t.version_no} of “${humanize(t.key)}” is now in use.`); list.reload(); } catch (x) { setErr(x); }
  }
  const rows = (list.data?.items ?? []).filter((t) => t.status !== "retired");
  return (
    <div className="stack">
      <p className="meta">Every automatic and bulk message uses approved wording. Words in double braces, such as {"{{name}}"}, are filled in for each family.</p>
      {msg && <p role="status" className="card next-step">{msg}</p>}
      {err ? <ApiErrorView error={err} /> : null}
      {form && (
        <form className="card stack" onSubmit={save} aria-labelledby="tp-h">
          <h2 id="tp-h" style={{ fontSize: 16 }}>New wording for {humanize(form.key)} · {CHANNEL_LABEL[form.channel] ?? form.channel} · {form.language}</h2>
          {form.channel === "email" && <Field id="tp-subj" label="Email subject">{(a) => <input {...a} className="input" value={form.subject} onChange={(e) => setForm({ ...form, subject: e.target.value })} />}</Field>}
          <Field id="tp-body" label="Wording" required>{(a) => <textarea {...a} className="input" rows={4} maxLength={4000} value={form.body} onChange={(e) => setForm({ ...form, body: e.target.value })} />}</Field>
          <div className="btn-row"><button type="submit" className="btn btn-primary btn-sm">Save draft</button><button type="button" className="btn btn-ghost btn-sm" onClick={() => setForm(null)}>Cancel</button></div>
        </form>
      )}
      {list.loading ? <LoadingState /> : list.error ? <ApiErrorView error={list.error} onRetry={list.reload} /> : !rows.length ? <EmptyState title="No message wording yet" /> : (
        <div className="table-wrap" tabIndex={0}><table className="data"><caption className="sr-only">Message wording</caption>
          <thead><tr><th scope="col">Message</th><th scope="col">Channel</th><th scope="col">Language</th><th scope="col">Wording</th><th scope="col">Status</th>{canEdit && <th scope="col"><span className="sr-only">Actions</span></th>}</tr></thead>
          <tbody>{rows.map((t) => (
            <tr key={t.id}>
              <td>{humanize(t.key)} <span className="meta">v{t.version_no}</span></td>
              <td>{CHANNEL_LABEL[t.channel] ?? t.channel}</td>
              <td>{t.language}</td>
              <td style={{ maxWidth: 380 }}>{t.subject ? <strong>{t.subject}: </strong> : null}{t.body}</td>
              <td><StatusBadge status={t.status} /></td>
              {canEdit && <td><div className="btn-row">
                {t.status === "draft" && <button type="button" className="btn btn-primary btn-sm" onClick={() => approve(t)}>Approve</button>}
                {t.status === "approved" && <button type="button" className="btn btn-ghost btn-sm" onClick={() => { setMsg(null); setForm({ key: t.key, channel: t.channel, language: t.language, subject: t.subject ?? "", body: t.body }); }}>Change wording</button>}
              </div></td>}
            </tr>))}
          </tbody></table></div>
      )}
    </div>
  );
}

export default function Page() {
  return <ModuleGate slug="connect"><Connect /></ModuleGate>;
}
