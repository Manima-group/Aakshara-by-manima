"use client";

import { use, useState } from "react";
import { ModuleGate } from "@/components/app/ModuleGate";
import { Field, PageHead, StatusBadge, Tabs } from "@/design/components";
import { ApiErrorView, EmptyState, LoadingState } from "@/design/states";
import { api } from "@/lib/api";
import { formatDateTime, humanize } from "@/lib/format";
import { useSession } from "@/lib/session";
import { useApi } from "@/lib/useApi";

type Lesson = { id: string; lesson_key: string; title: string; kind: string; body: string | null; duration_s: number };
type Unit = { id: string; title: string; lessons: Lesson[] };
type Course = { id: string; code: string; title: string; status: string; role: string; versions?: { id: string; version_no: number; status: string }[]; outline?: Unit[]; category_weights: Record<string, number> };
type Outline = { version_no: number; status: string; units: Unit[] };
type Learner = { student_id: string; name: string; admission_no: string; status: string };
type Assignment = { id: string; title: string; max_marks: number; due_at: string; late_policy: string };
type Sub = { id: string; student: string; admission_no: string; attempt_no: number; status: string; is_late: boolean; marks: number | null; version: number; text: string | null; feedback: string | null; submitted_at: string | null };
type Quiz = { id: string; title: string; time_limit_s: number; attempts_allowed: number; questions: number; closes_at: string | null };
type GRow = { student_id: string; name: string | null; admission_no: string | null; items: { item_id: string; title: string | null; item_type: string; score: number | null; max_score: number; published: boolean }[]; weighted_pct_x100: number | null };

function CourseDetail({ id }: { id: string }) {
  const c = useApi<Course>(`/lms/courses/${id}`);
  const { caps } = useSession();
  const on = (f: string) => caps?.features[f]?.state === "enabled";
  const [tab, setTab] = useState("content");
  if (c.loading || !c.data) return c.error ? <ApiErrorView error={c.error} onRetry={c.reload} /> : <LoadingState />;
  const course = c.data;
  const teacher = course.role === "teacher";
  const tabs = [{ id: "content", label: "Lessons" }, ...(teacher ? [{ id: "students", label: "Students" }] : []),
    ...(on("lms.assignments") ? [{ id: "assignments", label: "Assignments" }] : []), ...(on("lms.quiz") ? [{ id: "quizzes", label: "Quizzes" }] : []),
    ...(teacher ? [{ id: "grades", label: "Gradebook" }] : [])];
  return (
    <>
      <PageHead title={course.title} crumbs={[{ href: "/app", label: "Home" }, { href: "/app/lms", label: "Aakshara Learn" }, { label: course.code }]}>
        <p className="muted"><StatusBadge status={course.status} /> {course.code} · assignments {course.category_weights.assignment ?? 0}% · quizzes {course.category_weights.quiz ?? 0}%</p>
      </PageHead>
      <Tabs tabs={tabs} active={tab} onChange={setTab} label="Course sections" />
      <div role="tabpanel" id={`panel-${tab}`} aria-labelledby={`tab-${tab}`} className="card stack">
        {tab === "content" && <Content course={course} onChange={c.reload} />}
        {tab === "students" && <Students id={id} />}
        {tab === "assignments" && <Assignments id={id} teacher={teacher} />}
        {tab === "quizzes" && <Quizzes id={id} />}
        {tab === "grades" && <Gradebook id={id} />}
      </div>
    </>
  );
}

function Content({ course, onChange }: { course: Course; onChange: () => void }) {
  const { caps } = useSession();
  const author = course.role === "teacher" && !!caps?.permissions.includes("lms.course.author");
  const draft = (course.versions ?? []).find((v) => v.status === "draft" || v.status === "review");
  const ol = useApi<Outline>(author && draft ? `/lms/courses/${course.id}/versions/${draft.id}/outline` : null);
  const [unit, setUnit] = useState("");
  const [lf, setLf] = useState({ unit_id: "", title: "", body: "" });
  const [err, setErr] = useState<unknown>(null);
  const [msg, setMsg] = useState<string | null>(null);
  const run = async (fn: () => Promise<unknown>, done: string) => { setErr(null); setMsg(null); try { await fn(); setMsg(done); ol.reload(); onChange(); } catch (x) { setErr(x); } };
  const units = draft ? ol.data?.units ?? [] : course.outline ?? [];
  const base = draft ? `/lms/courses/${course.id}/versions/${draft.id}` : "";
  return (
    <>
      {author && (
        <div className="filter-bar">
          {draft ? <span>Working on <strong>version {draft.version_no}</strong> <StatusBadge status={draft.status} /></span> : <span className="meta">Published content can&apos;t be edited in place.</span>}
          {!draft && <button type="button" className="btn btn-ghost btn-sm" onClick={() => run(() => api(`/lms/courses/${course.id}/versions`, { body: {} }), "New draft started from the published version.")}>Start a new version</button>}
          {draft?.status === "draft" && <button type="button" className="btn btn-primary btn-sm" onClick={() => run(() => api(`${base}/submit-review`, { body: {} }), "Sent for review. Someone else publishes it.")}>Send for review</button>}
          {draft?.status === "review" && <button type="button" className="btn btn-primary btn-sm" onClick={() => run(() => api(`${base}/publish`, { body: {} }), "Published. Students can see it now.")}>Review and publish</button>}
        </div>
      )}
      {msg && <p role="status" className="card next-step">{msg}</p>}
      {err ? <ApiErrorView error={err} /> : null}
      {draft && ol.loading ? <LoadingState /> : !units.length ? <EmptyState title="No lessons yet" /> : (
        <ol className="stack" style={{ paddingLeft: 20 }}>{units.map((u) => (
          <li key={u.id}><strong>{u.title}</strong>
            <ul className="item-list">{u.lessons.map((l) => <li key={l.id}><span style={{ flex: 1 }}>{l.title}</span><span className="meta">{humanize(l.kind)}{l.duration_s ? ` · ${Math.round(l.duration_s / 60)} min` : ""}</span></li>)}</ul>
            {!u.lessons.length && <p className="meta">No lessons in this unit yet.</p>}
          </li>))}
        </ol>
      )}
      {author && draft?.status === "draft" && (
        <div className="grid-2">
          <form className="card stack" aria-labelledby="au-h" onSubmit={(e) => { e.preventDefault(); run(() => api(`${base}/units`, { body: { title: unit, ordinal: units.length + 1 } }), "Unit added.").then(() => setUnit("")); }}>
            <h2 id="au-h" style={{ fontSize: 15 }}>Add a unit</h2>
            <Field id="au-title" label="Unit title" required>{(a) => <input {...a} className="input" value={unit} onChange={(e) => setUnit(e.target.value)} />}</Field>
            <div><button type="submit" className="btn btn-ghost btn-sm">Add unit</button></div>
          </form>
          {units.length > 0 && (
            <form className="card stack" aria-labelledby="al-h" onSubmit={(e) => {
              e.preventDefault();
              const key = lf.title.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "").slice(0, 50) || "lesson";
              const n = units.reduce((a, u) => a + u.lessons.length, 0) + 1;
              run(() => api(`${base}/lessons`, { body: { unit_id: lf.unit_id || units[0].id, lesson_key: `${key}-${n}`, title: lf.title, kind: "text", body: lf.body, ordinal: n } }), "Lesson added.").then(() => setLf({ ...lf, title: "", body: "" }));
            }}>
              <h2 id="al-h" style={{ fontSize: 15 }}>Add a reading lesson</h2>
              <Field id="al-unit" label="Unit">{(a) => <select {...a} className="input" value={lf.unit_id || units[0].id} onChange={(e) => setLf({ ...lf, unit_id: e.target.value })}>{units.map((u) => <option key={u.id} value={u.id}>{u.title}</option>)}</select>}</Field>
              <Field id="al-title" label="Lesson title" required>{(a) => <input {...a} className="input" value={lf.title} onChange={(e) => setLf({ ...lf, title: e.target.value })} />}</Field>
              <Field id="al-body" label="Text">{(a) => <textarea {...a} className="input" rows={4} value={lf.body} onChange={(e) => setLf({ ...lf, body: e.target.value })} />}</Field>
              <div><button type="submit" className="btn btn-ghost btn-sm">Add lesson</button></div>
            </form>
          )}
        </div>
      )}
    </>
  );
}

function Students({ id }: { id: string }) {
  const { caps } = useSession();
  const list = useApi<Learner[]>(`/lms/courses/${id}/roster`);
  const [msg, setMsg] = useState<string | null>(null);
  const [err, setErr] = useState<unknown>(null);
  async function sync() {
    setErr(null);
    try { const r = await api<{ added: number; withdrawn: number }>(`/lms/courses/${id}/roster/sync`, { body: {} }); setMsg(`Class list updated: ${r.added} added, ${r.withdrawn} removed.`); list.reload(); } catch (x) { setErr(x); }
  }
  return (
    <>
      <div className="filter-bar"><span className="meta">Students come from the class roll; update after admissions or transfers.</span>
        {caps?.permissions.includes("lms.enrollment.administer") && <button type="button" className="btn btn-ghost btn-sm" onClick={sync}>Update from class roll</button>}</div>
      {msg && <p role="status" className="card next-step">{msg}</p>}
      {err ? <ApiErrorView error={err} /> : null}
      {list.loading ? <LoadingState /> : list.error ? <ApiErrorView error={list.error} onRetry={list.reload} /> : !list.data?.length ? <EmptyState title="No students enrolled yet" /> : (
        <div className="table-wrap" tabIndex={0}><table className="data"><caption className="sr-only">Students</caption>
          <thead><tr><th scope="col">Student</th><th scope="col">Admission no.</th><th scope="col">Status</th></tr></thead>
          <tbody>{list.data.map((s) => <tr key={s.student_id}><td>{s.name}</td><td>{s.admission_no}</td><td><StatusBadge status={s.status} /></td></tr>)}</tbody>
        </table></div>
      )}
    </>
  );
}

function Assignments({ id, teacher }: { id: string; teacher: boolean }) {
  const { caps } = useSession();
  const list = useApi<Assignment[]>(`/lms/courses/${id}/assignments`);
  const [sel, setSel] = useState<string | null>(null);
  const [f, setF] = useState({ title: "", max: "20", due: "", policy: "penalty" });
  const [adding, setAdding] = useState(false);
  const [err, setErr] = useState<unknown>(null);
  async function add(e: React.FormEvent) {
    e.preventDefault(); setErr(null);
    try { await api(`/lms/courses/${id}/assignments`, { body: { title: f.title, max_marks: Number(f.max), due_at: `${f.due}:00+05:30`, late_policy: f.policy } }); setAdding(false); setF({ title: "", max: "20", due: "", policy: "penalty" }); list.reload(); } catch (x) { setErr(x); }
  }
  const canCreate = teacher && !!caps?.permissions.includes("lms.assignment.create");
  const canGrade = teacher && !!caps?.permissions.includes("lms.assignment.grade");
  return (
    <>
      {canCreate && !adding && <div><button type="button" className="btn btn-primary btn-sm" onClick={() => setAdding(true)}>New assignment</button></div>}
      {adding && (
        <form className="card stack" onSubmit={add} aria-labelledby="na-h">
          <h2 id="na-h" style={{ fontSize: 15 }}>New assignment</h2>
          <div className="grid-2">
            <Field id="na-title" label="Title" required>{(a) => <input {...a} className="input" minLength={2} value={f.title} onChange={(e) => setF({ ...f, title: e.target.value })} />}</Field>
            <Field id="na-max" label="Out of (marks)" required>{(a) => <input {...a} className="input" type="number" min={1} max={1000} value={f.max} onChange={(e) => setF({ ...f, max: e.target.value })} />}</Field>
            <Field id="na-due" label="Due" required>{(a) => <input {...a} className="input" type="datetime-local" value={f.due} onChange={(e) => setF({ ...f, due: e.target.value })} />}</Field>
            <Field id="na-late" label="Late work">{(a) => <select {...a} className="input" value={f.policy} onChange={(e) => setF({ ...f, policy: e.target.value })}><option value="penalty">Accept with 10% off</option><option value="accept">Accept in full</option><option value="reject">Do not accept</option></select>}</Field>
          </div>
          {err ? <ApiErrorView error={err} /> : null}
          <div className="btn-row"><button type="submit" className="btn btn-primary btn-sm">Create</button><button type="button" className="btn btn-ghost btn-sm" onClick={() => setAdding(false)}>Cancel</button></div>
        </form>
      )}
      {list.loading ? <LoadingState /> : list.error ? <ApiErrorView error={list.error} onRetry={list.reload} /> : !list.data?.length ? <EmptyState title="No assignments yet" /> : (
        <div className="table-wrap" tabIndex={0}><table className="data"><caption className="sr-only">Assignments</caption>
          <thead><tr><th scope="col">Assignment</th><th scope="col">Due</th><th scope="col" className="num">Out of</th></tr></thead>
          <tbody>{list.data.map((a) => <tr key={a.id}><td>{canGrade ? <button type="button" className="linklike" aria-expanded={sel === a.id} onClick={() => setSel(sel === a.id ? null : a.id)}>{a.title}</button> : a.title}</td><td>{formatDateTime(a.due_at)}</td><td className="num">{a.max_marks}</td></tr>)}</tbody>
        </table></div>
      )}
      {sel && list.data && <Submissions a={list.data.find((x) => x.id === sel)!} />}
    </>
  );
}

function Submissions({ a }: { a: Assignment }) {
  const list = useApi<Sub[]>(`/lms/assignments/${a.id}/submissions`);
  const [marks, setMarks] = useState<Record<string, { m: string; fb: string }>>({});
  const [err, setErr] = useState<unknown>(null);
  async function grade(s: Sub) {
    setErr(null);
    const v = marks[s.id] ?? { m: "", fb: "" };
    try { await api(`/lms/submissions/${s.id}/grade`, { body: { marks: Number(v.m), feedback: v.fb || null, version: s.version } }); list.reload(); } catch (x) { setErr(x); }
  }
  return (
    <section className="card stack" aria-labelledby="sb-h">
      <h2 id="sb-h" style={{ fontSize: 16, margin: 0 }}>{a.title}: work handed in</h2>
      <p className="meta">Marks stay hidden from students until you publish grades in the Gradebook.{a.late_policy === "penalty" ? " Late work loses 10% automatically." : ""}</p>
      {err ? <ApiErrorView error={err} /> : null}
      {list.loading || !list.data ? (list.error ? <ApiErrorView error={list.error} /> : <LoadingState />) : !list.data.length ? <p className="meta">Nothing handed in yet.</p> : (
        <ul className="item-list">{list.data.map((s) => (
          <li key={s.id}>
            <div style={{ flex: 1, minWidth: 260 }}><strong>{s.student}</strong> <span className="meta">{s.admission_no} · try {s.attempt_no}{s.submitted_at ? ` · ${formatDateTime(s.submitted_at)}` : ""}{s.is_late ? " · late" : ""}</span>
              {s.text && <p style={{ whiteSpace: "pre-wrap", margin: "4px 0" }}>{s.text}</p>}
              {s.marks !== null && <div className="meta">Marked {s.marks}/{a.max_marks}{s.feedback ? ` · “${s.feedback}”` : ""}</div>}</div>
            <StatusBadge status={s.status} />
            {s.status !== "returned" && (
              <form className="filter-bar" onSubmit={(e) => { e.preventDefault(); grade(s); }}>
                <label htmlFor={`gm-${s.id}`}>Marks</label>
                <input id={`gm-${s.id}`} className="input" style={{ maxWidth: 80 }} type="number" min={0} max={a.max_marks} required value={marks[s.id]?.m ?? ""} onChange={(e) => setMarks({ ...marks, [s.id]: { fb: marks[s.id]?.fb ?? "", m: e.target.value } })} />
                <label htmlFor={`gf-${s.id}`}>Feedback</label>
                <input id={`gf-${s.id}`} className="input" style={{ maxWidth: 240 }} value={marks[s.id]?.fb ?? ""} onChange={(e) => setMarks({ ...marks, [s.id]: { m: marks[s.id]?.m ?? "", fb: e.target.value } })} />
                <button type="submit" className="btn btn-primary btn-sm">{s.marks !== null ? "Re-mark" : "Mark"}</button>
              </form>
            )}
          </li>))}
        </ul>
      )}
    </section>
  );
}

type BankQ = { id: string; question_key: string; version_no: number; kind: string; prompt: string; options: string[]; answer: Record<string, unknown>; marks: number };
type QAttempt = { id: string; student: string | null; admission_no: string | null; attempt_no: number; status: string; auto_score: number | null; manual_score: number | null; max_score: number; answers: Record<string, unknown> | null };
const QKINDS = [{ v: "mcq", l: "One correct option" }, { v: "multi", l: "Several correct options" }, { v: "truefalse", l: "True or false" }, { v: "numeric", l: "Number" }, { v: "short", l: "Short answer" }, { v: "essay", l: "Long answer (teacher marks)" }];

function Quizzes({ id }: { id: string }) {
  const { caps } = useSession();
  const canBuild = !!caps?.permissions.includes("lms.quiz.create");
  const canGrade = !!caps?.permissions.includes("lms.quiz.grade");
  const list = useApi<Quiz[]>(`/lms/courses/${id}/quizzes`);
  const [mode, setMode] = useState<"list" | "bank" | "new">("list");
  const [marking, setMarking] = useState<Quiz | null>(null);
  if (marking) return <QuizMarking quiz={marking} onBack={() => setMarking(null)} />;
  if (mode === "bank") return <QuestionBank id={id} onBack={() => setMode("list")} />;
  if (mode === "new") return <NewQuiz id={id} onDone={() => { setMode("list"); list.reload(); }} onCancel={() => setMode("list")} />;
  return (
    <div className="stack">
      {canBuild && <div className="btn-row"><button type="button" className="btn btn-primary btn-sm" onClick={() => setMode("new")}>New quiz</button><button type="button" className="btn btn-ghost btn-sm" onClick={() => setMode("bank")}>Question bank</button></div>}
      {list.loading ? <LoadingState /> : list.error ? <ApiErrorView error={list.error} onRetry={list.reload} /> : !list.data?.length ? <EmptyState title="No quizzes yet">{canBuild ? "Add questions to the bank, then build a quiz from them." : null}</EmptyState> : (
        <div className="table-wrap" tabIndex={0}><table className="data"><caption className="sr-only">Quizzes</caption>
          <thead><tr><th scope="col">Quiz</th><th scope="col" className="num">Questions</th><th scope="col">Time limit</th><th scope="col">Tries</th><th scope="col">Closes</th>{canGrade && <th scope="col"><span className="sr-only">Actions</span></th>}</tr></thead>
          <tbody>{list.data.map((z) => <tr key={z.id}><td>{z.title}</td><td className="num">{z.questions}</td><td>{z.time_limit_s ? `${Math.round(z.time_limit_s / 60)} min` : "None"}</td><td>{z.attempts_allowed}</td><td>{z.closes_at ? formatDateTime(z.closes_at) : "—"}</td>
            {canGrade && <td><button type="button" className="btn btn-ghost btn-sm" onClick={() => setMarking(z)}>Answers</button></td>}</tr>)}</tbody>
        </table></div>
      )}
    </div>
  );
}

function QuestionBank({ id, onBack }: { id: string; onBack: () => void }) {
  const bank = useApi<BankQ[]>(`/lms/courses/${id}/questions`);
  const blank = { kind: "mcq", prompt: "", options: "", answer: "", tolerance: "0", marks: "1" };
  const [f, setF] = useState(blank);
  const [err, setErr] = useState<unknown>(null);
  const [msg, setMsg] = useState("");
  const opts = f.options.split("\n").map((o) => o.trim()).filter(Boolean);
  const choice = f.kind === "mcq" || f.kind === "multi";
  function answer(): Record<string, unknown> {
    if (f.kind === "multi") return { values: f.answer.split(",").map((x) => x.trim()).filter(Boolean) };
    if (f.kind === "numeric") return { value: Number(f.answer), tolerance: Number(f.tolerance || 0) };
    if (f.kind === "short") return { accepted: f.answer.split(",").map((x) => x.trim()).filter(Boolean) };
    if (f.kind === "essay") return {};
    return { value: f.answer };
  }
  async function add(e: React.FormEvent) {
    e.preventDefault(); setErr(null); setMsg("");
    const n = (bank.data?.length ?? 0) + 1;
    try {
      await api(`/lms/courses/${id}/questions`, { body: { question_key: `q${n}-${crypto.randomUUID().slice(0, 8)}`, kind: f.kind, prompt: f.prompt.trim(), options: f.kind === "truefalse" ? ["true", "false"] : choice ? opts : [], answer: answer(), marks: Number(f.marks) } });
      setMsg("Question added to the bank."); setF({ ...blank, kind: f.kind }); bank.reload();
    } catch (x) { setErr(x); }
  }
  const answerOk = f.kind === "essay" || (f.kind === "truefalse" ? !!f.answer : f.kind === "mcq" ? opts.includes(f.answer) : f.kind === "multi" ? f.answer.split(",").map((x) => x.trim()).filter(Boolean).every((x) => opts.includes(x)) && !!f.answer.trim() : f.answer.trim() !== "");
  return (
    <div className="grid-2">
      <form className="card stack" aria-labelledby="qb-new" onSubmit={add}>
        <h2 id="qb-new" className="h3">Add a question</h2>
        <Field id="qb-kind" label="Kind" required>{(a) => <select {...a} className="select" value={f.kind} onChange={(e) => setF({ ...f, kind: e.target.value, answer: "" })}>{QKINDS.map((k) => <option key={k.v} value={k.v}>{k.l}</option>)}</select>}</Field>
        <Field id="qb-prompt" label="Question" required>{(a) => <textarea {...a} className="input" rows={3} maxLength={5000} value={f.prompt} onChange={(e) => setF({ ...f, prompt: e.target.value })} />}</Field>
        {choice && <Field id="qb-opts" label="Options" hint="One option per line, at least two" required>{(a) => <textarea {...a} className="input" rows={4} value={f.options} onChange={(e) => setF({ ...f, options: e.target.value })} />}</Field>}
        {f.kind === "mcq" && <Field id="qb-ans" label="Correct option" required>{(a) => <select {...a} className="select" value={f.answer} onChange={(e) => setF({ ...f, answer: e.target.value })}><option value="">Choose</option>{opts.map((o) => <option key={o} value={o}>{o}</option>)}</select>}</Field>}
        {f.kind === "truefalse" && <Field id="qb-ans" label="Correct answer" required>{(a) => <select {...a} className="select" value={f.answer} onChange={(e) => setF({ ...f, answer: e.target.value })}><option value="">Choose</option><option value="true">True</option><option value="false">False</option></select>}</Field>}
        {f.kind === "multi" && <Field id="qb-ans" label="Correct options" hint="Comma-separated, exactly as written above" required>{(a) => <input {...a} className="input" value={f.answer} onChange={(e) => setF({ ...f, answer: e.target.value })} />}</Field>}
        {f.kind === "numeric" && <div className="form-grid">
          <Field id="qb-ans" label="Correct number" required>{(a) => <input {...a} className="input" type="number" step="any" value={f.answer} onChange={(e) => setF({ ...f, answer: e.target.value })} />}</Field>
          <Field id="qb-tol" label="Allowed difference">{(a) => <input {...a} className="input" type="number" min={0} step="any" value={f.tolerance} onChange={(e) => setF({ ...f, tolerance: e.target.value })} />}</Field></div>}
        {f.kind === "short" && <Field id="qb-ans" label="Accepted answers" hint="Comma-separated; capital letters and spaces at the ends are ignored" required>{(a) => <input {...a} className="input" value={f.answer} onChange={(e) => setF({ ...f, answer: e.target.value })} />}</Field>}
        <Field id="qb-marks" label="Marks" required>{(a) => <input {...a} className="input" type="number" min={1} max={100} value={f.marks} onChange={(e) => setF({ ...f, marks: e.target.value })} style={{ maxWidth: 120 }} />}</Field>
        {err ? <ApiErrorView error={err} /> : null}
        {msg && <p role="status" className="next-step">{msg}</p>}
        <div className="btn-row"><button type="submit" className="btn btn-primary btn-sm" disabled={!f.prompt.trim() || !answerOk || (choice && opts.length < 2)}>Add question</button><button type="button" className="btn btn-ghost btn-sm" onClick={onBack}>Back to quizzes</button></div>
      </form>
      <section className="card" aria-labelledby="qb-list">
        <h2 id="qb-list" className="h3">Question bank</h2>
        {bank.loading ? <LoadingState /> : bank.error ? <ApiErrorView error={bank.error} onRetry={bank.reload} /> : !bank.data?.length ? <p className="meta">No questions yet.</p> : (
          <ol className="item-list">{bank.data.map((q) => <li key={q.id}><span dangerouslySetInnerHTML={{ __html: q.prompt }} /><div className="meta">{QKINDS.find((k) => k.v === q.kind)?.l} · {q.marks} mark{q.marks === 1 ? "" : "s"}{q.options.length ? ` · ${q.options.join(" / ")}` : ""}</div></li>)}</ol>
        )}
      </section>
    </div>
  );
}

function NewQuiz({ id, onDone, onCancel }: { id: string; onDone: () => void; onCancel: () => void }) {
  const bank = useApi<BankQ[]>(`/lms/courses/${id}/questions`);
  const [f, setF] = useState({ title: "", minutes: "15", tries: "1", randomize: true, opens: "", closes: "", release: "" });
  const [pick, setPick] = useState<string[]>([]);
  const [err, setErr] = useState<unknown>(null);
  const iso = (v: string) => (v ? `${v}:00+05:30` : null);
  async function save(e: React.FormEvent) {
    e.preventDefault(); setErr(null);
    try {
      await api(`/lms/courses/${id}/quizzes`, { body: { title: f.title.trim(), question_keys: pick, time_limit_s: Number(f.minutes) * 60, attempts_allowed: Number(f.tries), randomize: f.randomize, opens_at: iso(f.opens), closes_at: iso(f.closes), answers_release_at: iso(f.release) } });
      onDone();
    } catch (x) { setErr(x); }
  }
  const total = (bank.data ?? []).filter((q) => pick.includes(q.question_key)).reduce((n, q) => n + q.marks, 0);
  return (
    <form className="card stack" aria-labelledby="nq-h" onSubmit={save}>
      <h2 id="nq-h" className="h3">New quiz</h2>
      <div className="form-grid">
        <Field id="nq-title" label="Title" required>{(a) => <input {...a} className="input" maxLength={200} value={f.title} onChange={(e) => setF({ ...f, title: e.target.value })} />}</Field>
        <Field id="nq-min" label="Time limit (minutes)" required>{(a) => <input {...a} className="input" type="number" min={1} max={240} value={f.minutes} onChange={(e) => setF({ ...f, minutes: e.target.value })} />}</Field>
        <Field id="nq-tries" label="Tries allowed" required>{(a) => <input {...a} className="input" type="number" min={1} max={10} value={f.tries} onChange={(e) => setF({ ...f, tries: e.target.value })} />}</Field>
        <Field id="nq-open" label="Opens" hint="Blank opens it now">{(a) => <input {...a} className="input" type="datetime-local" value={f.opens} onChange={(e) => setF({ ...f, opens: e.target.value })} />}</Field>
        <Field id="nq-close" label="Closes">{(a) => <input {...a} className="input" type="datetime-local" value={f.closes} onChange={(e) => setF({ ...f, closes: e.target.value })} />}</Field>
        <Field id="nq-rel" label="Show correct answers from" hint="Blank keeps them hidden">{(a) => <input {...a} className="input" type="datetime-local" value={f.release} onChange={(e) => setF({ ...f, release: e.target.value })} />}</Field>
      </div>
      <label className="check"><input type="checkbox" checked={f.randomize} onChange={(e) => setF({ ...f, randomize: e.target.checked })} /> Shuffle question order for each student</label>
      <fieldset className="stack"><legend>Questions ({pick.length} chosen, {total} marks)</legend>
        {bank.loading ? <LoadingState /> : !bank.data?.length ? <p className="meta">The question bank is empty. Add questions first.</p> : bank.data.map((q) => (
          <label key={q.id} className="check"><input type="checkbox" checked={pick.includes(q.question_key)} onChange={(e) => setPick(e.target.checked ? [...pick, q.question_key] : pick.filter((k) => k !== q.question_key))} /> <span dangerouslySetInnerHTML={{ __html: q.prompt }} /> <span className="meta">({q.marks})</span></label>))}
      </fieldset>
      {err ? <ApiErrorView error={err} /> : null}
      <div className="btn-row"><button type="submit" className="btn btn-primary btn-sm" disabled={f.title.trim().length < 2 || !pick.length}>Create quiz</button><button type="button" className="btn btn-ghost btn-sm" onClick={onCancel}>Cancel</button></div>
    </form>
  );
}

function QuizMarking({ quiz, onBack }: { quiz: Quiz; onBack: () => void }) {
  const list = useApi<QAttempt[]>(`/lms/quizzes/${quiz.id}/attempts`);
  const [v, setV] = useState<Record<string, string>>({});
  const [err, setErr] = useState<unknown>(null);
  async function grade(a: QAttempt) {
    setErr(null);
    try { await api(`/lms/attempts/${a.id}/grade`, { body: { manual_score: Number(v[a.id] ?? 0) } }); list.reload(); } catch (x) { setErr(x); }
  }
  return (
    <div className="stack">
      <div className="btn-row"><button type="button" className="btn btn-ghost btn-sm" onClick={onBack}>Back to quizzes</button></div>
      <h2 className="h3">{quiz.title}: answers</h2>
      {err ? <ApiErrorView error={err} /> : null}
      {list.loading ? <LoadingState /> : list.error ? <ApiErrorView error={list.error} onRetry={list.reload} /> : !list.data?.length ? <EmptyState title="No one has taken this quiz yet" /> : (
        <div className="table-wrap" tabIndex={0}><table className="data"><caption className="sr-only">Quiz attempts</caption>
          <thead><tr><th scope="col">Student</th><th scope="col">Try</th><th scope="col">Status</th><th scope="col" className="num">Auto-marked</th><th scope="col">Teacher marks</th></tr></thead>
          <tbody>{list.data.map((a) => <tr key={a.id}><td>{a.student ?? "—"}<div className="meta">{a.admission_no}</div></td><td>{a.attempt_no}</td><td><StatusBadge status={a.status} /></td><td className="num">{a.auto_score ?? "—"}/{a.max_score}</td>
            <td>{a.status === "submitted" ? (
              <form className="btn-row" onSubmit={(e) => { e.preventDefault(); grade(a); }}>
                <label htmlFor={`qm-${a.id}`} className="sr-only">Marks for written answers, {a.student}</label>
                <input id={`qm-${a.id}`} className="input" type="number" min={0} max={a.max_score - (a.auto_score ?? 0)} style={{ maxWidth: 90 }} value={v[a.id] ?? ""} onChange={(e) => setV({ ...v, [a.id]: e.target.value })} />
                <button type="submit" className="btn btn-primary btn-sm" disabled={v[a.id] === undefined || v[a.id] === ""}>Save</button>
              </form>) : a.manual_score != null ? a.manual_score : "—"}</td></tr>)}</tbody>
        </table></div>
      )}
    </div>
  );
}

function Gradebook({ id }: { id: string }) {
  const { caps } = useSession();
  const g = useApi<GRow[]>(`/lms/courses/${id}/gradebook`);
  const [msg, setMsg] = useState<string | null>(null);
  const [err, setErr] = useState<unknown>(null);
  async function publish() {
    setErr(null);
    try { const r = await api<{ published: number }>(`/lms/courses/${id}/grades/publish`, { body: {} }); setMsg(r.published ? `${r.published} mark${r.published === 1 ? "" : "s"} published to students and parents.` : "Everything is already published."); g.reload(); } catch (x) { setErr(x); }
  }
  if (g.loading || !g.data) return g.error ? <ApiErrorView error={g.error} onRetry={g.reload} /> : <LoadingState />;
  const items = Array.from(new Map(g.data.flatMap((r) => r.items).map((i) => [i.item_id, i])).values());
  const unpublished = g.data.some((r) => r.items.some((i) => !i.published));
  return (
    <>
      <div className="filter-bar">
        {caps?.permissions.includes("lms.gradebook.publish") && <button type="button" className="btn btn-primary btn-sm" disabled={!unpublished} onClick={publish}>Publish marks</button>}
        {g.data.length > 0 && <span className="meta">{unpublished ? "Some marks are not yet visible to students." : "All marks are visible to students."}</span>}
      </div>
      {msg && <p role="status" className="card next-step">{msg}</p>}
      {err ? <ApiErrorView error={err} /> : null}
      {!g.data.length ? <EmptyState title="No marks yet" /> : (
        <div className="table-wrap" tabIndex={0}><table className="data"><caption className="sr-only">Gradebook</caption>
          <thead><tr><th scope="col">Student</th>{items.map((i) => <th key={i.item_id} scope="col" className="num">{i.title ?? humanize(i.item_type)}<div className="meta">/{i.max_score}</div></th>)}<th scope="col" className="num">Overall</th></tr></thead>
          <tbody>{g.data.map((r) => (
            <tr key={r.student_id}><td>{r.name}<div className="meta">{r.admission_no}</div></td>
              {items.map((i) => { const x = r.items.find((y) => y.item_id === i.item_id); return <td key={i.item_id} className="num">{x?.score ?? "—"}{x && !x.published ? <span className="meta"> (hidden)</span> : null}</td>; })}
              <td className="num"><strong>{r.weighted_pct_x100 != null ? `${(r.weighted_pct_x100 / 100).toFixed(1)}%` : "—"}</strong></td></tr>))}
          </tbody></table></div>
      )}
    </>
  );
}

export default function Page({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  return <ModuleGate slug="lms"><CourseDetail id={id} /></ModuleGate>;
}
