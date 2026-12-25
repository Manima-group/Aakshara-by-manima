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
  ];
  return (
    <>
      <PageHead title="Admissions" crumbs={[{ href: "/app", label: "Home" }, { label: "Admissions" }]}>
        <p className="muted">Enquiry → application → verification → seat → offer (second approver) → acceptance → enrolment with fees → guardian activation.</p>
      </PageHead>
      <Tabs tabs={tabs} active={tab} onChange={setTab} label="Admissions sections" />
      <div role="tabpanel" id={`panel-${tab}`} aria-labelledby={`tab-${tab}`} className="card">
        {tab === "applications" && <Applications canCreate={can("admissions.application.create")} />}
        {tab === "enquiries" && <Enquiries canCreate={can("admissions.lead.create")} canApply={can("admissions.application.create")} />}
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

function Enquiries({ canCreate, canApply }: { canCreate: boolean; canApply: boolean }) {
  const leads = useApi<Lead[]>("/admissions/leads");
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
      {leads.loading ? <LoadingState /> : leads.error ? <ApiErrorView error={leads.error} onRetry={leads.reload} /> : !leads.data?.length ? <EmptyState title="No enquiries yet" /> : (
        <div className="table-wrap" tabIndex={0}><table className="data"><caption className="sr-only">Enquiries</caption>
          <thead><tr><th scope="col">Student</th><th scope="col">Parent</th><th scope="col">Source</th><th scope="col">Stage</th><th scope="col">Received</th>{canApply && <th scope="col">Next step</th>}</tr></thead>
          <tbody>{leads.data.map((l) => (
            <tr key={l.id}><td>{l.student_name}</td><td>{l.contact_name}</td><td>{humanize(l.source)}</td><td><StatusBadge status={l.stage} /></td><td>{formatDate(l.created_at)}</td>
              {canApply && <td>{["applied", "won", "lost"].includes(l.stage) ? "—" : <button type="button" className="btn btn-ghost btn-sm" onClick={() => setApplyFor(l)}>Start application</button>}</td>}</tr>))}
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

export default function Page() {
  return <ModuleGate slug="admissions"><Admissions /></ModuleGate>;
}
