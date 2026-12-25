"use client";

import { useState, type FormEvent, type ReactNode } from "react";
import { ModuleGate } from "@/components/app/ModuleGate";
import { ConfirmDialog, Field, PageHead, StatusBadge, Tabs } from "@/design/components";
import { ApiErrorView, EmptyState, LoadingState } from "@/design/states";
import { api } from "@/lib/api";
import { formatDate } from "@/lib/format";
import { useSession } from "@/lib/session";
import { useApi } from "@/lib/useApi";

type Year = { id: string; code: string; start_date: string; end_date: string; status: string };
type Check = { clear: boolean; can_override: boolean; items: { key: string; label: string; status: string; detail: string }[] };
type Structure = {
  edition: string;
  grades: { id: string; code: string; name: string; ordinal: number; board: string | null }[];
  departments: { id: string; code: string; name: string }[];
  programs: { id: string; code: string; name: string; semesters: number; credits_required: number }[];
  subjects: { id: string; code: string; name: string; credits: number; kind: string; semester: number | null; grade_id: string | null; program_id: string | null }[];
};
type Section = { id: string; name: string; academic_year_id: string; campus_id: string; grade_id: string | null; program_id: string | null; semester: number | null; capacity: number; enrolled: number };
type Member = { id: string; user_id: string; name: string; email: string; roles: string[]; status: string };
type Assignment = { id: string; subject: string; subject_code: string; teacher: string; periods_per_week: number };
const TEACHING_ROLES = ["faculty", "hod", "principal", "campus_admin", "exam_controller", "institution_owner"];
type Campus = { id: string; code: string; name: string };

function Table({ caption, head, children }: { caption: string; head: string[]; children: ReactNode }) {
  return (
    <div className="table-wrap" tabIndex={0}><table className="data"><caption className="sr-only">{caption}</caption>
      <thead><tr>{head.map((h) => <th scope="col" key={h}>{h}</th>)}</tr></thead><tbody>{children}</tbody></table></div>
  );
}

function Years({ admin }: { admin: boolean }) {
  const y = useApi<Year[]>("/academics/years");
  const [f, setF] = useState({ code: "", start_date: "", end_date: "" });
  const [err, setErr] = useState<unknown>(null);
  const [change, setChange] = useState<{ y: Year; status: string } | null>(null);
  const [reason, setReason] = useState("");
  const [override, setOverride] = useState(false);
  const cl = useApi<Check>(change?.status === "locked" ? `/academics/years/${change.y.id}/closing-checklist` : null);
  async function create(e: FormEvent) {
    e.preventDefault(); setErr(null);
    try { await api("/academics/years", { body: f }); setF({ code: "", start_date: "", end_date: "" }); y.reload(); } catch (x) { setErr(x); }
  }
  async function commit() {
    if (!change) return;
    setErr(null);
    try { await api(`/academics/years/${change.y.id}/status`, { body: { status: change.status, reason, override_checklist: override } }); y.reload(); } catch (x) { setErr(x); }
    setChange(null); setReason(""); setOverride(false);
  }
  const next: Record<string, string[]> = { planned: ["active"], draft: ["active"], active: ["closing"], closing: ["locked"], locked: ["archived"] };
  return (
    <div className="stack">
      {err ? <ApiErrorView error={err} /> : null}
      {y.loading ? <LoadingState /> : y.error ? <ApiErrorView error={y.error} onRetry={y.reload} /> : !y.data?.length ? <EmptyState title="No academic years yet" /> : (
        <Table caption="Academic years" head={["Year", "Starts", "Ends", "Status", ...(admin ? ["Action"] : [])]}>
          {y.data.map((r) => (
            <tr key={r.id}><td>{r.code}</td><td>{formatDate(r.start_date)}</td><td>{formatDate(r.end_date)}</td><td><StatusBadge status={r.status} /></td>
              {admin && <td>{(next[r.status] ?? []).map((s) => <button key={s} className="btn btn-secondary btn-sm" onClick={() => setChange({ y: r, status: s })}>Move to {s}</button>)}</td>}</tr>
          ))}
        </Table>
      )}
      {admin && (
        <form onSubmit={create} aria-labelledby="ny"><h3 id="ny" className="h3">Add academic year</h3>
          <div className="form-grid">
            <Field id="y_code" label="Code" required hint="Format 2026-27">{(a) => <input {...a} className="input" pattern="\d{4}-\d{2}" value={f.code} onChange={(e) => setF({ ...f, code: e.target.value })} />}</Field>
            <Field id="y_start" label="Start date" required>{(a) => <input {...a} type="date" className="input" value={f.start_date} onChange={(e) => setF({ ...f, start_date: e.target.value })} />}</Field>
            <Field id="y_end" label="End date" required>{(a) => <input {...a} type="date" className="input" value={f.end_date} onChange={(e) => setF({ ...f, end_date: e.target.value })} />}</Field>
          </div>
          <button className="btn btn-primary" type="submit">Add year</button>
        </form>
      )}
      <ConfirmDialog open={!!change} title={`Move ${change?.y.code ?? ""} to ${change?.status ?? ""}?`} destructive={change?.status === "locked" || change?.status === "archived"}
        body="Locked years reject edits to sections and enrolments; reopening needs a separate approved window." confirmLabel="Change status" onCancel={() => setChange(null)} onConfirm={commit}>
        {change?.status === "locked" && (cl.loading ? <LoadingState /> : cl.data ? (
          <div className="stack">
            <strong>Closing checklist</strong>
            <ul className="clearance">{cl.data.items.map((i) => <li key={i.key} className={i.status}><StatusBadge status={i.status} /> <strong>{i.label}</strong> <span className="meta">{i.detail}</span></li>)}</ul>
            {!cl.data.clear && (cl.data.can_override
              ? <label className="check"><input type="checkbox" checked={override} onChange={(e) => setOverride(e.target.checked)} /> Lock anyway (owner only; explain why below)</label>
              : <p className="error-text">Finish the open items first, or ask the institution owner.</p>)}
          </div>) : null)}
        <Field id="ys_reason" label="Reason" required>{(a) => <textarea {...a} className="textarea" value={reason} onChange={(e) => setReason(e.target.value)} />}</Field>
      </ConfirmDialog>
    </div>
  );
}

function StructureView() {
  const s = useApi<Structure>("/academics/structure");
  if (s.loading) return <LoadingState />;
  if (s.error) return <ApiErrorView error={s.error} onRetry={s.reload} />;
  const d = s.data!;
  return (
    <div className="stack">
      {d.edition === "school" ? (
        <><h3 className="h3">Grades</h3>
          {d.grades.length ? <Table caption="Grades" head={["Code", "Name", "Order", "Board"]}>{d.grades.map((g) => <tr key={g.id}><td>{g.code}</td><td>{g.name}</td><td>{g.ordinal}</td><td>{g.board ?? "—"}</td></tr>)}</Table> : <EmptyState title="No grades configured" />}</>
      ) : (
        <><h3 className="h3">Departments</h3>
          {d.departments.length ? <Table caption="Departments" head={["Code", "Name"]}>{d.departments.map((g) => <tr key={g.id}><td>{g.code}</td><td>{g.name}</td></tr>)}</Table> : <EmptyState title="No departments" />}
          <h3 className="h3">Programmes</h3>
          {d.programs.length ? <Table caption="Programmes" head={["Code", "Name", "Semesters", "Credits required"]}>{d.programs.map((g) => <tr key={g.id}><td>{g.code}</td><td>{g.name}</td><td>{g.semesters}</td><td>{g.credits_required}</td></tr>)}</Table> : <EmptyState title="No programmes" />}</>
      )}
      <h3 className="h3">Subjects</h3>
      {d.subjects.length ? <Table caption="Subjects" head={["Code", "Name", "Kind", "Credits", "Semester"]}>{d.subjects.map((g) => <tr key={g.id}><td>{g.code}</td><td>{g.name}</td><td>{g.kind}</td><td>{g.credits}</td><td>{g.semester ?? "—"}</td></tr>)}</Table> : <EmptyState title="No subjects" />}
    </div>
  );
}

function Sections({ admin }: { admin: boolean }) {
  const years = useApi<Year[]>("/academics/years");
  const st = useApi<Structure>("/academics/structure");
  const campuses = useApi<Campus[]>("/institution/campuses");
  const [yearId, setYearId] = useState("");
  const secs = useApi<Section[]>(`/academics/sections${yearId ? `?academic_year_id=${yearId}` : ""}`);
  const college = st.data?.edition === "college";
  const grades = st.data?.grades ?? [];
  const programs = st.data?.programs ?? [];
  const placeOf = (s: Section) => s.grade_id ? grades.find((g) => g.id === s.grade_id)?.name ?? "—"
    : `${programs.find((p) => p.id === s.program_id)?.code ?? "—"}${s.semester ? ` · Sem ${s.semester}` : ""}`;
  const blank = { academic_year_id: "", campus_id: "", grade_id: "", program_id: "", semester: "", name: "", capacity: "40" };
  const [f, setF] = useState(blank);
  const [msg, setMsg] = useState("");
  const [err, setErr] = useState<unknown>(null);
  const prog = programs.find((p) => p.id === f.program_id);
  async function create(e: FormEvent) {
    e.preventDefault(); setErr(null); setMsg("");
    const body: Record<string, unknown> = { academic_year_id: f.academic_year_id || yearId, campus_id: f.campus_id, name: f.name.trim(), capacity: Number(f.capacity) };
    if (college) { body.program_id = f.program_id; body.semester = Number(f.semester); } else body.grade_id = f.grade_id;
    try {
      await api("/academics/sections", { body });
      setMsg(`Section ${f.name.trim()} created.`); setF({ ...blank, academic_year_id: f.academic_year_id, campus_id: f.campus_id }); secs.reload();
    } catch (x) { setErr(x); }
  }
  const yearSel = f.academic_year_id || yearId;
  return (
    <div className="stack">
      <div className="filter-bar"><label htmlFor="sec-year">Academic year</label>
        <select id="sec-year" className="select" value={yearId} onChange={(e) => setYearId(e.target.value)}>
          <option value="">All years</option>{(years.data ?? []).map((y) => <option key={y.id} value={y.id}>{y.code}</option>)}
        </select></div>
      {msg && <p role="status" className="badge badge-ok">{msg}</p>}
      {secs.loading ? <LoadingState /> : secs.error ? <ApiErrorView error={secs.error} onRetry={secs.reload} /> : !secs.data?.length ? <EmptyState title="No sections">{admin ? "Add the first section for this year below." : null}</EmptyState> : (
        <Table caption="Sections" head={["Section", college ? "Programme" : "Grade", "Enrolled", "Capacity"]}>
          {secs.data.map((s) => <tr key={s.id}><td>{s.name}</td><td>{placeOf(s)}</td><td>{s.enrolled}</td><td>{s.capacity}</td></tr>)}
        </Table>
      )}
      {admin && (
        <div className="grid-2">
          <form className="card" onSubmit={create} aria-labelledby="ns"><h3 id="ns" className="h3">Add section</h3>
            {err ? <ApiErrorView error={err} /> : null}
            <Field id="s_year" label="Academic year" required>{(a) => <select {...a} required className="select" value={yearSel} onChange={(e) => setF({ ...f, academic_year_id: e.target.value })}><option value="">Select</option>{(years.data ?? []).map((y) => <option key={y.id} value={y.id}>{y.code}</option>)}</select>}</Field>
            <Field id="s_campus" label="Campus" required>{(a) => <select {...a} required className="select" value={f.campus_id} onChange={(e) => setF({ ...f, campus_id: e.target.value })}><option value="">Select</option>{(campuses.data ?? []).map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}</select>}</Field>
            {college ? (<>
              <Field id="s_prog" label="Programme" required>{(a) => <select {...a} required className="select" value={f.program_id} onChange={(e) => setF({ ...f, program_id: e.target.value, semester: "" })}><option value="">Select</option>{programs.map((p) => <option key={p.id} value={p.id}>{p.code} — {p.name}</option>)}</select>}</Field>
              <Field id="s_sem" label="Semester" required>{(a) => <select {...a} required className="select" value={f.semester} onChange={(e) => setF({ ...f, semester: e.target.value })}><option value="">Select</option>{Array.from({ length: prog?.semesters ?? 0 }, (_, i) => <option key={i + 1} value={i + 1}>{i + 1}</option>)}</select>}</Field>
            </>) : (
              <Field id="s_grade" label="Grade / class" required hint={grades.length ? undefined : "Add grades first (Structure tab)."}>{(a) => <select {...a} required className="select" value={f.grade_id} onChange={(e) => setF({ ...f, grade_id: e.target.value })}><option value="">Select</option>{grades.map((g) => <option key={g.id} value={g.id}>{g.name}</option>)}</select>}</Field>
            )}
            <Field id="s_name" label="Section name" required hint="For example 7-A or A">{(a) => <input {...a} required className="input" maxLength={40} value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} />}</Field>
            <Field id="s_cap" label="Capacity" required>{(a) => <input {...a} required className="input" type="number" min={1} max={500} value={f.capacity} onChange={(e) => setF({ ...f, capacity: e.target.value })} />}</Field>
            <button className="btn btn-primary" type="submit">Add section</button>
          </form>
          <AssignTeacher sections={secs.data ?? []} structure={st.data ?? undefined} yearId={yearId} label={placeOf} />
        </div>
      )}
    </div>
  );
}

function AssignTeacher({ sections, structure, yearId, label }: { sections: Section[]; structure?: Structure; yearId: string; label: (s: Section) => string }) {
  const members = useApi<Member[]>("/institution/members");
  const [f, setF] = useState({ section_id: "", subject_id: "", user_id: "", periods: "4" });
  const [msg, setMsg] = useState("");
  const [err, setErr] = useState<unknown>(null);
  const sec = sections.find((s) => s.id === f.section_id);
  const list = useApi<Assignment[]>(f.section_id ? `/academics/teaching-assignments?section_id=${f.section_id}` : null);
  const subjects = (structure?.subjects ?? []).filter((s) => sec && (s.grade_id ? s.grade_id === sec.grade_id : s.program_id ? s.program_id === sec.program_id && (!s.semester || !sec.semester || s.semester === sec.semester) : true));
  const teachers = (members.data ?? []).filter((m) => m.status === "active" && m.roles.some((r) => TEACHING_ROLES.includes(r)));
  async function assign(e: FormEvent) {
    e.preventDefault(); setErr(null); setMsg("");
    if (!sec) return;
    try {
      await api("/academics/teaching-assignments", { body: { academic_year_id: sec.academic_year_id, section_id: sec.id, subject_id: f.subject_id, user_id: f.user_id, periods_per_week: Number(f.periods) } });
      setMsg("Teacher assigned."); setF({ ...f, subject_id: "", user_id: "" }); list.reload();
    } catch (x) { setErr(x); }
  }
  return (
    <form className="card" onSubmit={assign} aria-labelledby="nta"><h3 id="nta" className="h3">Assign teacher</h3>
      {!yearId && <p className="muted">Pick an academic year above to choose from its sections.</p>}
      {err ? <ApiErrorView error={err} /> : null}
      {msg && <p role="status" className="badge badge-ok">{msg}</p>}
      <Field id="ta_sec" label="Section" required>{(a) => <select {...a} required className="select" value={f.section_id} onChange={(e) => setF({ ...f, section_id: e.target.value, subject_id: "" })}><option value="">Select</option>{sections.map((s) => <option key={s.id} value={s.id}>{s.name} ({label(s)})</option>)}</select>}</Field>
      <Field id="ta_sub" label="Subject" required hint={sec && !subjects.length ? "No subjects for this grade or programme yet." : undefined}>{(a) => <select {...a} required className="select" value={f.subject_id} onChange={(e) => setF({ ...f, subject_id: e.target.value })}><option value="">Select</option>{subjects.map((s) => <option key={s.id} value={s.id}>{s.code} — {s.name}</option>)}</select>}</Field>
      <Field id="ta_user" label="Teacher" required>{(a) => <select {...a} required className="select" value={f.user_id} onChange={(e) => setF({ ...f, user_id: e.target.value })}><option value="">Select</option>{teachers.map((m) => <option key={m.user_id} value={m.user_id}>{m.name} ({m.email})</option>)}</select>}</Field>
      <Field id="ta_ppw" label="Periods per week" required>{(a) => <input {...a} required className="input" type="number" min={1} max={20} value={f.periods} onChange={(e) => setF({ ...f, periods: e.target.value })} />}</Field>
      <button className="btn btn-primary" type="submit" disabled={!sec}>Assign teacher</button>
      {sec && list.data && (list.data.length ? (
        <Table caption="Teachers in this section" head={["Subject", "Teacher", "Periods/week"]}>
          {list.data.map((t) => <tr key={t.id}><td>{t.subject_code} — {t.subject}</td><td>{t.teacher}</td><td>{t.periods_per_week}</td></tr>)}
        </Table>) : <p className="muted">No teachers assigned to {sec.name} yet.</p>)}
    </form>
  );
}

function Academics() {
  const { caps } = useSession();
  const admin = !!caps?.permissions.includes("academics.structure.administer");
  const [tab, setTab] = useState("years");
  return (
    <>
      <PageHead title="Academic structure" crumbs={[{ href: "/app", label: "Home" }, { label: "Academics" }]} />
      <Tabs label="Academic structure sections" active={tab} onChange={setTab} tabs={[{ id: "years", label: "Years" }, { id: "structure", label: "Structure" }, { id: "sections", label: "Sections & teachers" }]} />
      <div role="tabpanel" id={`panel-${tab}`} aria-labelledby={`tab-${tab}`} className="card">
        {tab === "years" && <Years admin={admin} />}
        {tab === "structure" && <StructureView />}
        {tab === "sections" && <Sections admin={admin} />}
      </div>
    </>
  );
}

export default function Page() {
  return <ModuleGate slug="academics"><Academics /></ModuleGate>;
}
