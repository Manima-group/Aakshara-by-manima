"use client";

import { useState } from "react";
import { ModuleGate } from "@/components/app/ModuleGate";
import { ConfirmDialog, Field, PageHead, StatusBadge, Tabs } from "@/design/components";
import { ApiErrorView, EmptyState, LoadingState } from "@/design/states";
import { api } from "@/lib/api";
import { formatDateTime, humanize } from "@/lib/format";
import { useSession } from "@/lib/session";
import { useApi } from "@/lib/useApi";

type OnCampus = { id: string; visitor_name: string; purpose: string; checked_in_at: string | null };
type Pass = { id: string; visitor_name: string; purpose: string; host_name: string | null; valid_from: string; valid_to: string; status: string };
type Kid = { id: string; name: string; admission_no: string };
type Pickup = { id: string; full_name: string; relation: string };
type Log = { kind: string; subject: string | null; outcome: string; reason: string | null; at: string };
type Verdict = { allowed: boolean; reason?: string; action?: string; visitor_name?: string; purpose?: string; host_name?: string | null; student?: string; pickup_name?: string; relation?: string };

function Gate() {
  const { caps } = useSession();
  const can = (p: string) => !!caps?.permissions.includes(p);
  const visitorsOn = caps?.features["campus.visitors"]?.state === "enabled";
  const [tab, setTab] = useState(visitorsOn ? "visitors" : "pickup");
  const tabs = [
    ...(visitorsOn ? [{ id: "visitors", label: "Visitors" }] : []),
    ...(can("campus.gate.operate") ? [{ id: "pickup", label: "Student pickup" }] : []),
    ...(can("campus.gate.operate") || can("campus.gate.pass_approve") ? [{ id: "student-passes", label: "Early pickup" }] : []),
    ...(visitorsOn && can("campus.gate.administer") ? [{ id: "passes", label: "Visitor passes" }] : []),
    ...(can("campus.gate.administer") ? [{ id: "log", label: "Gate log" }] : []),
  ];
  return (
    <>
      <PageHead title="Gate & visitors" crumbs={[{ href: "/app", label: "Home" }, { label: "Gate & visitors" }]}>
        <p className="muted">Check visitors in and out with their pass code, and confirm that the person collecting a child is authorised. Every decision is written to the gate log. Gate staff only see what they need to decide.</p>
      </PageHead>
      <Tabs tabs={tabs} active={tab} onChange={setTab} label="Gate sections" />
      <div role="tabpanel" id={`panel-${tab}`} aria-labelledby={`tab-${tab}`} className="card">
        {tab === "visitors" && <Visitors canOperate={can("campus.gate.operate")} />}
        {tab === "pickup" && <PickupCheck />}
        {tab === "passes" && <Passes />}
        {tab === "student-passes" && <StudentPasses canApprove={can("campus.gate.pass_approve")} canRelease={can("campus.gate.operate")} />}
        {tab === "log" && <GateLog />}
      </div>
    </>
  );
}

const WHY: Record<string, string> = {
  identity_unverified: "Ask for the last 4 digits of their phone number before releasing the child",
  identity_unverifiable: "No identity details are on file for this person",
  guardian_link_inactive: "This guardian's link to the child is no longer active",
  pass_not_approved: "This early pickup has not been approved",
  pass_already_used: "This early pickup was already used",
  outside_pass_window: "This early pickup is for a different time",
  wrong_campus: "This child belongs to another campus",
  pickup_required: "A child under 18 must leave with someone on the pickup list",
  authorisation_revoked: "This person was removed from the pickup list",
};

function VerdictBox({ v }: { v: Verdict }) {
  return (
    <div className={`card ${v.allowed ? "" : "next-step"}`} role="status">
      <strong>{v.allowed ? "✓ Allowed" : "✕ Not allowed"}</strong>
      {v.allowed && v.visitor_name && <p>{v.visitor_name} · {v.purpose}{v.host_name ? ` · meeting ${v.host_name}` : ""}</p>}
      {v.allowed && v.pickup_name && <p>{v.pickup_name} ({humanize(v.relation ?? "")}) may collect {v.student}.</p>}
      {!v.allowed && <p>{WHY[v.reason ?? ""] ?? humanize(v.reason ?? "")}. {v.action ? "Send the person to the office." : ""}</p>}
    </div>
  );
}

function Visitors({ canOperate }: { canOperate: boolean }) {
  const list = useApi<OnCampus[]>("/campus/gate/visitors/on-campus");
  const [token, setToken] = useState("");
  const [verdict, setVerdict] = useState<Verdict | null>(null);
  const [err, setErr] = useState<unknown>(null);
  async function checkIn(e: React.FormEvent) {
    e.preventDefault(); setErr(null);
    try { setVerdict(await api<Verdict>("/campus/gate/visitor-passes/check-in", { body: { token: token.trim() } })); setToken(""); list.reload(); } catch (x) { setErr(x); }
  }
  async function out(v: OnCampus) {
    setErr(null);
    try { await api(`/campus/gate/visitor-passes/${v.id}/check-out`, { body: {} }); setVerdict(null); list.reload(); } catch (x) { setErr(x); }
  }
  return (
    <div className="stack">
      {canOperate && (
        <form className="filter-bar" onSubmit={checkIn}>
          <label htmlFor="gv-code">Pass code</label>
          <input id="gv-code" className="input" style={{ maxWidth: 360 }} required minLength={16} value={token} onChange={(e) => setToken(e.target.value)} placeholder="Scan the QR or type the code" autoComplete="off" />
          <button type="submit" className="btn btn-primary btn-sm">Check in</button>
        </form>
      )}
      {verdict && <VerdictBox v={verdict} />}
      {err ? <ApiErrorView error={err} /> : null}
      <h2 className="h4">On campus now</h2>
      {list.loading ? <LoadingState /> : list.error ? <ApiErrorView error={list.error} /> : !list.data?.length ? <p className="meta">No visitors on campus.</p> : (
        <ul className="bed-list">{list.data.map((v) => (
          <li key={v.id}><strong>{v.visitor_name}</strong> <span className="meta">{v.purpose} · in since {formatDateTime(v.checked_in_at)}</span>
            {canOperate && <button type="button" className="btn btn-ghost btn-sm" onClick={() => out(v)}>Check out</button>}</li>))}
        </ul>
      )}
    </div>
  );
}

type StudentPass = { id: string; student: string | null; reason: string; leave_at: string; status: string; requested_by_me: boolean; pickup: { full_name: string; relation: string } | null };

/** Early pickup passes: approvers decide (never their own request); gate staff release with the collector's identity checked. */
function StudentPasses({ canApprove, canRelease }: { canApprove: boolean; canRelease: boolean }) {
  const [status, setStatus] = useState(canApprove ? "requested" : "approved");
  const list = useApi<StudentPass[]>(`/campus/gate/student-passes?status=${status}`);
  const [phone, setPhone] = useState<Record<string, string>>({});
  const [verdict, setVerdict] = useState<Verdict | null>(null);
  const [err, setErr] = useState<unknown>(null);
  async function decide(p: StudentPass, decision: "approve" | "reject") {
    setErr(null);
    try { await api(`/campus/gate/student-passes/${p.id}/decision`, { body: { decision } }); list.reload(); } catch (x) { setErr(x); }
  }
  async function release(p: StudentPass) {
    setErr(null);
    try { setVerdict(await api<Verdict>(`/campus/gate/student-passes/${p.id}/release`, { body: { phone_last4: phone[p.id] || null } })); list.reload(); } catch (x) { setErr(x); }
  }
  return (
    <div className="stack">
      <div className="filter-bar">
        <label htmlFor="sp-status">Show</label>
        <select id="sp-status" className="input" style={{ maxWidth: 220 }} value={status} onChange={(e) => setStatus(e.target.value)}>
          <option value="requested">Waiting for approval</option><option value="approved">Approved</option>
          <option value="used">Used</option><option value="rejected">Declined</option><option value="cancelled">Cancelled</option>
        </select>
      </div>
      {verdict && <VerdictBox v={verdict} />}
      {err ? <ApiErrorView error={err} /> : null}
      {list.loading ? <LoadingState /> : list.error ? <ApiErrorView error={list.error} /> : !list.data?.length ? <EmptyState title="Nothing here">Early pickup requests from families and staff appear here.</EmptyState> : (
        <ul className="item-list">{list.data.map((p) => (
          <li key={p.id}><div style={{ flex: "1 1 100%" }} className="stack">
            <div><strong>{p.student}</strong> <span className="meta">· {formatDateTime(p.leave_at)} · {p.reason}{p.pickup ? ` · with ${p.pickup.full_name} (${humanize(p.pickup.relation)})` : ""}</span> <StatusBadge status={p.status} /></div>
            <div className="filter-bar">
              {canApprove && p.status === "requested" && (p.requested_by_me ? <span className="meta">You asked for this; someone else approves it.</span> : <>
                <button type="button" className="btn btn-primary btn-sm" onClick={() => decide(p, "approve")}>Approve</button>
                <button type="button" className="btn btn-ghost btn-sm" onClick={() => decide(p, "reject")}>Decline</button></>)}
              {canRelease && p.status === "approved" && <>
                <label htmlFor={`sp-ph-${p.id}`}>Phone last 4</label>
                <input id={`sp-ph-${p.id}`} className="input" style={{ maxWidth: 90 }} inputMode="numeric" pattern="\d{4}" maxLength={4} value={phone[p.id] ?? ""} onChange={(e) => setPhone({ ...phone, [p.id]: e.target.value })} />
                <button type="button" className="btn btn-primary btn-sm" onClick={() => release(p)}>Check and release</button></>}
            </div>
          </div></li>))}
        </ul>
      )}
    </div>
  );
}

function PickupCheck() {
  const [q, setQ] = useState("");
  const [term, setTerm] = useState("");
  const kids = useApi<Kid[]>(term.length >= 2 ? `/campus/gate/students?q=${encodeURIComponent(term)}` : null);
  const [kid, setKid] = useState<Kid | null>(null);
  const pickups = useApi<{ student: string; pickups: Pickup[] }>(kid ? `/campus/gate/students/${kid.id}/pickups` : null);
  const [who, setWho] = useState<Pickup | null>(null);
  const [phone, setPhone] = useState("");
  const [verdict, setVerdict] = useState<Verdict | null>(null);
  const [err, setErr] = useState<unknown>(null);
  async function verify() {
    const p = who!; setWho(null); setErr(null);
    try { setVerdict(await api<Verdict>("/campus/gate/pickup/verify", { body: { student_id: kid!.id, pickup_id: p.id, phone_last4: phone || null } })); setPhone(""); } catch (x) { setErr(x); }
  }
  return (
    <div className="stack">
      <form className="filter-bar" role="search" onSubmit={(e) => { e.preventDefault(); setTerm(q.trim()); setKid(null); setVerdict(null); }}>
        <label htmlFor="gp-q">Child</label>
        <input id="gp-q" className="input" style={{ maxWidth: 300 }} minLength={2} value={q} onChange={(e) => setQ(e.target.value)} placeholder="Name or admission no." />
        <button type="submit" className="btn btn-primary btn-sm">Find</button>
      </form>
      {kids.loading ? <LoadingState /> : kids.data && !kid && (kids.data.length ? (
        <ul className="pick-list">{kids.data.map((k) => <li key={k.id}><button type="button" className="btn btn-ghost btn-sm" onClick={() => setKid(k)}>{k.name} · {k.admission_no}</button></li>)}</ul>
      ) : <p className="meta">No child matches “{term}”.</p>)}
      {kid && (
        <section className="card stack" aria-label={`Pickup for ${kid.name}`}>
          <h2 className="h4">Who may collect {kid.name}?</h2>
          {pickups.loading ? <LoadingState /> : pickups.error ? <ApiErrorView error={pickups.error} /> : !pickups.data?.pickups.length ? <p className="next-step card">No authorised pickup on record. Send the person to the office.</p> : (
            <ul className="bed-list">{pickups.data.pickups.map((p) => (
              <li key={p.id}>{p.full_name} <span className="meta">{humanize(p.relation)}</span>
                <button type="button" className="btn btn-primary btn-sm" onClick={() => setWho(p)}>Verify</button></li>))}
            </ul>
          )}
        </section>
      )}
      {verdict && <VerdictBox v={verdict} />}
      {err ? <ApiErrorView error={err} /> : null}
      <ConfirmDialog open={!!who} title={`Verify ${who?.full_name ?? ""}`} confirmLabel="Verify" onCancel={() => setWho(null)} onConfirm={verify}>
        <Field id="gp-phone" label="Last 4 digits of their phone" hint="Ask the person; do not read it out to them.">{(a) => <input {...a} className="input" inputMode="numeric" maxLength={4} pattern="\d{4}" value={phone} onChange={(e) => setPhone(e.target.value)} />}</Field>
      </ConfirmDialog>
    </div>
  );
}

function Passes() {
  const today = new Date().toLocaleDateString("en-CA");
  const [day, setDay] = useState(today);
  const list = useApi<Pass[]>(`/campus/gate/visitor-passes?on_date=${day}`);
  const [f, setF] = useState({ visitor_name: "", purpose: "", host_name: "", from: "09:00", to: "17:00" });
  const [issued, setIssued] = useState<{ name: string; token: string } | null>(null);
  const [err, setErr] = useState<unknown>(null);
  async function create(e: React.FormEvent) {
    e.preventDefault(); setErr(null);
    try {
      const r = await api<{ qr_token: string }>("/campus/gate/visitor-passes", { body: { visitor_name: f.visitor_name, purpose: f.purpose, host_name: f.host_name || null,
        valid_from: new Date(`${day}T${f.from}`).toISOString(), valid_to: new Date(`${day}T${f.to}`).toISOString() } });
      setIssued({ name: f.visitor_name, token: r.qr_token }); setF({ ...f, visitor_name: "", purpose: "", host_name: "" }); list.reload();
    } catch (x) { setErr(x); }
  }
  async function revoke(p: Pass) {
    setErr(null);
    try { await api(`/campus/gate/visitor-passes/${p.id}/revoke`, { body: {} }); list.reload(); } catch (x) { setErr(x); }
  }
  return (
    <div className="stack">
      <div className="filter-bar"><label htmlFor="vp-day">Day</label><input id="vp-day" className="input" type="date" style={{ width: "auto" }} value={day} onChange={(e) => setDay(e.target.value || today)} /></div>
      <form className="card stack" onSubmit={create} aria-label="New visitor pass">
        <div className="grid-2">
          <Field id="vp-name" label="Visitor name" required>{(a) => <input {...a} className="input" required value={f.visitor_name} onChange={(e) => setF({ ...f, visitor_name: e.target.value })} />}</Field>
          <Field id="vp-purpose" label="Purpose" required>{(a) => <input {...a} className="input" required value={f.purpose} onChange={(e) => setF({ ...f, purpose: e.target.value })} />}</Field>
          <Field id="vp-host" label="Meeting">{(a) => <input {...a} className="input" value={f.host_name} onChange={(e) => setF({ ...f, host_name: e.target.value })} />}</Field>
          <div className="filter-bar">
            <Field id="vp-from" label="From">{(a) => <input {...a} className="input" type="time" value={f.from} onChange={(e) => setF({ ...f, from: e.target.value })} />}</Field>
            <Field id="vp-to" label="To">{(a) => <input {...a} className="input" type="time" value={f.to} onChange={(e) => setF({ ...f, to: e.target.value })} />}</Field>
          </div>
        </div>
        <div><button type="submit" className="btn btn-primary btn-sm">Issue pass</button></div>
      </form>
      {issued && <div className="card next-step" role="status"><strong>Pass for {issued.name}.</strong> Give the visitor this code now; it is shown only once: <code style={{ userSelect: "all" }}>{issued.token}</code></div>}
      {err ? <ApiErrorView error={err} /> : null}
      {list.loading ? <LoadingState /> : !list.data?.length ? <EmptyState title="No passes for this day" /> : (
        <div className="table-wrap" tabIndex={0}><table className="data"><caption className="sr-only">Visitor passes</caption>
          <thead><tr><th scope="col">Visitor</th><th scope="col">Purpose</th><th scope="col">Valid</th><th scope="col">Status</th><th scope="col"><span className="sr-only">Action</span></th></tr></thead>
          <tbody>{list.data.map((p) => (
            <tr key={p.id}><td>{p.visitor_name}</td><td>{p.purpose}{p.host_name ? <span className="meta"> · {p.host_name}</span> : null}</td>
              <td>{formatDateTime(p.valid_from)} – {formatDateTime(p.valid_to)}</td><td><StatusBadge status={p.status} /></td>
              <td>{p.status === "approved" && <button type="button" className="btn btn-ghost btn-sm" onClick={() => revoke(p)}>Revoke</button>}</td></tr>))}
          </tbody></table></div>
      )}
    </div>
  );
}

function GateLog() {
  const list = useApi<Log[]>("/campus/gate/log?limit=200");
  if (list.loading) return <LoadingState />;
  if (list.error) return <ApiErrorView error={list.error} onRetry={list.reload} />;
  if (!list.data?.length) return <EmptyState title="Nothing logged yet" />;
  return (
    <div className="table-wrap" tabIndex={0}><table className="data"><caption className="sr-only">Gate log</caption>
      <thead><tr><th scope="col">When</th><th scope="col">Event</th><th scope="col">Who</th><th scope="col">Outcome</th></tr></thead>
      <tbody>{list.data.map((g, i) => (
        <tr key={i} className={g.outcome === "denied" ? "row-warn" : undefined}><td>{formatDateTime(g.at)}</td><td>{humanize(g.kind)}</td><td>{g.subject ?? "—"}</td>
          <td><StatusBadge status={g.outcome} />{g.reason ? <span className="meta"> · {humanize(g.reason)}</span> : null}</td></tr>))}
      </tbody></table></div>
  );
}

export default function Page() {
  return <ModuleGate slug="gate"><Gate /></ModuleGate>;
}
