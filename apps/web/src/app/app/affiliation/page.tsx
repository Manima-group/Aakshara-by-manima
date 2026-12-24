"use client";

import { type FormEvent, useState } from "react";
import { CsvImport } from "@/components/app/CsvImport";
import { ModuleGate } from "@/components/app/ModuleGate";
import { Field, PageHead, StatusBadge, Tabs } from "@/design/components";
import { ApiErrorView, EmptyState, LoadingState } from "@/design/states";
import { api } from "@/lib/api";
import { formatDate } from "@/lib/format";
import { useSession } from "@/lib/session";
import { useApi } from "@/lib/useApi";

type Uni = { id: string; code: string; name: string; affiliation_no: string | null; valid_until: string | null; expiring: boolean; expired: boolean };
type Prog = { program_id: string; code: string; name: string; enrolled: number; flags: string[];
  current: { university: string; approved_intake: number; approval_ref: string | null; valid_until: string; status: string } | null;
  history: { id: string; university: string; approved_intake: number; approval_ref: string | null; valid_from: string; valid_until: string; status: string }[] };
type Regs = { university: Uni; missing: number; students: { student_id: string; admission_no: string; name: string; section: string; semester: number | null; registration_no: string | null }[] };

const day = (iso: string | null) => (iso ? formatDate(`${iso}T00:00:00`) : "—");
const FLAG: Record<string, string> = { no_current_approval: "No current approval", expiring_soon: "Approval ends soon", over_intake: "More students than approved seats" };

function Affiliation() {
  const { caps } = useSession();
  const admin = !!caps?.permissions.includes("academics.affiliation.administer");
  const unis = useApi<Uni[]>("/academics/affiliation/universities");
  const [tab, setTab] = useState("programmes");
  return (
    <>
      <PageHead title="University affiliation" crumbs={[{ href: "/app", label: "Home" }, { label: "University affiliation" }]}>
        <p className="muted">Which university approves each programme, for how many seats and until when, and each student’s university registration number.</p>
      </PageHead>
      <Tabs tabs={[{ id: "programmes", label: "Programme approvals" }, { id: "registrations", label: "Student registrations" }, { id: "universities", label: "Universities" }]} active={tab} onChange={setTab} label="Affiliation views" />
      <div role="tabpanel" id={`panel-${tab}`} aria-labelledby={`tab-${tab}`} style={{ paddingTop: 12 }}>
        {unis.loading ? <LoadingState /> : unis.error ? <ApiErrorView error={unis.error} onRetry={unis.reload} /> : (
          <>
            {tab === "universities" && <Universities unis={unis.data ?? []} admin={admin} reload={unis.reload} />}
            {tab === "programmes" && <Programmes unis={unis.data ?? []} admin={admin} />}
            {tab === "registrations" && <Registrations unis={unis.data ?? []} admin={admin} />}
          </>
        )}
      </div>
    </>
  );
}

function Universities({ unis, admin, reload }: { unis: Uni[]; admin: boolean; reload: () => void }) {
  const [f, setF] = useState({ code: "", name: "", affiliation_no: "", affiliated_since: "", valid_until: "", contact: "" });
  const [err, setErr] = useState<unknown>(null);
  async function add(e: FormEvent) {
    e.preventDefault(); setErr(null);
    try {
      await api("/academics/affiliation/universities", { body: { code: f.code, name: f.name, affiliation_no: f.affiliation_no || null, affiliated_since: f.affiliated_since || null, valid_until: f.valid_until || null, contact: f.contact || null } });
      setF({ code: "", name: "", affiliation_no: "", affiliated_since: "", valid_until: "", contact: "" }); reload();
    } catch (x) { setErr(x); }
  }
  const set = (k: keyof typeof f) => (e: { target: { value: string } }) => setF({ ...f, [k]: e.target.value });
  return (
    <div className="grid-2">
      <section className="card">
        {!unis.length ? <EmptyState title="No universities yet" /> : (
          <ul className="item-list">{unis.map((u) => (
            <li key={u.id}><div><strong>{u.name}</strong> <span className="meta">· {u.code}</span>
              <div className="meta">Affiliation {u.affiliation_no ?? "—"} · valid until {day(u.valid_until)}</div>
              {u.expired ? <p className="error-text">Affiliation has ended. Renew it with the university.</p> : u.expiring ? <p className="next-step">Affiliation ends soon. Start the renewal.</p> : null}
            </div></li>))}
          </ul>
        )}
      </section>
      {admin && (
        <form className="card stack" aria-labelledby="un-h" onSubmit={add}>
          <h2 id="un-h" className="h3">Add a university</h2>
          <div className="form-grid">
            <Field id="un-c" label="Short code" required>{(a) => <input {...a} className="input" value={f.code} onChange={set("code")} />}</Field>
            <Field id="un-n" label="Name" required>{(a) => <input {...a} className="input" value={f.name} onChange={set("name")} />}</Field>
            <Field id="un-a" label="Affiliation number">{(a) => <input {...a} className="input" value={f.affiliation_no} onChange={set("affiliation_no")} />}</Field>
            <Field id="un-s" label="Affiliated since">{(a) => <input {...a} className="input" type="date" value={f.affiliated_since} onChange={set("affiliated_since")} />}</Field>
            <Field id="un-v" label="Valid until">{(a) => <input {...a} className="input" type="date" value={f.valid_until} onChange={set("valid_until")} />}</Field>
            <Field id="un-ct" label="Contact">{(a) => <input {...a} className="input" value={f.contact} onChange={set("contact")} />}</Field>
          </div>
          {err ? <ApiErrorView error={err} /> : null}
          <div className="btn-row"><button type="submit" className="btn btn-primary" disabled={f.code.length < 2 || f.name.length < 3}>Add university</button></div>
        </form>
      )}
    </div>
  );
}

function Programmes({ unis, admin }: { unis: Uni[]; admin: boolean }) {
  const list = useApi<Prog[]>("/academics/affiliation/programmes");
  const [f, setF] = useState({ program_id: "", university_id: "", approved_intake: "60", approval_ref: "", valid_from: "", valid_until: "" });
  const [err, setErr] = useState<unknown>(null);
  async function add(e: FormEvent) {
    e.preventDefault(); setErr(null);
    try {
      await api("/academics/affiliation/programmes", { body: { ...f, approved_intake: Number(f.approved_intake), approval_ref: f.approval_ref || null } });
      setF({ ...f, approval_ref: "", valid_from: "", valid_until: "" }); list.reload();
    } catch (x) { setErr(x); }
  }
  const set = (k: keyof typeof f) => (e: { target: { value: string } }) => setF({ ...f, [k]: e.target.value });
  if (list.loading) return <LoadingState />;
  if (list.error) return <ApiErrorView error={list.error} onRetry={list.reload} />;
  return (
    <div className="stack">
      {!list.data?.length ? <EmptyState title="No programmes">Add programmes in Academic structure first.</EmptyState> : (
        <div className="table-wrap" tabIndex={0}><table className="data"><caption className="sr-only">Programme approvals</caption>
          <thead><tr><th scope="col">Programme</th><th scope="col">University</th><th scope="col">Seats approved</th><th scope="col">Enrolled now</th><th scope="col">Valid until</th><th scope="col">Needs attention</th></tr></thead>
          <tbody>{list.data.map((p) => (
            <tr key={p.program_id}>
              <td><strong>{p.code}</strong><div className="meta">{p.name}</div></td>
              <td>{p.current ? <>{p.current.university}{p.current.approval_ref ? <div className="meta">{p.current.approval_ref}</div> : null}</> : "—"}</td>
              <td>{p.current?.approved_intake ?? "—"}</td>
              <td>{p.enrolled}</td>
              <td>{p.current ? <>{day(p.current.valid_until)} {p.current.status !== "approved" && <StatusBadge status={p.current.status} />}</> : "—"}</td>
              <td>{p.flags.length ? p.flags.map((x) => <div key={x} className="error-text">{FLAG[x] ?? x}</div>) : <span className="meta">None</span>}</td>
            </tr>))}
          </tbody></table></div>
      )}
      {admin && !!unis.length && !!list.data?.length && (
        <form className="card stack" aria-labelledby="pa-h" onSubmit={add}>
          <h2 id="pa-h" className="h3">Record an approval</h2>
          <div className="form-grid">
            <Field id="pa-p" label="Programme" required>{(a) => <select {...a} className="select" value={f.program_id} onChange={set("program_id")}><option value="">Choose</option>{list.data!.map((p) => <option key={p.program_id} value={p.program_id}>{p.code} · {p.name}</option>)}</select>}</Field>
            <Field id="pa-u" label="University" required>{(a) => <select {...a} className="select" value={f.university_id} onChange={set("university_id")}><option value="">Choose</option>{unis.map((u) => <option key={u.id} value={u.id}>{u.name}</option>)}</select>}</Field>
            <Field id="pa-i" label="Seats approved" required>{(a) => <input {...a} className="input" type="number" min={0} value={f.approved_intake} onChange={set("approved_intake")} />}</Field>
            <Field id="pa-r" label="Approval reference">{(a) => <input {...a} className="input" value={f.approval_ref} onChange={set("approval_ref")} />}</Field>
            <Field id="pa-f" label="Valid from" required>{(a) => <input {...a} className="input" type="date" value={f.valid_from} onChange={set("valid_from")} />}</Field>
            <Field id="pa-t" label="Valid until" required>{(a) => <input {...a} className="input" type="date" value={f.valid_until} onChange={set("valid_until")} />}</Field>
          </div>
          {err ? <ApiErrorView error={err} /> : null}
          <div className="btn-row"><button type="submit" className="btn btn-primary" disabled={!f.program_id || !f.university_id || !f.valid_from || !f.valid_until}>Save approval</button></div>
        </form>
      )}
    </div>
  );
}

function Registrations({ unis, admin }: { unis: Uni[]; admin: boolean }) {
  const [uni, setUni] = useState(unis[0]?.id ?? "");
  const [missing, setMissing] = useState(false);
  const regs = useApi<Regs>(uni ? `/academics/affiliation/registrations?university_id=${uni}${missing ? "&missing_only=true" : ""}` : null);
  const [edit, setEdit] = useState<Record<string, string>>({});
  const [err, setErr] = useState<unknown>(null);
  async function save(sid: string) {
    setErr(null);
    try { await api(`/academics/affiliation/students/${sid}/registration`, { method: "PUT", body: { university_id: uni, registration_no: edit[sid] } }); regs.reload(); } catch (x) { setErr(x); }
  }
  if (!unis.length) return <EmptyState title="Add a university first" />;
  return (
    <div className="stack">
      <div className="filter-bar">
        <label htmlFor="rg-u">University</label>
        <select id="rg-u" className="select" value={uni} onChange={(e) => setUni(e.target.value)}>{unis.map((u) => <option key={u.id} value={u.id}>{u.name}</option>)}</select>
        <label className="check"><input type="checkbox" checked={missing} onChange={(e) => setMissing(e.target.checked)} /> Only students without a number</label>
      </div>
      {err ? <ApiErrorView error={err} /> : null}
      {regs.loading ? <LoadingState /> : regs.error ? <ApiErrorView error={regs.error} onRetry={regs.reload} /> : regs.data && (
        <section className="card stack">
          <p className="meta">{regs.data.missing} student(s) still need a registration number.</p>
          {!regs.data.students.length ? <EmptyState title="No students to show" /> : (
            <div className="table-wrap" tabIndex={0}><table className="data"><caption className="sr-only">University registration numbers</caption>
              <thead><tr><th scope="col">Student</th><th scope="col">Class</th><th scope="col">Registration number</th></tr></thead>
              <tbody>{regs.data.students.map((s) => (
                <tr key={s.student_id}>
                  <td>{s.name}<div className="meta">{s.admission_no}</div></td>
                  <td>{s.section}{s.semester ? ` · sem ${s.semester}` : ""}</td>
                  <td>{admin ? (
                    <form className="filter-bar" onSubmit={(e) => { e.preventDefault(); save(s.student_id); }}>
                      <input className="input" aria-label={`Registration number for ${s.name}`} style={{ maxWidth: 200 }} value={edit[s.student_id] ?? s.registration_no ?? ""} onChange={(e) => setEdit({ ...edit, [s.student_id]: e.target.value })} />
                      <button type="submit" className="btn btn-ghost btn-sm" disabled={!(edit[s.student_id] ?? "").trim() || edit[s.student_id] === s.registration_no}>Save</button>
                    </form>
                  ) : (s.registration_no ?? <span className="meta">Not yet</span>)}</td>
                </tr>))}
              </tbody></table></div>
          )}
        </section>
      )}
      {admin && uni && (
        <section className="card" aria-labelledby="ri-h">
          <h2 id="ri-h" className="h3">Import registration numbers</h2>
          <CsvImport id="ri" path="/academics/affiliation/registrations/import" extra={{ university_id: uni }} applyLabel="Import numbers" onApplied={regs.reload}
            template={"admission_no,registration_no\nC-2026-001,DSU2026BSC0001"} summary={(r) => <>{String(r.updates)} number(s) to save.</>} />
        </section>
      )}
    </div>
  );
}

export default function Page() {
  return <ModuleGate slug="affiliation"><Affiliation /></ModuleGate>;
}
