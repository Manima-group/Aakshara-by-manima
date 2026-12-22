"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState, type FormEvent } from "react";
import { ModuleGate } from "@/components/app/ModuleGate";
import { Field, PageHead, StatusBadge } from "@/design/components";
import { ApiErrorView, EmptyState, LoadingState } from "@/design/states";
import { api } from "@/lib/api";
import { formatDate, humanize } from "@/lib/format";
import { useSession } from "@/lib/session";
import { useApi } from "@/lib/useApi";

export type ExamSession = { id: string; name: string; exam_type: string; status: string; section_ids: string[]; publish_at: string | null; scheme_version_id: string; min_attendance_pct: number };
type Year = { id: string; code: string; status: string };
type Scheme = { id: string; code: string; version_no: number; rules: { components: { key: string; max: number }[]; pass_pct: number } };
type Sec = { id: string; name: string; academic_year_id: string; enrolled: number };
type Assign = { session_id: string; session: string; subject_id: string; subject: string | null; subject_code: string | null };

function Exams() {
  const { caps } = useSession();
  const can = (p: string) => !!caps?.permissions.includes(p);
  const list = useApi<ExamSession[]>(can("exams.exam.read") ? "/exams/sessions" : null);
  const mine = useApi<Assign[]>(can("exams.marks.enter") ? "/exams/marks/assignments" : null);
  const [creating, setCreating] = useState(false);
  return (
    <>
      <PageHead title="Examinations" crumbs={[{ href: "/app", label: "Home" }, { label: "Examinations" }]}>
        <p className="muted">Create an exam, add papers, register students, enter marks, moderate, approve (a different person) and publish results to students and parents.</p>
      </PageHead>
      {can("exams.marks.enter") && (
        <section className="card next-step" aria-labelledby="my-marks-h">
          <h2 id="my-marks-h" className="h3">My marks entry</h2>
          {mine.loading ? <LoadingState /> : mine.error ? <ApiErrorView error={mine.error} /> : !mine.data?.length ? <p className="meta">No exam is open for marks in your subjects right now.</p> : (
            <ul className="pick-list">
              {mine.data.map((a) => <li key={a.session_id + a.subject_id}><Link className="btn btn-primary btn-sm" href={`/app/exams/${a.session_id}/marks?subject=${a.subject_id}`}>{a.session}: {a.subject ?? a.subject_code}</Link></li>)}
            </ul>
          )}
        </section>
      )}
      {can("exams.exam.read") && (
        <section className="card stack" aria-labelledby="ex-h">
          <div className="filter-bar">
            <h2 id="ex-h" className="h3" style={{ margin: 0 }}>Exams</h2>
            {can("exams.exam.administer") && <button type="button" className="btn btn-primary" onClick={() => setCreating((v) => !v)}>{creating ? "Close form" : "New exam"}</button>}
          </div>
          {creating && <NewExam />}
          {list.loading ? <LoadingState /> : list.error ? <ApiErrorView error={list.error} onRetry={list.reload} /> : !list.data?.length ? <EmptyState title="No exams yet">Create one with New exam.</EmptyState> : (
            <div className="table-wrap" tabIndex={0}><table className="data"><caption className="sr-only">Exams</caption>
              <thead><tr><th scope="col">Exam</th><th scope="col">Type</th><th scope="col">Classes</th><th scope="col">Status</th><th scope="col">Results</th></tr></thead>
              <tbody>{list.data.map((s) => (
                <tr key={s.id}>
                  <td><Link href={`/app/exams/${s.id}`}>{s.name}</Link></td><td>{humanize(s.exam_type)}</td><td>{s.section_ids.length}</td>
                  <td><StatusBadge status={s.status} /></td><td>{s.publish_at ? formatDate(s.publish_at) : "—"}</td>
                </tr>))}
              </tbody></table></div>
          )}
        </section>
      )}
    </>
  );
}

function NewExam() {
  const router = useRouter();
  const years = useApi<Year[]>("/academics/years");
  const schemes = useApi<Scheme[]>("/exams/schemes");
  const secs = useApi<Sec[]>("/academics/sections");
  const [f, setF] = useState({ name: "", exam_type: "term", year: "", scheme: "", min: "75" });
  const [picked, setPicked] = useState<string[]>([]);
  const [err, setErr] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);
  if (years.loading || schemes.loading || secs.loading) return <LoadingState />;
  const year = f.year || years.data?.find((y) => y.status === "active")?.id || years.data?.[0]?.id || "";
  const inYear = (secs.data ?? []).filter((s) => s.academic_year_id === year);
  const latest = Object.values((schemes.data ?? []).reduce<Record<string, Scheme>>((a, s) => ({ ...a, [s.code]: s }), {}));
  async function submit(e: FormEvent) {
    e.preventDefault(); setErr(null); setBusy(true);
    try {
      let scheme = f.scheme;
      if (!scheme) scheme = (await api<{ id: string }>("/exams/schemes", { body: { code: `STD-${Date.now().toString(36).toUpperCase()}` } })).id;
      const s = await api<ExamSession>("/exams/sessions", { body: { academic_year_id: year, name: f.name.trim(), exam_type: f.exam_type, scheme_version_id: scheme, section_ids: picked, min_attendance_pct: Number(f.min) } });
      router.push(`/app/exams/${s.id}`);
    } catch (x) { setErr(x); setBusy(false); }
  }
  return (
    <form onSubmit={submit} className="card stack">
      <div className="form-grid">
        <Field id="ne-name" label="Exam name" required hint="For example: Term 1 2026-27">{(a) => <input {...a} className="input" value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} maxLength={120} />}</Field>
        <Field id="ne-type" label="Type">{(a) => <select {...a} className="select" value={f.exam_type} onChange={(e) => setF({ ...f, exam_type: e.target.value })}>{["term", "unit", "semester", "supplementary"].map((t) => <option key={t} value={t}>{humanize(t)}</option>)}</select>}</Field>
        <Field id="ne-year" label="Academic year">{(a) => <select {...a} className="select" value={year} onChange={(e) => { setF({ ...f, year: e.target.value }); setPicked([]); }}>{years.data?.map((y) => <option key={y.id} value={y.id}>{y.code} ({y.status})</option>)}</select>}</Field>
        <Field id="ne-scheme" label="Marking scheme" hint="Components, pass mark and grade bands">{(a) => (
          <select {...a} className="select" value={f.scheme} onChange={(e) => setF({ ...f, scheme: e.target.value })}>
            <option value="">Standard: internal 40 + external 60, pass 35%</option>
            {latest.map((s) => <option key={s.id} value={s.id}>{s.code} v{s.version_no}: {s.rules.components.map((c) => `${c.key} ${c.max}`).join(" + ")}</option>)}
          </select>)}</Field>
        <Field id="ne-min" label="Minimum attendance to sit (%)">{(a) => <input {...a} className="input" type="number" min={0} max={100} value={f.min} onChange={(e) => setF({ ...f, min: e.target.value })} />}</Field>
      </div>
      <fieldset className="stack">
        <legend>Classes taking this exam</legend>
        {!inYear.length ? <p className="meta">No classes in this academic year yet.</p> : (
          <div className="pick-list">
            {inYear.map((s) => (
              <label key={s.id} className="check"><input type="checkbox" checked={picked.includes(s.id)} onChange={(e) => setPicked((p) => e.target.checked ? [...p, s.id] : p.filter((x) => x !== s.id))} /> {s.name} <span className="meta">({s.enrolled})</span></label>
            ))}
          </div>
        )}
      </fieldset>
      {err ? <ApiErrorView error={err} /> : null}
      <div className="btn-row"><button type="submit" className="btn btn-primary" disabled={busy || !f.name.trim() || !picked.length}>{busy ? "Creating…" : "Create exam"}</button></div>
    </form>
  );
}

export default function Page() {
  return <ModuleGate slug="exams"><Exams /></ModuleGate>;
}
