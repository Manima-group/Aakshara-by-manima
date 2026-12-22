"use client";

import { useState } from "react";
import { ModuleGate } from "@/components/app/ModuleGate";
import { StudentFinder } from "@/components/app/StudentFinder";
import { Field, PageHead, StatusBadge, Tabs } from "@/design/components";
import { ApiErrorView, EmptyState, LoadingState } from "@/design/states";
import { api } from "@/lib/api";
import { formatDate, formatDateTime } from "@/lib/format";
import { useSession } from "@/lib/session";
import { useApi } from "@/lib/useApi";

type Visit = { id: string; student_id: string; student: string; admission_no: string; complaint: string; first_aid: string | null; referral: string | null; guardian_notified: boolean; at: string; follow_up_on: string | null };
type Record_ = { allergies: { id: string; allergen: string; severity: string }[]; medications: { id: string; medication: string; dosage: string; valid_to: string }[]; visits: { id: string; complaint: string; first_aid: string | null; referral: string | null; at: string }[] };
type Note = { id: string; note: string; at: string };

function Clinic() {
  const { me } = useSession();
  const roles = new Set(me.roles);
  const clinic = roles.has("clinic");
  const counsellor = roles.has("counsellor");
  const [tab, setTab] = useState(clinic ? "today" : "counselling");
  const tabs = [
    ...(clinic ? [{ id: "today", label: "Today" }, { id: "student", label: "Student health record" }] : []),
    ...(counsellor ? [{ id: "counselling", label: "Counselling notes" }] : []),
  ];
  return (
    <>
      <PageHead title="Clinic" crumbs={[{ href: "/app", label: "Home" }, { label: "Clinic" }]}>
        <p className="muted">Clinic visits, allergies and medication consent. Medical detail is visible only to clinic staff and counselling notes only to the counsellor who wrote them; principals and owners do not see them. Every view is recorded.</p>
      </PageHead>
      {!clinic && !counsellor ? (
        <EmptyState title="Restricted to clinic and counselling staff">Your role can turn this module on or off, but cannot read medical or counselling records. Guardians are notified of clinic visits without clinical detail.</EmptyState>
      ) : (
        <>
          <Tabs tabs={tabs} active={tab} onChange={setTab} label="Clinic sections" />
          <div role="tabpanel" id={`panel-${tab}`} aria-labelledby={`tab-${tab}`} className="card">
            {tab === "today" && <Today />}
            {tab === "student" && <StudentRecord />}
            {tab === "counselling" && <Counselling />}
          </div>
        </>
      )}
    </>
  );
}

function Today() {
  const [day, setDay] = useState(() => new Date().toLocaleDateString("en-CA"));
  const book = useApi<{ visits: Visit[]; follow_ups: Visit[] }>(`/campus/clinic/visits?on_date=${day}`);
  const [student, setStudent] = useState<string | null>(null);
  const [f, setF] = useState({ complaint: "", first_aid: "", referral: "", notify_guardian: true, follow_up_on: "" });
  const [err, setErr] = useState<unknown>(null);
  const [msg, setMsg] = useState("");
  async function save(e: React.FormEvent) {
    e.preventDefault(); setErr(null);
    try {
      await api("/campus/clinic/visits", { body: { student_id: student, complaint: f.complaint, first_aid: f.first_aid || null, referral: f.referral || null, notify_guardian: f.notify_guardian, follow_up_on: f.follow_up_on || null } });
      setMsg(`Visit recorded${f.notify_guardian ? "; guardian notified without clinical detail" : ""}.`); setF({ complaint: "", first_aid: "", referral: "", notify_guardian: true, follow_up_on: "" }); setStudent(null); book.reload();
    } catch (x) { setErr(x); }
  }
  const list = (rows: Visit[]) => (
    <div className="table-wrap" tabIndex={0}><table className="data"><caption className="sr-only">Visits</caption>
      <thead><tr><th scope="col">Time</th><th scope="col">Student</th><th scope="col">Complaint</th><th scope="col">Care given</th><th scope="col">Guardian</th></tr></thead>
      <tbody>{rows.map((v) => (
        <tr key={v.id}><td>{formatDateTime(v.at)}</td><td>{v.student} <span className="meta">{v.admission_no}</span></td><td>{v.complaint}</td>
          <td>{v.first_aid ?? "—"}{v.referral ? <span className="meta"> · referred: {v.referral}</span> : null}</td><td>{v.guardian_notified ? "Notified" : "—"}</td></tr>))}
      </tbody></table></div>
  );
  return (
    <div className="stack">
      <section className="card stack" aria-labelledby="rv-h">
        <h2 id="rv-h" className="h4">Record a visit</h2>
        <StudentFinder selected={student} onPick={setStudent} />
        {student && <form className="stack" onSubmit={save}>
          <Field id="cv-c" label="Complaint" required>{(a) => <input {...a} className="input" required value={f.complaint} onChange={(e) => setF({ ...f, complaint: e.target.value })} />}</Field>
          <div className="grid-2">
            <Field id="cv-fa" label="First aid given">{(a) => <input {...a} className="input" value={f.first_aid} onChange={(e) => setF({ ...f, first_aid: e.target.value })} />}</Field>
            <Field id="cv-ref" label="Referred to">{(a) => <input {...a} className="input" value={f.referral} onChange={(e) => setF({ ...f, referral: e.target.value })} />}</Field>
            <Field id="cv-fu" label="Follow up on">{(a) => <input {...a} className="input" type="date" value={f.follow_up_on} onChange={(e) => setF({ ...f, follow_up_on: e.target.value })} />}</Field>
          </div>
          <label><input type="checkbox" checked={f.notify_guardian} onChange={(e) => setF({ ...f, notify_guardian: e.target.checked })} /> Tell the guardian the child visited the clinic</label>
          <div><button type="submit" className="btn btn-primary btn-sm">Save visit</button></div>
        </form>}
        {msg && <p role="status">{msg}</p>}
        {err ? <ApiErrorView error={err} /> : null}
      </section>
      <div className="filter-bar"><label htmlFor="cl-day">Day</label><input id="cl-day" className="input" type="date" style={{ width: "auto" }} value={day} onChange={(e) => setDay(e.target.value)} /></div>
      {book.loading ? <LoadingState /> : book.error ? <ApiErrorView error={book.error} /> : (
        <>
          {book.data!.follow_ups.length > 0 && <><h2 className="h4">Follow-ups due</h2>{list(book.data!.follow_ups)}</>}
          <h2 className="h4">Visits on {formatDate(day)}</h2>
          {book.data!.visits.length ? list(book.data!.visits) : <p className="meta">No visits recorded.</p>}
        </>
      )}
    </div>
  );
}

function StudentRecord() {
  const [student, setStudent] = useState<string | null>(null);
  const rec = useApi<Record_>(student ? `/campus/clinic/students/${student}` : null);
  const [al, setAl] = useState({ allergen: "", severity: "mild" });
  const [med, setMed] = useState({ medication: "", dosage: "", consent_by: "", valid_to: "" });
  const [err, setErr] = useState<unknown>(null);
  async function post(path: string, body: unknown, reset: () => void) {
    setErr(null);
    try { await api(`/campus/clinic/students/${student}/${path}`, { body }); reset(); rec.reload(); } catch (x) { setErr(x); }
  }
  return (
    <div className="stack">
      <StudentFinder selected={student} onPick={setStudent} />
      {err ? <ApiErrorView error={err} /> : null}
      {student && (rec.error ? <ApiErrorView error={rec.error} /> : !rec.data ? <LoadingState /> : rec.error ? <ApiErrorView error={rec.error} /> : (
        <div className="grid-2">
          <section className="card stack" aria-labelledby="al-h">
            <h2 id="al-h" className="h4">Allergies</h2>
            {rec.data!.allergies.length ? <ul className="bed-list">{rec.data!.allergies.map((a) => <li key={a.id}><StatusBadge status={a.severity} /> {a.allergen}</li>)}</ul> : <p className="meta">None recorded.</p>}
            <form className="filter-bar" onSubmit={(e) => { e.preventDefault(); post("allergies", al, () => setAl({ allergen: "", severity: "mild" })); }}>
              <label htmlFor="al-n">Allergen</label><input id="al-n" className="input" style={{ maxWidth: 180 }} required value={al.allergen} onChange={(e) => setAl({ ...al, allergen: e.target.value })} />
              <label htmlFor="al-s">Severity</label><select id="al-s" className="select" style={{ width: "auto" }} value={al.severity} onChange={(e) => setAl({ ...al, severity: e.target.value })}>{["mild", "moderate", "severe"].map((s) => <option key={s}>{s}</option>)}</select>
              <button type="submit" className="btn btn-ghost btn-sm">Add</button>
            </form>
          </section>
          <section className="card stack" aria-labelledby="md-h">
            <h2 id="md-h" className="h4">Medication with consent</h2>
            {rec.data!.medications.length ? <ul className="bed-list">{rec.data!.medications.map((m) => <li key={m.id}>{m.medication} · {m.dosage} <span className="meta">until {formatDate(m.valid_to)}</span></li>)}</ul> : <p className="meta">None current.</p>}
            <form className="stack" onSubmit={(e) => { e.preventDefault(); post("medications", med, () => setMed({ medication: "", dosage: "", consent_by: "", valid_to: "" })); }}>
              <div className="stack">
                <Field id="md-n" label="Medication" required>{(a) => <input {...a} className="input" required value={med.medication} onChange={(e) => setMed({ ...med, medication: e.target.value })} />}</Field>
                <Field id="md-d" label="Dosage" required>{(a) => <input {...a} className="input" required value={med.dosage} onChange={(e) => setMed({ ...med, dosage: e.target.value })} />}</Field>
                <Field id="md-c" label="Consent given by" required>{(a) => <input {...a} className="input" required value={med.consent_by} onChange={(e) => setMed({ ...med, consent_by: e.target.value })} />}</Field>
                <Field id="md-v" label="Valid until" required>{(a) => <input {...a} className="input" type="date" required value={med.valid_to} onChange={(e) => setMed({ ...med, valid_to: e.target.value })} />}</Field>
              </div>
              <div><button type="submit" className="btn btn-ghost btn-sm">Add medication</button></div>
            </form>
          </section>
          <section className="card" aria-labelledby="vh-h" style={{ gridColumn: "1 / -1" }}>
            <h2 id="vh-h" className="h4">Visit history</h2>
            {rec.data!.visits.length ? <ul className="bed-list">{rec.data!.visits.map((v) => <li key={v.id}><span className="meta">{formatDateTime(v.at)}</span> {v.complaint}{v.first_aid ? ` · ${v.first_aid}` : ""}{v.referral ? ` · referred: ${v.referral}` : ""}</li>)}</ul> : <p className="meta">No visits.</p>}
          </section>
        </div>
      ))}
    </div>
  );
}

function Counselling() {
  const [student, setStudent] = useState<string | null>(null);
  const notes = useApi<Note[]>(student ? `/campus/clinic/counselling/students/${student}/notes` : null);
  const [note, setNote] = useState("");
  const [followUp, setFollowUp] = useState("");
  const [err, setErr] = useState<unknown>(null);
  async function save(e: React.FormEvent) {
    e.preventDefault(); setErr(null);
    try { await api("/campus/clinic/counselling/notes", { body: { student_id: student, note, follow_up_on: followUp || null } }); setNote(""); setFollowUp(""); notes.reload(); } catch (x) { setErr(x); }
  }
  return (
    <div className="stack">
      <p className="meta">You see only the notes you wrote.</p>
      <StudentFinder selected={student} onPick={setStudent} />
      {err ? <ApiErrorView error={err} /> : null}
      {student && <>
        <form className="stack" onSubmit={save}>
          <Field id="cn-n" label="Session note" required>{(a) => <textarea {...a} className="input" rows={4} required value={note} onChange={(e) => setNote(e.target.value)} />}</Field>
          <Field id="cn-f" label="Follow up on">{(a) => <input {...a} className="input" type="date" value={followUp} onChange={(e) => setFollowUp(e.target.value)} />}</Field>
          <div><button type="submit" className="btn btn-primary btn-sm">Save note</button></div>
        </form>
        {notes.loading ? <LoadingState /> : !notes.data?.length ? <p className="meta">No earlier notes.</p> : <ul className="bed-list">{notes.data.map((n) => <li key={n.id}><span className="meta">{formatDateTime(n.at)}</span> {n.note}</li>)}</ul>}
      </>}
    </div>
  );
}

export default function Page() {
  return <ModuleGate slug="clinic"><Clinic /></ModuleGate>;
}
