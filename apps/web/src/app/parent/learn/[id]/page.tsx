"use client";

import { use, useCallback, useEffect, useRef, useState } from "react";
import { PageHead, Tabs } from "@/design/components";
import { ApiErrorView, DeniedState, EmptyState, LoadingState } from "@/design/states";
import { api, ApiError } from "@/lib/api";
import { formatDateTime, humanize } from "@/lib/format";
import { useSession } from "@/lib/session";
import { useApi } from "@/lib/useApi";

type Lesson = { id: string; lesson_key: string; title: string; kind: string; body: string | null; external_url: string | null; duration_s: number | null; prerequisite_key: string | null };
type Unit = { id: string; title: string; outcomes: string[] | null; lessons: Lesson[] };
type Course = { id: string; code: string; title: string; description: string | null; outline?: Unit[] };
type Prog = { position_s: number; completed: boolean; version: number };
type Resume = { lesson_key: string | null; completed_lessons: number; total_lessons: number; progress: Record<string, Prog> };
type Assignment = { id: string; title: string; instructions: string | null; max_marks: number; due_at: string; late_policy: string };
type MySub = { id?: string; status: string; version?: number; text?: string | null; marks: number | null; feedback: string | null };
type Quiz = { id: string; title: string; time_limit_s: number; attempts_allowed: number; questions: number; opens_at: string | null; closes_at: string | null; my_attempts: { id: string; attempt_no: number; status: string }[] };
type Q = { id: string; kind: string; prompt: string; options: string[]; marks: number; answer?: unknown };
type Attempt = { id: string; status: string; attempt_no: number; version: number; remaining_s: number; questions: Q[]; draft_answers: Record<string, unknown>; answers_released: boolean; score?: number | null };
type Grades = { items: { item_type: string; item_id: string; title: string | null; score: number; max_score: number }[]; weighted_pct_x100: number | null };

function Learn({ id }: { id: string }) {
  const { caps } = useSession();
  const on = (f: string) => caps?.features[f]?.state === "enabled";
  const course = useApi<Course>(`/lms/courses/${id}`);
  const tabs = [
    { id: "lessons", label: "Lessons" },
    ...(on("lms.assignments") ? [{ id: "assignments", label: "Assignments" }] : []),
    ...(on("lms.quiz") ? [{ id: "quizzes", label: "Quizzes" }] : []),
    { id: "grades", label: "My marks" },
  ];
  const [tab, setTab] = useState("lessons");
  if (course.loading) return <LoadingState />;
  if (course.error) return <ApiErrorView error={course.error} onRetry={course.reload} />;
  const c = course.data!;
  return (
    <>
      <PageHead title={c.title} crumbs={[{ href: "/parent", label: "My records" }, { href: "/parent/learn", label: "My courses" }, { label: c.code }]}>
        {c.description && <p className="muted">{c.description}</p>}
      </PageHead>
      <section className="card">
        <Tabs tabs={tabs} active={tab} onChange={setTab} label="Course sections" />
        <div role="tabpanel" id={`panel-${tab}`} aria-labelledby={`tab-${tab}`} style={{ paddingTop: 12 }}>
          {tab === "lessons" && <Lessons id={id} units={c.outline ?? []} />}
          {tab === "assignments" && <Assignments id={id} />}
          {tab === "quizzes" && <Quizzes id={id} />}
          {tab === "grades" && <MyGrades id={id} />}
        </div>
      </section>
    </>
  );
}

function Lessons({ id, units }: { id: string; units: Unit[] }) {
  const r = useApi<Resume>(`/lms/courses/${id}/resume`);
  const [open, setOpen] = useState<string | null>(null);
  const [err, setErr] = useState<unknown>(null);
  const current = open ?? r.data?.lesson_key ?? null;
  async function complete(le: Lesson) {
    setErr(null);
    const p = r.data?.progress[le.lesson_key];
    try {
      await api(`/lms/courses/${id}/progress`, { body: { lesson_key: le.lesson_key, position_s: le.duration_s ?? 0, completed: true, version: p?.version ?? null, op_id: `done-${le.lesson_key}-${p?.version ?? 0}` } });
      r.reload();
    } catch (x) { setErr(x); }
  }
  if (!units.length) return <EmptyState title="No lessons yet" />;
  if (r.loading) return <LoadingState />;
  if (r.error) return <ApiErrorView error={r.error} onRetry={r.reload} />;
  const prog = r.data!.progress;
  const done = (k: string | null) => !!(k && prog[k]?.completed);
  return (
    <div className="stack">
      <p className="meta">{r.data!.completed_lessons} of {r.data!.total_lessons} lessons done.</p>
      {err ? <ApiErrorView error={err} /> : null}
      {units.map((u) => (
        <section key={u.id} aria-labelledby={`u-${u.id}`}>
          <h2 id={`u-${u.id}`} className="h3">{u.title}</h2>
          <ul className="item-list">{u.lessons.map((le) => {
            const locked = !!le.prerequisite_key && !done(le.prerequisite_key);
            return (
              <li key={le.id}>
                <button type="button" className="btn btn-ghost btn-sm" aria-expanded={current === le.lesson_key} disabled={locked} onClick={() => setOpen(current === le.lesson_key ? "" : le.lesson_key)}>
                  {done(le.lesson_key) ? "✓ " : ""}{le.title}
                </button>
                {locked && <span className="meta"> · finish the earlier lesson first</span>}
                {current === le.lesson_key && !locked && (
                  <div className="stack" style={{ marginTop: 8 }}>
                    {le.body && <div className="notice-body" dangerouslySetInnerHTML={{ __html: le.body }} />}
                    {le.external_url && <p><a href={le.external_url} target="_blank" rel="noopener noreferrer">Open the lesson material</a></p>}
                    {!done(le.lesson_key) && <div className="btn-row"><button type="button" className="btn btn-primary btn-sm" onClick={() => complete(le)}>Mark as done</button></div>}
                  </div>
                )}
              </li>
            );
          })}</ul>
        </section>
      ))}
    </div>
  );
}

function Assignments({ id }: { id: string }) {
  const list = useApi<Assignment[]>(`/lms/courses/${id}/assignments`);
  if (list.loading) return <LoadingState />;
  if (list.error) return <ApiErrorView error={list.error} onRetry={list.reload} />;
  if (!list.data?.length) return <EmptyState title="No assignments yet" />;
  return <ul className="item-list">{list.data.map((a) => <AssignmentRow key={a.id} a={a} />)}</ul>;
}

function AssignmentRow({ a }: { a: Assignment }) {
  const sub = useApi<MySub>(`/lms/assignments/${a.id}/my-submission`);
  const [text, setText] = useState<string | null>(null);
  const [msg, setMsg] = useState("");
  const [err, setErr] = useState<unknown>(null);
  const s = sub.data;
  const editable = s && (s.status === "not_started" || s.status === "draft" || s.status === "returned");
  const value = text ?? s?.text ?? "";
  async function save(andSubmit: boolean) {
    setErr(null); setMsg("");
    try {
      await api(`/lms/assignments/${a.id}/submission`, { method: "PUT", body: { text: value, version: s?.status === "draft" ? s.version : null } });
      if (andSubmit) {
        const r = await api<{ status: string; late?: boolean }>(`/lms/assignments/${a.id}/submit`, { body: {} });
        setMsg(r.late ? "Handed in after the due time. Your teacher will see it is late." : "Handed in. Your teacher will mark it.");
      } else setMsg("Draft saved.");
      setText(null); sub.reload();
    } catch (x) { setErr(x); }
  }
  return (
    <li>
      <strong>{a.title}</strong> <span className="meta">· due {formatDateTime(a.due_at)} · out of {a.max_marks}</span>
      {a.instructions && <div className="notice-body" dangerouslySetInnerHTML={{ __html: a.instructions }} />}
      {sub.loading ? <LoadingState /> : sub.error ? <ApiErrorView error={sub.error} onRetry={sub.reload} /> : s && (
        <div className="stack" style={{ marginTop: 8 }}>
          <span className="meta">Status: {humanize(s.status)}{s.marks != null ? ` · marks ${s.marks}/${a.max_marks}` : ""}</span>
          {s.feedback && <p>Teacher&apos;s feedback: {s.feedback}</p>}
          {editable && (
            <>
              <label htmlFor={`as-${a.id}`} className="sr-only">Your answer for {a.title}</label>
              <textarea id={`as-${a.id}`} className="input" rows={5} maxLength={50000} value={value} onChange={(e) => setText(e.target.value)} placeholder="Write your answer here" />
              <div className="btn-row">
                <button type="button" className="btn btn-ghost btn-sm" disabled={!value.trim()} onClick={() => save(false)}>Save draft</button>
                <button type="button" className="btn btn-primary btn-sm" disabled={!value.trim()} onClick={() => save(true)}>Hand in</button>
              </div>
            </>
          )}
          {!editable && s.text && <div className="notice-body" dangerouslySetInnerHTML={{ __html: s.text }} />}
          {msg && <p role="status" className="next-step">{msg}</p>}
          {err ? <ApiErrorView error={err} /> : null}
        </div>
      )}
    </li>
  );
}

function Quizzes({ id }: { id: string }) {
  const list = useApi<Quiz[]>(`/lms/courses/${id}/quizzes`);
  const [active, setActive] = useState<Attempt | null>(null);
  const [view, setView] = useState<string | null>(null);
  const [err, setErr] = useState<unknown>(null);
  const [now] = useState(() => Date.now());
  async function start(z: Quiz) {
    setErr(null);
    try { setActive(await api<Attempt>(`/lms/quizzes/${z.id}/attempts`, { body: {} })); } catch (x) { setErr(x); }
  }
  if (active) return <AttemptView initial={active} onDone={() => { setActive(null); list.reload(); }} />;
  if (view) return <AttemptResult id={view} onBack={() => setView(null)} />;
  if (list.loading) return <LoadingState />;
  if (list.error) return <ApiErrorView error={list.error} onRetry={list.reload} />;
  if (!list.data?.length) return <EmptyState title="No quizzes yet" />;
  return (
    <>
      {err ? <ApiErrorView error={err} /> : null}
      <ul className="item-list">{list.data.map((z) => {
        const inProgress = z.my_attempts.find((t) => t.status === "in_progress");
        const used = z.my_attempts.length;
        const closed = !!z.closes_at && new Date(z.closes_at).getTime() <= now;
        const notOpen = !!z.opens_at && new Date(z.opens_at).getTime() > now;
        return (
          <li key={z.id}>
            <strong>{z.title}</strong>
            <div className="meta">{z.questions} questions · {Math.round(z.time_limit_s / 60)} min · {used} of {z.attempts_allowed} tries used{z.closes_at ? ` · closes ${formatDateTime(z.closes_at)}` : ""}</div>
            <div className="btn-row">
              {inProgress ? <button type="button" className="btn btn-primary btn-sm" onClick={() => start(z)}>Carry on</button>
                : !closed && !notOpen && used < z.attempts_allowed ? <button type="button" className="btn btn-primary btn-sm" onClick={() => start(z)}>{used ? "Try again" : "Start quiz"}</button>
                  : <span className="meta">{notOpen ? "Not open yet" : closed ? "Closed" : "No tries left"}</span>}
              {z.my_attempts.filter((t) => t.status !== "in_progress").map((t) => <button key={t.id} type="button" className="btn btn-ghost btn-sm" onClick={() => setView(t.id)}>See try {t.attempt_no}</button>)}
            </div>
          </li>
        );
      })}</ul>
    </>
  );
}

function AnswerInput({ q, value, onChange, disabled }: { q: Q; value: unknown; onChange: (v: unknown) => void; disabled?: boolean }) {
  const name = `q-${q.id}`;
  if (q.kind === "mcq" || q.kind === "truefalse") {
    return <div role="radiogroup" aria-labelledby={`${name}-p`} className="stack">{q.options.map((o) => (
      <label key={o} className="check"><input type="radio" name={name} disabled={disabled} checked={value === o} onChange={() => onChange(o)} /> {humanize(o)}</label>))}</div>;
  }
  if (q.kind === "multi") {
    const arr = Array.isArray(value) ? (value as string[]) : [];
    return <div role="group" aria-labelledby={`${name}-p`} className="stack">{q.options.map((o) => (
      <label key={o} className="check"><input type="checkbox" disabled={disabled} checked={arr.includes(o)} onChange={(e) => onChange(e.target.checked ? [...arr, o] : arr.filter((x) => x !== o))} /> {o}</label>))}</div>;
  }
  if (q.kind === "numeric") {
    return <input aria-labelledby={`${name}-p`} className="input" type="number" step="any" disabled={disabled} value={value === undefined || value === null ? "" : String(value)} onChange={(e) => onChange(e.target.value === "" ? null : Number(e.target.value))} style={{ maxWidth: 200 }} />;
  }
  return q.kind === "essay"
    ? <textarea aria-labelledby={`${name}-p`} className="input" rows={5} disabled={disabled} value={(value as string) ?? ""} onChange={(e) => onChange(e.target.value)} />
    : <input aria-labelledby={`${name}-p`} className="input" disabled={disabled} value={(value as string) ?? ""} onChange={(e) => onChange(e.target.value)} />;
}

/** One attempt: answers autosave to the server (version-checked) and the server's clock decides the deadline. */
function AttemptView({ initial, onDone }: { initial: Attempt; onDone: () => void }) {
  const [answers, setAnswers] = useState<Record<string, unknown>>(initial.draft_answers ?? {});
  const [left, setLeft] = useState(initial.remaining_s);
  const [saved, setSaved] = useState<string>("");
  const [err, setErr] = useState<unknown>(null);
  const [result, setResult] = useState<string | null>(null);
  const version = useRef(initial.version);
  const latest = useRef(answers);
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);

  const autosave = useCallback(async () => {
    try {
      const r = await api<{ version: number }>(`/lms/attempts/${initial.id}/autosave`, { method: "PUT", body: { answers: latest.current, version: version.current } });
      version.current = r.version; setSaved("Saved"); setErr(null);
    } catch (x) {
      if (x instanceof ApiError && x.code === "stale_version") {
        const a = await api<Attempt>(`/lms/attempts/${initial.id}`);
        version.current = a.version; setAnswers(a.draft_answers); latest.current = a.draft_answers;
        setSaved("Your answers were changed in another tab. Showing the latest saved answers.");
      } else { setErr(x); setSaved(""); }
    }
  }, [initial.id]);

  const submit = useCallback(async () => {
    if (timer.current) clearTimeout(timer.current);
    setErr(null);
    try {
      const r = await api<{ status: string; needs_manual_grading?: boolean; duplicate?: boolean }>(`/lms/attempts/${initial.id}/submit`, { body: { answers: latest.current, version: version.current } });
      setResult(r.needs_manual_grading ? "Submitted. Some answers are marked by your teacher, so your score appears once they publish marks." : "Submitted. Your score appears under My marks once your teacher publishes it.");
    } catch (x) {
      if (x instanceof ApiError && x.code === "stale_version") {
        const a = await api<Attempt>(`/lms/attempts/${initial.id}`);
        version.current = a.version;
        setErr(new ApiError(409, "stale_version", "Your answers changed in another tab. Check them and submit again."));
        setAnswers(a.draft_answers); latest.current = a.draft_answers;
      } else setErr(x);
    }
  }, [initial.id]);

  useEffect(() => {
    if (result) return;
    const t = left <= 0 ? setTimeout(submit, 0) : setTimeout(() => setLeft((s) => s - 1), 1000);
    return () => clearTimeout(t);
  }, [left, result, submit]);

  function change(qid: string, v: unknown) {
    const next = { ...latest.current, [qid]: v };
    latest.current = next; setAnswers(next); setSaved("Saving…");
    if (timer.current) clearTimeout(timer.current);
    timer.current = setTimeout(autosave, 1200);
  }

  if (result) return <div className="stack"><p role="status" className="card next-step">{result}</p><div className="btn-row"><button type="button" className="btn btn-primary btn-sm" onClick={onDone}>Back to quizzes</button></div></div>;
  const mm = Math.floor(Math.max(left, 0) / 60), ss = Math.max(left, 0) % 60;
  return (
    <form className="stack" onSubmit={(e) => { e.preventDefault(); submit(); }} aria-label={`Quiz try ${initial.attempt_no}`}>
      <div className="filter-bar">
        <span role="timer" aria-live="off"><strong>{mm}:{String(ss).padStart(2, "0")}</strong> left</span>
        <span className="meta" role="status">{saved}</span>
      </div>
      <ol className="stack">{initial.questions.map((q) => (
        <li key={q.id} className="card stack">
          <p id={`q-${q.id}-p`}><span dangerouslySetInnerHTML={{ __html: q.prompt }} /> <span className="meta">({q.marks} mark{q.marks === 1 ? "" : "s"})</span></p>
          <AnswerInput q={q} value={answers[q.id]} onChange={(v) => change(q.id, v)} />
        </li>))}
      </ol>
      {err ? <ApiErrorView error={err} /> : null}
      <div className="btn-row"><button type="submit" className="btn btn-primary">Submit answers</button></div>
    </form>
  );
}

function AttemptResult({ id, onBack }: { id: string; onBack: () => void }) {
  const a = useApi<Attempt>(`/lms/attempts/${id}`);
  if (a.loading) return <LoadingState />;
  if (a.error) return <ApiErrorView error={a.error} onRetry={a.reload} />;
  const at = a.data!;
  return (
    <div className="stack">
      <p className="meta">Try {at.attempt_no} · {humanize(at.status)}{at.score != null ? ` · score ${at.score}` : " · score not published yet"}{at.answers_released ? "" : " · correct answers are shown after the release date"}</p>
      <ol className="stack">{at.questions.map((q) => (
        <li key={q.id} className="card stack">
          <p id={`q-${q.id}-p`} dangerouslySetInnerHTML={{ __html: q.prompt }} />
          <AnswerInput q={q} value={at.draft_answers[q.id]} onChange={() => undefined} disabled />
          {at.answers_released && q.answer !== undefined && <p className="meta">Correct answer: {JSON.stringify((q.answer as { value?: unknown; values?: unknown }).value ?? (q.answer as { values?: unknown }).values ?? q.answer)}</p>}
        </li>))}
      </ol>
      <div className="btn-row"><button type="button" className="btn btn-ghost btn-sm" onClick={onBack}>Back to quizzes</button></div>
    </div>
  );
}

function MyGrades({ id }: { id: string }) {
  const g = useApi<Grades>(`/lms/courses/${id}/my-grades`);
  if (g.loading) return <LoadingState />;
  if (g.error) return <ApiErrorView error={g.error} onRetry={g.reload} />;
  if (!g.data?.items.length) return <EmptyState title="No marks published yet">Marks appear here once your teacher publishes them.</EmptyState>;
  return (
    <div className="table-wrap" tabIndex={0}><table className="data"><caption className="sr-only">My marks</caption>
      <thead><tr><th scope="col">Item</th><th scope="col">Type</th><th scope="col" className="num">Score</th></tr></thead>
      <tbody>{g.data.items.map((i) => <tr key={i.item_id}><td>{i.title ?? "—"}</td><td>{humanize(i.item_type)}</td><td className="num">{i.score}/{i.max_score}</td></tr>)}</tbody>
      {g.data.weighted_pct_x100 != null && <tfoot><tr><th scope="row" colSpan={2}>Overall</th><td className="num"><strong>{(g.data.weighted_pct_x100 / 100).toFixed(1)}%</strong></td></tr></tfoot>}
    </table></div>
  );
}

export default function Page({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  const { caps, me } = useSession();
  const on = caps?.features["lms.core"]?.state === "enabled" && !!caps?.permissions.includes("lms.course.read") && me.roles.includes("student");
  if (!caps) return null;
  return on ? <Learn id={id} /> : <DeniedState />;
}
