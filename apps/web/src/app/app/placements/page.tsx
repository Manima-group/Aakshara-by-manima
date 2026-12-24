"use client";

import { useState } from "react";
import { ModuleGate } from "@/components/app/ModuleGate";
import { AlumniDirectory, Internships } from "@/components/app/CareerExtras";
import { ConfirmDialog, Field, MoneyText, PageHead, StatusBadge, Tabs } from "@/design/components";
import { ApiErrorView, EmptyState, LoadingState } from "@/design/states";
import { api } from "@/lib/api";
import { formatDate, formatMinor } from "@/lib/format";
import { useSession } from "@/lib/session";
import { useApi } from "@/lib/useApi";
import { StudentPlacements as StudentView } from "@/components/app/StudentPlacements";

type Drive = { id: string; employer_id: string; employer: string | null; role_title: string; description: string | null; eligible_program_codes: string[]; min_semester: number | null; ctc_minor: number | null; drive_date: string | null; status: string; applicants?: number; eligible?: boolean; eligibility?: string; my_stage?: string | null };
type Employer = { id: string; name: string; sector: string | null; contact_name: string | null };
type Applicant = { application_id: string; stage: string; name?: string; headline?: string | null; profile?: string; offer: { id: string; status: string; ctc_minor: number | null } | null };
type Report = { offers: number; accepted_offers: number; students_placed: number };

const ctc = (m: number | null) => (m ? `${formatMinor(m)} a year` : "Not stated");

function Placements() {
  const { caps } = useSession();
  const can = (p: string) => !!caps?.permissions.includes(p);
  const staff = can("career.placement.administer");
  const student = can("career.placement.apply") && !staff;
  return (
    <>
      <PageHead title="Placements" crumbs={[{ href: "/app", label: "Home" }, { label: "Placements" }]}>
        <p className="muted">{student
          ? "See placement drives you are eligible for, apply, and answer offers. Employers only see your name and headline while you allow profile sharing."
          : "Run placement drives with employers: who can apply, who applied, shortlists, interviews and offers. Employers only see students who allow profile sharing."}</p>
      </PageHead>
      {student ? <StudentView /> : <StaffView staff={staff} />}
    </>
  );
}

function StaffView({ staff }: { staff: boolean }) {
  const { caps } = useSession();
  const on = (f: string, p: string) => caps?.features[f]?.state === "enabled" && !!caps?.permissions.includes(p);
  const [tab, setTab] = useState("drives");
  const tabs = [{ id: "drives", label: "Drives" }, ...(staff ? [{ id: "employers", label: "Employers" }] : []), { id: "report", label: "Placement report" },
    ...(on("career.internships", "career.internship.read") ? [{ id: "internships", label: "Internships" }] : []),
    ...(on("career.alumni", "career.alumni.read") ? [{ id: "alumni", label: "Alumni" }] : [])];
  return (
    <>
      <Tabs tabs={tabs} active={tab} onChange={setTab} label="Placement sections" />
      <div role="tabpanel" id={`panel-${tab}`} aria-labelledby={`tab-${tab}`} className="card stack">
        {tab === "drives" && <Drives staff={staff} />}
        {tab === "employers" && <Employers />}
        {tab === "report" && <PlacementReport />}
        {tab === "internships" && <Internships admin={!!caps?.permissions.includes("career.internship.administer")} />}
        {tab === "alumni" && <AlumniDirectory />}
      </div>
    </>
  );
}

function Drives({ staff }: { staff: boolean }) {
  const list = useApi<Drive[]>("/career/drives");
  const [sel, setSel] = useState<string | null>(null);
  const [adding, setAdding] = useState(false);
  const [msg, setMsg] = useState<string | null>(null);
  return (
    <>
      {staff && !adding && <div><button type="button" className="btn btn-primary btn-sm" onClick={() => setAdding(true)}>New drive</button></div>}
      {adding && <NewDrive onDone={(t) => { setAdding(false); setMsg(`Drive “${t}” is open for applications.`); list.reload(); }} onCancel={() => setAdding(false)} />}
      {msg && <p role="status" className="card next-step">{msg}</p>}
      {list.loading ? <LoadingState /> : list.error ? <ApiErrorView error={list.error} onRetry={list.reload} /> : !list.data?.length ? <EmptyState title="No placement drives yet" /> : (
        <div className="table-wrap" tabIndex={0}><table className="data"><caption className="sr-only">Placement drives</caption>
          <thead><tr><th scope="col">Role</th><th scope="col">Employer</th><th scope="col">Who can apply</th><th scope="col">Drive date</th><th scope="col" className="num">Pay (CTC)</th>{staff && <th scope="col" className="num">Applied</th>}<th scope="col">Status</th></tr></thead>
          <tbody>{list.data.map((d) => (
            <tr key={d.id}>
              <td>{staff ? <button type="button" className="linklike" aria-expanded={sel === d.id} onClick={() => setSel(sel === d.id ? null : d.id)}>{d.role_title}</button> : d.role_title}</td>
              <td>{d.employer ?? "—"}</td>
              <td>{d.eligible_program_codes.length ? d.eligible_program_codes.join(", ") : "All programmes"}{d.min_semester ? ` · semester ${d.min_semester}+` : ""}</td>
              <td>{d.drive_date ? formatDate(d.drive_date) : "To be fixed"}</td>
              <td className="num">{d.ctc_minor ? <MoneyText minor={d.ctc_minor} /> : "—"}</td>
              {staff && <td className="num">{d.applicants ?? 0}</td>}
              <td><StatusBadge status={d.status} /></td>
            </tr>))}
          </tbody></table></div>
      )}
      {sel && staff && <DriveDetail d={list.data!.find((x) => x.id === sel)!} onChange={list.reload} />}
    </>
  );
}

function NewDrive({ onDone, onCancel }: { onDone: (title: string) => void; onCancel: () => void }) {
  const emps = useApi<Employer[]>("/career/employers");
  const [f, setF] = useState({ employer_id: "", role_title: "", description: "", programs: "", min_semester: "", ctc: "", drive_date: "" });
  const [err, setErr] = useState<unknown>(null);
  async function submit(e: React.FormEvent) {
    e.preventDefault(); setErr(null);
    try {
      await api("/career/drives", { body: {
        employer_id: f.employer_id, role_title: f.role_title, description: f.description || null,
        eligible_program_codes: f.programs.split(",").map((x) => x.trim().toUpperCase()).filter(Boolean),
        min_semester: f.min_semester ? Number(f.min_semester) : null, ctc_minor: f.ctc ? Math.round(parseFloat(f.ctc) * 100) : null, drive_date: f.drive_date || null,
      } });
      onDone(f.role_title);
    } catch (x) { setErr(x); }
  }
  return (
    <form className="card stack" onSubmit={submit} aria-labelledby="nd-h">
      <h2 id="nd-h" style={{ fontSize: 16 }}>New placement drive</h2>
      <div className="grid-2">
        <Field id="nd-emp" label="Employer" required hint="Add a new employer on the Employers tab.">{(a) => (
          <select {...a} className="input" value={f.employer_id} onChange={(e) => setF({ ...f, employer_id: e.target.value })}>
            <option value="">Choose…</option>
            {(emps.data ?? []).map((x) => <option key={x.id} value={x.id}>{x.name}</option>)}
          </select>)}</Field>
        <Field id="nd-role" label="Role" required>{(a) => <input {...a} className="input" minLength={2} maxLength={200} value={f.role_title} onChange={(e) => setF({ ...f, role_title: e.target.value })} />}</Field>
        <Field id="nd-prog" label="Programmes that can apply" hint="Programme codes separated by commas, e.g. BSC-CS. Leave empty for all.">{(a) => <input {...a} className="input" value={f.programs} onChange={(e) => setF({ ...f, programs: e.target.value })} />}</Field>
        <Field id="nd-sem" label="From semester">{(a) => <input {...a} className="input" type="number" min={1} max={12} value={f.min_semester} onChange={(e) => setF({ ...f, min_semester: e.target.value })} />}</Field>
        <Field id="nd-ctc" label="Pay per year (₹)">{(a) => <input {...a} className="input" type="number" min={0} step="1000" value={f.ctc} onChange={(e) => setF({ ...f, ctc: e.target.value })} />}</Field>
        <Field id="nd-date" label="Drive date">{(a) => <input {...a} className="input" type="date" value={f.drive_date} onChange={(e) => setF({ ...f, drive_date: e.target.value })} />}</Field>
      </div>
      <Field id="nd-desc" label="About the role">{(a) => <textarea {...a} className="input" rows={3} maxLength={4000} value={f.description} onChange={(e) => setF({ ...f, description: e.target.value })} />}</Field>
      {err ? <ApiErrorView error={err} /> : null}
      <div className="btn-row"><button type="submit" className="btn btn-primary btn-sm">Open drive</button><button type="button" className="btn btn-ghost btn-sm" onClick={onCancel}>Cancel</button></div>
    </form>
  );
}

const NEXT: Record<string, { stage: string; label: string }[]> = {
  applied: [{ stage: "shortlisted", label: "Shortlist" }, { stage: "rejected", label: "Not selected" }],
  shortlisted: [{ stage: "interview", label: "Interview" }, { stage: "rejected", label: "Not selected" }],
  interview: [{ stage: "rejected", label: "Not selected" }],
};

function DriveDetail({ d, onChange }: { d: Drive; onChange: () => void }) {
  const apps = useApi<Applicant[]>(`/career/drives/${d.id}/applicants`);
  const [offerFor, setOfferFor] = useState<Applicant | null>(null);
  const [ctcIn, setCtcIn] = useState("");
  const [err, setErr] = useState<unknown>(null);
  const reload = () => { apps.reload(); onChange(); };
  async function stage(a: Applicant, s: string) {
    setErr(null);
    try { await api(`/career/applications/${a.application_id}/stage`, { body: { stage: s } }); reload(); } catch (x) { setErr(x); }
  }
  async function offer() {
    if (!offerFor) return; setErr(null);
    try { await api(`/career/applications/${offerFor.application_id}/offer`, { body: { ctc_minor: ctcIn ? Math.round(parseFloat(ctcIn) * 100) : d.ctc_minor } }); setOfferFor(null); reload(); } catch (x) { setErr(x); }
  }
  async function setStatus(s: string) {
    setErr(null);
    try { await api(`/career/drives/${d.id}/status`, { body: { status: s } }); onChange(); } catch (x) { setErr(x); }
  }
  return (
    <section className="card stack" aria-labelledby="dd-h">
      <div className="filter-bar">
        <h2 id="dd-h" style={{ fontSize: 18, margin: 0, flex: 1 }}>{d.role_title} · {d.employer}</h2>
        {d.status === "open" ? <button type="button" className="btn btn-ghost btn-sm" onClick={() => setStatus("closed")}>Close applications</button>
          : d.status === "closed" ? <><button type="button" className="btn btn-ghost btn-sm" onClick={() => setStatus("open")}>Reopen</button><button type="button" className="btn btn-ghost btn-sm" onClick={() => setStatus("completed")}>Mark completed</button></> : null}
      </div>
      {d.description && <p className="meta">{d.description}</p>}
      {err ? <ApiErrorView error={err} /> : null}
      {apps.loading || !apps.data ? (apps.error ? <ApiErrorView error={apps.error} onRetry={apps.reload} /> : <LoadingState />) : !apps.data.length ? <EmptyState title="No one has applied yet" /> : (
        <div className="table-wrap" tabIndex={0}><table className="data"><caption className="sr-only">Applicants</caption>
          <thead><tr><th scope="col">Student</th><th scope="col">Stage</th><th scope="col">Offer</th><th scope="col"><span className="sr-only">Actions</span></th></tr></thead>
          <tbody>{apps.data.map((a) => (
            <tr key={a.application_id}>
              <td>{a.profile === "withdrawn_consent" ? <span className="meta">Student stopped sharing their profile</span> : <>{a.name}{a.headline ? <div className="meta">{a.headline}</div> : null}</>}</td>
              <td><StatusBadge status={a.stage} /></td>
              <td>{a.offer ? <><StatusBadge status={a.offer.status} /> <span className="meta">{ctc(a.offer.ctc_minor)}</span></> : "—"}</td>
              <td><div className="btn-row">
                {a.profile !== "withdrawn_consent" && (NEXT[a.stage] ?? []).map((n) => <button key={n.stage} type="button" className="btn btn-ghost btn-sm" onClick={() => stage(a, n.stage)}>{n.label}</button>)}
                {a.profile !== "withdrawn_consent" && !a.offer && ["shortlisted", "interview"].includes(a.stage) && <button type="button" className="btn btn-primary btn-sm" onClick={() => { setCtcIn(d.ctc_minor ? String(d.ctc_minor / 100) : ""); setOfferFor(a); }}>Record offer</button>}
              </div></td>
            </tr>))}
          </tbody></table></div>
      )}
      <ConfirmDialog open={!!offerFor} title={`Record an offer for ${offerFor?.name ?? "this student"}?`} confirmLabel="Record offer" onConfirm={offer} onCancel={() => setOfferFor(null)}
        body="The student is told and can accept or decline it.">
        <Field id="dd-ctc" label="Pay per year (₹)">{(a) => <input {...a} className="input" type="number" min={0} value={ctcIn} onChange={(e) => setCtcIn(e.target.value)} />}</Field>
      </ConfirmDialog>
    </section>
  );
}

function Employers() {
  const list = useApi<Employer[]>("/career/employers");
  const [f, setF] = useState({ name: "", sector: "", contact_name: "", contact_email: "" });
  const [err, setErr] = useState<unknown>(null);
  async function add(e: React.FormEvent) {
    e.preventDefault(); setErr(null);
    try { await api("/career/employers", { body: { name: f.name, sector: f.sector || null, contact_name: f.contact_name || null, contact_email: f.contact_email || null } }); setF({ name: "", sector: "", contact_name: "", contact_email: "" }); list.reload(); } catch (x) { setErr(x); }
  }
  return (
    <>
      <form className="card stack" onSubmit={add} aria-labelledby="em-h">
        <h2 id="em-h" style={{ fontSize: 16 }}>Add an employer</h2>
        <div className="grid-2">
          <Field id="em-name" label="Company name" required>{(a) => <input {...a} className="input" minLength={2} value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} />}</Field>
          <Field id="em-sector" label="Sector">{(a) => <input {...a} className="input" value={f.sector} onChange={(e) => setF({ ...f, sector: e.target.value })} />}</Field>
          <Field id="em-contact" label="Contact person">{(a) => <input {...a} className="input" value={f.contact_name} onChange={(e) => setF({ ...f, contact_name: e.target.value })} />}</Field>
          <Field id="em-email" label="Contact email">{(a) => <input {...a} className="input" type="email" value={f.contact_email} onChange={(e) => setF({ ...f, contact_email: e.target.value })} />}</Field>
        </div>
        {err ? <ApiErrorView error={err} /> : null}
        <div className="btn-row"><button type="submit" className="btn btn-primary btn-sm">Add employer</button></div>
      </form>
      {list.loading ? <LoadingState /> : list.error ? <ApiErrorView error={list.error} onRetry={list.reload} /> : !list.data?.length ? <EmptyState title="No employers yet" /> : (
        <div className="table-wrap" tabIndex={0}><table className="data"><caption className="sr-only">Employers</caption>
          <thead><tr><th scope="col">Employer</th><th scope="col">Sector</th><th scope="col">Contact</th></tr></thead>
          <tbody>{list.data.map((x) => <tr key={x.id}><td>{x.name}</td><td>{x.sector ?? "—"}</td><td>{x.contact_name ?? "—"}</td></tr>)}</tbody>
        </table></div>
      )}
    </>
  );
}

function PlacementReport() {
  const r = useApi<Report>("/career/reports/placements");
  if (r.loading || !r.data) return r.error ? <ApiErrorView error={r.error} onRetry={r.reload} /> : <LoadingState />;
  return (
    <>
      <div className="kpi-grid">
        <div className="card"><div className="meta">Students placed</div><strong style={{ fontSize: 28 }}>{r.data.students_placed}</strong></div>
        <div className="card"><div className="meta">Offers made</div><strong style={{ fontSize: 28 }}>{r.data.offers}</strong></div>
        <div className="card"><div className="meta">Offers accepted</div><strong style={{ fontSize: 28 }}>{r.data.accepted_offers}</strong></div>
      </div>
      <p className="meta">A student counts as placed once, however many offers they accept.</p>
    </>
  );
}

export default function Page() {
  return <ModuleGate slug="placements"><Placements /></ModuleGate>;
}
