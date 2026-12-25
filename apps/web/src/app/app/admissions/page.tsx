"use client";

import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { useState, type FormEvent } from "react";
import { ModuleGate } from "@/components/app/ModuleGate";
import { Field, PageHead, StatusBadge, Tabs } from "@/design/components";
import { ApiErrorView, EmptyState, LoadingState } from "@/design/states";
import { api } from "@/lib/api";
import { formatDate, formatMinor, humanize } from "@/lib/format";
import { useSession } from "@/lib/session";
import { useApi } from "@/lib/useApi";
import { poolLabel, type AppRow, type Campus, type Lead, type Pool, type Structure } from "./shared";

const STATUS_FILTERS = ["", "submitted", "under_review", "shortlisted", "waitlisted", "offered", "accepted", "enrolled", "rejected", "declined", "cancelled"];

function Admissions() {
  const { caps } = useSession();
  const can = (p: string) => !!caps?.permissions.includes(p);
  const [tab, setTab] = useState("applications");
  const tabs = [
    { id: "applications", label: "Applications" },
    ...(can("admissions.lead.read") ? [{ id: "enquiries", label: "Enquiries" }] : []),
    ...(can("admissions.seat.read") ? [{ id: "seats", label: "Seats" }] : []),
    ...(can("admissions.lead.configure") ? [{ id: "funnel", label: "Enquiry stages" }] : []),
  ];
  return (
    <>
      <PageHead title="Admissions" crumbs={[{ href: "/app", label: "Home" }, { label: "Admissions" }]}>
        <p className="muted">Enquiry → application → verification → seat → offer (second approver) → acceptance → enrolment with fees → guardian activation.</p>
      </PageHead>
      <Tabs tabs={tabs} active={tab} onChange={setTab} label="Admissions sections" />
      <div role="tabpanel" id={`panel-${tab}`} aria-labelledby={`tab-${tab}`} className="card">
        {tab === "applications" && <Applications canCreate={can("admissions.application.create")} />}
        {tab === "enquiries" && <Enquiries canCreate={can("admissions.lead.create")} canApply={can("admissions.application.create")} canMove={can("admissions.lead.update")} />}
        {tab === "funnel" && <FunnelSetup />}
        {tab === "seats" && <Seats />}
      </div>
    </>
  );
}

function usePools() {
  const pools = useApi<Pool[]>("/admissions/seat-pools");
  const st = useApi<Structure>("/academics/structure");
  const campuses = useApi<Campus[]>("/institution/campuses");
  return { pools, label: (id: string) => poolLabel(pools.data?.find((p) => p.id === id), st.data, campuses.data) };
}

function Applications({ canCreate }: { canCreate: boolean }) {
  const [status, setStatus] = useState(useSearchParams().get("status") ?? "");
  const list = useApi<AppRow[]>(`/admissions/applications${status ? `?status=${status}` : ""}`);
  const { label } = usePools();
  const [creating, setCreating] = useState(false);
  return (
    <div className="stack">
      <div className="filter-bar">
        <label htmlFor="app-status">Status</label>
        <select id="app-status" className="select" value={status} onChange={(e) => setStatus(e.target.value)} style={{ width: "auto" }}>
          {STATUS_FILTERS.map((s) => <option key={s} value={s}>{s ? humanize(s) : "All statuses"}</option>)}
        </select>
        {canCreate && <button type="button" className="btn btn-primary" onClick={() => setCreating((v) => !v)}>{creating ? "Close form" : "New application"}</button>}
      </div>
      {creating && <NewApplication onDone={() => { setCreating(false); list.reload(); }} />}
      {list.loading ? <LoadingState /> : list.error ? <ApiErrorView error={list.error} onRetry={list.reload} /> : !list.data?.length ? <EmptyState title="No applications">Add one with New application, or start one from an enquiry.</EmptyState> : (
        <div className="table-wrap" tabIndex={0}><table className="data"><caption className="sr-only">Applications</caption>
          <thead><tr><th scope="col">Application</th><th scope="col">Applicant</th><th scope="col">Guardian</th><th scope="col">Seat</th><th scope="col">Status</th><th scope="col">Submitted</th></tr></thead>
          <tbody>{list.data.map((a) => (
            <tr key={a.id}>
              <td><Link href={`/app/admissions/${a.id}`}>{a.application_no}</Link></td>
              <td>{a.student_name}</td><td>{a.guardian_name ?? "—"}</td><td>{label(a.seat_pool_id)}</td>
              <td><StatusBadge status={a.status} /></td><td>{a.submitted_at ? formatDate(a.submitted_at) : "—"}</td>
            </tr>))}
          </tbody></table></div>
      )}
    </div>
  );
}

export function NewApplication({ onDone, lead }: { onDone: () => void; lead?: Lead }) {
  const router = useRouter();
  const { pools, label } = usePools();
  const [first, ...rest] = (lead?.student_name ?? "").split(" ");
  const [f, setF] = useState({ seat_pool_id: "", student_first_name: first ?? "", student_last_name: rest.join(" "), student_dob: "", guardian_name: lead?.contact_name ?? "", contact_email: "", contact_phone: "" });
  const [err, setErr] = useState<unknown>(null);
  const set = (k: keyof typeof f) => (e: { target: { value: string } }) => setF({ ...f, [k]: e.target.value });
  async function save(e: FormEvent) {
    e.preventDefault(); setErr(null);
    try {
      const r = await api<{ id: string }>("/admissions/applications", { body: { ...f, lead_id: lead?.id ?? null, student_dob: f.student_dob || null, contact_phone: f.contact_phone || null, guardian_name: f.guardian_name || null } });
      onDone(); router.push(`/app/admissions/${r.id}`);
    } catch (x) { setErr(x); }
  }
  return (
    <form className="card" onSubmit={save} aria-labelledby="na-h" style={{ background: "#fffdf3" }}>
      <h3 id="na-h" className="h3">New application{lead ? ` for ${lead.student_name}` : ""}</h3>
      {err ? <ApiErrorView error={err} /> : null}
      <div className="form-grid">
        <Field id="na_pool" label="Seat (class and category)" required>{(a) => <select {...a} required className="select" value={f.seat_pool_id} onChange={set("seat_pool_id")}><option value="">Select</option>{(pools.data ?? []).map((p) => <option key={p.id} value={p.id} disabled={p.available < 1}>{label(p.id)} — {p.available} free</option>)}</select>}</Field>
        <Field id="na_first" label="Student first name" required>{(a) => <input {...a} required className="input" value={f.student_first_name} onChange={set("student_first_name")} />}</Field>
        <Field id="na_last" label="Student last name">{(a) => <input {...a} className="input" value={f.student_last_name} onChange={set("student_last_name")} />}</Field>
        <Field id="na_dob" label="Date of birth">{(a) => <input {...a} type="date" className="input" value={f.student_dob} onChange={set("student_dob")} />}</Field>
        <Field id="na_guardian" label="Parent / guardian name">{(a) => <input {...a} className="input" value={f.guardian_name} onChange={set("guardian_name")} />}</Field>
        <Field id="na_email" label="Parent email" required hint="The activation link for the parent portal goes here">{(a) => <input {...a} required type="email" className="input" value={f.contact_email} onChange={set("contact_email")} />}</Field>
        <Field id="na_phone" label="Parent phone" hint="+91 and 10 digits">{(a) => <input {...a} className="input" inputMode="tel" value={f.contact_phone} onChange={set("contact_phone")} />}</Field>
      </div>
      <div className="btn-row" style={{ marginTop: 12 }}><button className="btn btn-primary" type="submit">Submit application</button></div>
    </form>
  );
}

type FunnelCfg = { stages: { key: string; label: string }[]; lost_reasons: string[]; waitlist_reasons: string[]; system_stages: string[] };
type Funnel = { stages: { key: string; label: string; leads: number }[]; lost_by_reason: { reason: string; leads: number }[]; waitlisted_by_reason: { reason: string; leads: number }[] };

function Enquiries({ canCreate, canApply, canMove }: { canCreate: boolean; canApply: boolean; canMove: boolean }) {
  const leads = useApi<Lead[]>("/admissions/leads");
  const cfg = useApi<FunnelCfg>("/admissions/funnel-config");
  const funnel = useApi<Funnel>("/admissions/funnel");
  const [moving, setMoving] = useState<{ lead: Lead; stage: string; reason: string } | null>(null);
  const label = (k: string) => cfg.data?.stages.find((x) => x.key === k)?.label ?? humanize(k);
  async function move(e: FormEvent) {
    e.preventDefault(); if (!moving) return; setErr(null);
    try {
      await api(`/admissions/leads/${moving.lead.id}/activities`, { body: { kind: "note", note: `Moved to ${label(moving.stage)}`, stage: moving.stage, lost_reason: moving.reason || null } });
      setMsg(`${moving.lead.student_name}: ${label(moving.stage)}.`); setMoving(null); leads.reload(); funnel.reload();
    } catch (x) { setErr(x); }
  }
  const [f, setF] = useState({ contact_name: "", contact_phone: "", contact_email: "", student_name: "", source: "walk_in", interested_in: "" });
  const [applyFor, setApplyFor] = useState<Lead | null>(null);
  const [err, setErr] = useState<unknown>(null);
  const [msg, setMsg] = useState("");
  async function add(e: FormEvent) {
    e.preventDefault(); setErr(null); setMsg("");
    try {
      await api("/admissions/leads", { body: { ...f, contact_phone: f.contact_phone || null, contact_email: f.contact_email || null, interested_in: f.interested_in || null, consent_contact: true } });
      setMsg(`Enquiry for ${f.student_name} added.`); setF({ ...f, contact_name: "", contact_phone: "", contact_email: "", student_name: "", interested_in: "" }); leads.reload();
    } catch (x) { setErr(x); }
  }
  return (
    <div className="stack">
      {applyFor && <NewApplication lead={applyFor} onDone={() => setApplyFor(null)} />}
      {funnel.data && (
        <ol className="filter-bar" aria-label="Enquiries by stage" style={{ listStyle: "none", paddingLeft: 0 }}>
          {funnel.data.stages.map((st) => <li key={st.key} className="badge">{st.label}: {st.leads}</li>)}
        </ol>
      )}
      {funnel.data && funnel.data.lost_by_reason.length > 0 && <p className="meta">Lost because: {funnel.data.lost_by_reason.map((x) => `${x.reason} (${x.leads})`).join(", ")}</p>}
      {moving && (
        <form className="card filter-bar" onSubmit={move} aria-label={`Move ${moving.lead.student_name}`}>
          <strong>{moving.lead.student_name}</strong>
          <select className="select" aria-label="New stage" value={moving.stage} onChange={(e) => setMoving({ ...moving, stage: e.target.value, reason: "" })}>
            {(cfg.data?.stages ?? []).filter((x) => x.key !== "applied" && x.key !== moving.lead.stage).map((x) => <option key={x.key} value={x.key}>{x.label}</option>)}
          </select>
          {(moving.stage === "lost" || moving.stage === "waitlisted") && ((moving.stage === "lost" ? cfg.data?.lost_reasons : cfg.data?.waitlist_reasons)?.length
            ? <select className="select" aria-label="Reason" required value={moving.reason} onChange={(e) => setMoving({ ...moving, reason: e.target.value })}><option value="">Reason…</option>{(moving.stage === "lost" ? cfg.data!.lost_reasons : cfg.data!.waitlist_reasons).map((r) => <option key={r} value={r}>{r}</option>)}</select>
            : <input className="input" aria-label="Reason" required minLength={2} placeholder="Reason" value={moving.reason} onChange={(e) => setMoving({ ...moving, reason: e.target.value })} />)}
          <button type="submit" className="btn btn-primary btn-sm">Move</button>
          <button type="button" className="btn btn-ghost btn-sm" onClick={() => setMoving(null)}>Cancel</button>
        </form>
      )}
      {leads.loading ? <LoadingState /> : leads.error ? <ApiErrorView error={leads.error} onRetry={leads.reload} /> : !leads.data?.length ? <EmptyState title="No enquiries yet" /> : (
        <div className="table-wrap" tabIndex={0}><table className="data"><caption className="sr-only">Enquiries</caption>
          <thead><tr><th scope="col">Student</th><th scope="col">Parent</th><th scope="col">Source</th><th scope="col">Stage</th><th scope="col">Received</th>{(canApply || canMove) && <th scope="col">Next step</th>}</tr></thead>
          <tbody>{leads.data.map((l) => (
            <tr key={l.id}><td>{l.student_name}</td><td>{l.contact_name}</td><td>{humanize(l.source)}</td><td><StatusBadge status={l.stage} label={label(l.stage)} /></td><td>{formatDate(l.created_at)}</td>
              {(canApply || canMove) && <td className="btn-row">{canApply && !["applied", "won", "lost"].includes(l.stage) && <button type="button" className="btn btn-ghost btn-sm" onClick={() => setApplyFor(l)}>Start application</button>}
                {canMove && !["won"].includes(l.stage) && <button type="button" className="btn btn-ghost btn-sm" onClick={() => setMoving({ lead: l, stage: cfg.data?.stages.find((x) => x.key !== "applied" && x.key !== l.stage)?.key ?? "lost", reason: "" })}>Change stage</button>}</td>}</tr>))}
          </tbody></table></div>
      )}
      {canCreate && (
        <form onSubmit={add} aria-labelledby="ne-h">
          <h3 id="ne-h" className="h3">Add an enquiry</h3>
          {err ? <ApiErrorView error={err} /> : null}
          {msg && <p role="status" className="badge badge-ok">{msg}</p>}
          <div className="form-grid">
            <Field id="ne_student" label="Student name" required>{(a) => <input {...a} required minLength={2} className="input" value={f.student_name} onChange={(e) => setF({ ...f, student_name: e.target.value })} />}</Field>
            <Field id="ne_parent" label="Parent name" required>{(a) => <input {...a} required minLength={2} className="input" value={f.contact_name} onChange={(e) => setF({ ...f, contact_name: e.target.value })} />}</Field>
            <Field id="ne_phone" label="Phone" hint="+91 and 10 digits">{(a) => <input {...a} className="input" inputMode="tel" value={f.contact_phone} onChange={(e) => setF({ ...f, contact_phone: e.target.value })} />}</Field>
            <Field id="ne_email" label="Email">{(a) => <input {...a} type="email" className="input" value={f.contact_email} onChange={(e) => setF({ ...f, contact_email: e.target.value })} />}</Field>
            <Field id="ne_source" label="Source" required>{(a) => <select {...a} className="select" value={f.source} onChange={(e) => setF({ ...f, source: e.target.value })}>{["walk_in", "phone", "website", "referral", "campaign", "messaging"].map((s) => <option key={s} value={s}>{humanize(s)}</option>)}</select>}</Field>
            <Field id="ne_int" label="Interested in" hint="For example Class 7">{(a) => <input {...a} className="input" value={f.interested_in} onChange={(e) => setF({ ...f, interested_in: e.target.value })} />}</Field>
          </div>
          <div className="btn-row" style={{ marginTop: 12 }}><button className="btn btn-primary" type="submit">Add enquiry</button></div>
        </form>
      )}
    </div>
  );
}

function Seats() {
  const { pools, label } = usePools();
  if (pools.loading) return <LoadingState />;
  if (pools.error) return <ApiErrorView error={pools.error} onRetry={pools.reload} />;
  if (!pools.data?.length) return <EmptyState title="No seat pools">Seat pools set how many places each class has per category.</EmptyState>;
  return (
    <div className="table-wrap" tabIndex={0}><table className="data"><caption className="sr-only">Seat pools</caption>
      <thead><tr><th scope="col">Seat</th><th scope="col">Capacity</th><th scope="col">Held</th><th scope="col">Filled</th><th scope="col">Free</th><th scope="col">Application fee</th><th scope="col">Seat deposit</th></tr></thead>
      <tbody>{pools.data.map((p) => <tr key={p.id}><td>{label(p.id)}</td><td>{p.capacity}</td><td>{p.reserved}</td><td>{p.filled}</td><td><strong>{p.available}</strong></td><td>{formatMinor(p.application_fee_minor)}</td><td>{formatMinor(p.deposit_minor)}</td></tr>)}</tbody>
    </table></div>
  );
}

/** Each institution names and orders its own enquiry stages; the system stages stay. Reasons lists are optional. */
function FunnelSetup() {
  const cfg = useApi<FunnelCfg>("/admissions/funnel-config");
  const [draft, setDraft] = useState<FunnelCfg | null>(null);
  const [err, setErr] = useState<unknown>(null);
  const [msg, setMsg] = useState("");
  if (cfg.loading) return <LoadingState />;
  if (cfg.error) return <ApiErrorView error={cfg.error} onRetry={cfg.reload} />;
  const d = draft ?? cfg.data!;
  const set = (x: Partial<FunnelCfg>) => setDraft({ ...d, ...x });
  const moveStage = (i: number, by: number) => { const st = [...d.stages]; const j = i + by; if (j < 1 || j >= st.length) return; [st[i], st[j]] = [st[j], st[i]]; set({ stages: st }); };
  async function save() {
    setErr(null); setMsg("");
    try { await api("/admissions/funnel-config", { method: "PUT", body: { stages: d.stages, lost_reasons: d.lost_reasons, waitlist_reasons: d.waitlist_reasons } }); setDraft(null); cfg.reload(); setMsg("Saved."); } catch (x) { setErr(x); }
  }
  return (
    <div className="stack">
      <p className="meta">Name and order your stages. New enquiry, Applied, Enrolled, Lost and Waitlisted are needed by the system and cannot be removed. A stage that still has enquiries cannot be removed.</p>
      <ol className="item-list">{d.stages.map((st, i) => (
        <li key={st.key}><input className="input" style={{ maxWidth: 240 }} aria-label={`Name for ${st.key}`} value={st.label} onChange={(e) => set({ stages: d.stages.map((x, k) => k === i ? { ...x, label: e.target.value } : x) })} />
          <span className="meta">{st.key}</span>
          {i > 0 && <><button type="button" className="btn btn-ghost btn-sm" aria-label={`Move ${st.label} up`} onClick={() => moveStage(i, -1)}>↑</button><button type="button" className="btn btn-ghost btn-sm" aria-label={`Move ${st.label} down`} onClick={() => moveStage(i, 1)}>↓</button></>}
          {!d.system_stages.includes(st.key) && <button type="button" className="btn btn-ghost btn-sm" onClick={() => set({ stages: d.stages.filter((_, k) => k !== i) })}>Remove</button>}
        </li>))}
      </ol>
      <form className="filter-bar" onSubmit={(e) => { e.preventDefault(); const f = new FormData(e.currentTarget); const name = String(f.get("nm") || "").trim(); const key = name.toLowerCase().replace(/[^a-z0-9]+/g, "_").replace(/^_|_$/g, "").slice(0, 20); if (key.length >= 2 && !d.stages.some((x) => x.key === key)) { const st = [...d.stages]; st.splice(Math.max(1, st.findIndex((x) => x.key === "applied")), 0, { key: /^[a-z]/.test(key) ? key : `s_${key}`.slice(0, 20), label: name }); set({ stages: st }); } e.currentTarget.reset(); }}>
        <input name="nm" className="input" style={{ maxWidth: 240 }} aria-label="New stage name" placeholder="Add a stage, e.g. Entrance test" />
        <button type="submit" className="btn btn-ghost btn-sm">Add stage</button>
      </form>
      <Field id="fn-lost" label="Reasons for lost enquiries (one per line, optional)">{(a) => <textarea {...a} className="input" rows={3} value={d.lost_reasons.join("\n")} onChange={(e) => set({ lost_reasons: e.target.value.split("\n") })} />}</Field>
      <Field id="fn-wait" label="Reasons for waitlisting (one per line, optional)">{(a) => <textarea {...a} className="input" rows={3} value={d.waitlist_reasons.join("\n")} onChange={(e) => set({ waitlist_reasons: e.target.value.split("\n") })} />}</Field>
      {err ? <ApiErrorView error={err} /> : null}
      {msg && <p role="status" className="badge badge-ok">{msg}</p>}
      <div className="btn-row"><button type="button" className="btn btn-primary btn-sm" onClick={save}>Save stages</button></div>
    </div>
  );
}

export default function Page() {
  return <ModuleGate slug="admissions"><Admissions /></ModuleGate>;
}
