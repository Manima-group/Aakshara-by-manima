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
type Structure = {
  edition: string;
  grades: { id: string; code: string; name: string; ordinal: number; board: string | null }[];
  departments: { id: string; code: string; name: string }[];
  programs: { id: string; code: string; name: string; semesters: number; credits_required: number }[];
  subjects: { id: string; code: string; name: string; credits: number; kind: string; semester: number | null }[];
};
type Section = { id: string; name: string; academic_year_id: string; campus_id: string; semester: number | null; capacity: number; enrolled: number };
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
  async function create(e: FormEvent) {
    e.preventDefault(); setErr(null);
    try { await api("/academics/years", { body: f }); setF({ code: "", start_date: "", end_date: "" }); y.reload(); } catch (x) { setErr(x); }
  }
  async function commit() {
    if (!change) return;
    try { await api(`/academics/years/${change.y.id}/status`, { body: { status: change.status, reason } }); y.reload(); } catch (x) { setErr(x); }
    setChange(null); setReason("");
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
  const [yearId, setYearId] = useState("");
  const secs = useApi<Section[]>(`/academics/sections${yearId ? `?academic_year_id=${yearId}` : ""}`);
  const campuses = useApi<Campus[]>("/institution/campuses");
  const [f, setF] = useState({ academic_year_id: "", campus_id: "", name: "", capacity: "40" });
  const [msg, setMsg] = useState("");
  const [err, setErr] = useState<unknown>(null);
  async function create(e: FormEvent) {
    e.preventDefault(); setErr(null); setMsg("");
    try { await api("/academics/sections", { body: { ...f, capacity: Number(f.capacity) } }); setMsg("Section created."); secs.reload(); } catch (x) { setErr(x); }
  }
  return (
    <div className="stack">
      <div className="filter-bar"><label htmlFor="sec-year">Academic year</label>
        <select id="sec-year" className="select" value={yearId} onChange={(e) => setYearId(e.target.value)}>
          <option value="">All years</option>{(years.data ?? []).map((y) => <option key={y.id} value={y.id}>{y.code}</option>)}
        </select></div>
      {err ? <ApiErrorView error={err} /> : null}
      {msg && <p role="status" className="badge badge-ok">{msg}</p>}
      {secs.loading ? <LoadingState /> : secs.error ? <ApiErrorView error={secs.error} onRetry={secs.reload} /> : !secs.data?.length ? <EmptyState title="No sections" /> : (
        <Table caption="Sections" head={["Section", "Semester", "Enrolled", "Capacity"]}>
          {secs.data.map((s) => <tr key={s.id}><td>{s.name}</td><td>{s.semester ?? "—"}</td><td>{s.enrolled}</td><td>{s.capacity}</td></tr>)}
        </Table>
      )}
      {admin && (
        <div className="grid-2">
          <form className="card" onSubmit={create} aria-labelledby="ns"><h3 id="ns" className="h3">Add section</h3>
            <Field id="s_year" label="Academic year" required>{(a) => <select {...a} className="select" value={f.academic_year_id} onChange={(e) => setF({ ...f, academic_year_id: e.target.value })}><option value="">Select</option>{(years.data ?? []).map((y) => <option key={y.id} value={y.id}>{y.code}</option>)}</select>}</Field>
            <Field id="s_campus" label="Campus" required>{(a) => <select {...a} className="select" value={f.campus_id} onChange={(e) => setF({ ...f, campus_id: e.target.value })}><option value="">Select</option>{(campuses.data ?? []).map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}</select>}</Field>
            <Field id="s_name" label="Name" required>{(a) => <input {...a} className="input" maxLength={40} value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} />}</Field>
            <Field id="s_cap" label="Capacity" required>{(a) => <input {...a} className="input" type="number" min={1} max={500} value={f.capacity} onChange={(e) => setF({ ...f, capacity: e.target.value })} />}</Field>
            <button className="btn btn-primary" type="submit">Add section</button>
          </form>
          <div className="card" aria-labelledby="nta"><h3 id="nta" className="h3">Assign teacher</h3>
            <p className="muted">Teacher assignment needs staff user ids, which the members API does not expose in this build. Use the API directly until the members endpoint returns user ids.</p>
          </div>
        </div>
      )}
    </div>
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
