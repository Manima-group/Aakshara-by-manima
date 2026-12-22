"use client";

import Link from "next/link";
import { useState } from "react";
import { ModuleGate } from "@/components/app/ModuleGate";
import { Field, PageHead, StatusBadge } from "@/design/components";
import { ApiErrorView, EmptyState, LoadingState } from "@/design/states";
import { api } from "@/lib/api";
import { useSession } from "@/lib/session";
import { useApi } from "@/lib/useApi";

type Course = { id: string; code: string; title: string; status: string; section: string | null; learners?: number; mine?: boolean; role: string };
type Year = { id: string; status: string };
type Sec = { id: string; name: string; enrolled: number };

function Courses() {
  const { caps } = useSession();
  const canAuthor = !!caps?.permissions.includes("lms.course.author");
  const list = useApi<Course[]>("/lms/courses");
  const [adding, setAdding] = useState(false);
  return (
    <>
      <PageHead title="Aakshara Learn" crumbs={[{ href: "/app", label: "Home" }, { label: "Aakshara Learn" }]}
        actions={canAuthor && !adding ? <button type="button" className="btn btn-primary btn-sm" onClick={() => setAdding(true)}>New course</button> : undefined}>
        <p className="muted">Online courses for each class: lessons, assignments, quizzes and a gradebook. A course reaches students only after someone other than its author reviews and publishes it, and grades are seen only once you publish them.</p>
      </PageHead>
      {adding && <NewCourse onDone={() => { setAdding(false); list.reload(); }} onCancel={() => setAdding(false)} />}
      <div className="card">
        {list.loading ? <LoadingState /> : list.error ? <ApiErrorView error={list.error} onRetry={list.reload} /> : !list.data?.length ? (
          <EmptyState title="No courses for your classes yet">{canAuthor ? "Start one with New course." : null}</EmptyState>
        ) : (
          <div className="table-wrap" tabIndex={0}><table className="data"><caption className="sr-only">Courses</caption>
            <thead><tr><th scope="col">Course</th><th scope="col">Class</th><th scope="col" className="num">Students</th><th scope="col">Status</th></tr></thead>
            <tbody>{list.data.map((c) => (
              <tr key={c.id}><td><Link href={`/app/lms/${c.id}`}>{c.title}</Link><div className="meta">{c.code}{c.mine ? " · you own this" : ""}</div></td>
                <td>{c.section ?? "—"}</td><td className="num">{c.learners ?? "—"}</td><td><StatusBadge status={c.status} /></td></tr>))}
            </tbody></table></div>
        )}
      </div>
    </>
  );
}

function NewCourse({ onDone, onCancel }: { onDone: () => void; onCancel: () => void }) {
  const years = useApi<Year[]>("/academics/years");
  const active = (years.data ?? []).find((y) => y.status === "active");
  const secs = useApi<Sec[]>(active ? `/academics/sections?academic_year_id=${active.id}` : null);
  const [f, setF] = useState({ code: "", title: "", section_id: "", assignment: "50" });
  const [err, setErr] = useState<unknown>(null);
  async function submit(e: React.FormEvent) {
    e.preventDefault(); setErr(null);
    const a = Number(f.assignment);
    try { await api("/lms/courses", { body: { code: f.code, title: f.title, section_id: f.section_id, category_weights: { assignment: a, quiz: 100 - a } } }); onDone(); } catch (x) { setErr(x); }
  }
  return (
    <form className="card stack" onSubmit={submit} aria-labelledby="nc-h">
      <h2 id="nc-h" style={{ fontSize: 16 }}>New course</h2>
      <div className="grid-2">
        <Field id="nc-title" label="Course title" required>{(a) => <input {...a} className="input" minLength={2} value={f.title} onChange={(e) => setF({ ...f, title: e.target.value })} />}</Field>
        <Field id="nc-code" label="Short code" required hint="Letters, numbers, - or _, e.g. SCI-6A">{(a) => <input {...a} className="input" pattern="[A-Za-z0-9_\-]{2,40}" value={f.code} onChange={(e) => setF({ ...f, code: e.target.value })} />}</Field>
        <Field id="nc-sec" label="Class" required>{(a) => <select {...a} className="input" value={f.section_id} onChange={(e) => setF({ ...f, section_id: e.target.value })}><option value="">Choose…</option>{(secs.data ?? []).filter((s) => s.enrolled > 0).map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}</select>}</Field>
        <Field id="nc-w" label="Assignments count for (%)" hint="Quizzes count for the rest.">{(a) => <input {...a} className="input" type="number" min={0} max={100} value={f.assignment} onChange={(e) => setF({ ...f, assignment: e.target.value })} />}</Field>
      </div>
      {err ? <ApiErrorView error={err} /> : null}
      <div className="btn-row"><button type="submit" className="btn btn-primary btn-sm">Create course</button><button type="button" className="btn btn-ghost btn-sm" onClick={onCancel}>Cancel</button></div>
    </form>
  );
}

export default function Page() {
  return <ModuleGate slug="lms"><Courses /></ModuleGate>;
}
