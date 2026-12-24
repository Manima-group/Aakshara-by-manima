"use client";

import { type FormEvent, useState } from "react";
import { ModuleGate } from "@/components/app/ModuleGate";
import { Field, FileViewer, PageHead, StatusBadge, Tabs } from "@/design/components";
import { ApiErrorView, EmptyState, LoadingState } from "@/design/states";
import { api, apiUpload } from "@/lib/api";
import { useSession } from "@/lib/session";
import { useApi } from "@/lib/useApi";

type Q = { no: string; max: number };
type Batch = { id: string; session_id: string; subject: string | null; component: string; questions: Q[]; max_total: number; blind: boolean; status: string;
  scripts: number; uploaded: number; assigned: number; evaluated: number; released: number };
type Script = { id: string; code: string; status: string; marks: Record<string, number | null>; total: number | null; remarks: string | null; version: number;
  student?: string | null; admission_no?: string | null; evaluator?: string | null; student_id?: string };
type Session = { id: string; name: string; status: string };

function Evaluation() {
  const { caps } = useSession();
  const can = (p: string) => !!caps?.permissions.includes(p);
  const tabs = [
    ...(can("exams.evaluation.evaluate") ? [{ id: "mark", label: "My scripts" }] : []),
    ...(can("exams.evaluation.administer") ? [{ id: "batches", label: "Batches" }] : []),
  ];
  const [tab, setTab] = useState(tabs[0]?.id ?? "mark");
  return (
    <>
      <PageHead title="On-screen evaluation" crumbs={[{ href: "/app", label: "Home" }, { label: "On-screen evaluation" }]}>
        <p className="muted">Scanned answer scripts are marked question by question on screen. In a blind batch the evaluator sees only a script code. When every script is marked, a second person releases the totals into marks entry.</p>
      </PageHead>
      {!tabs.length ? <EmptyState title="Nothing to evaluate">You do not have permission to mark or manage answer scripts.</EmptyState> : (
        <>
          {tabs.length > 1 && <Tabs tabs={tabs} active={tab} onChange={setTab} label="Evaluation" />}
          <div role="tabpanel" id={`panel-${tab}`} aria-labelledby={`tab-${tab}`} style={{ paddingTop: 12 }}>
            {tab === "mark" ? <MyScripts /> : <Batches />}
          </div>
        </>
      )}
    </>
  );
}

function MyScripts() {
  const list = useApi<{ items: (Batch & { my_scripts: Script[] })[] }>("/exams/my-scripts");
  const [open, setOpen] = useState<{ s: Script; b: Batch } | null>(null);
  if (list.loading) return <LoadingState />;
  if (list.error) return <ApiErrorView error={list.error} onRetry={list.reload} />;
  if (!list.data?.items.length) return <EmptyState title="No scripts waiting for you">Scripts given to you by the exam office appear here.</EmptyState>;
  return (
    <div className="grid-2">
      <section className="card stack" aria-labelledby="ms-h">
        <h2 id="ms-h" className="h3">Scripts to mark</h2>
        {list.data.items.map((b) => (
          <div key={b.id} className="stack">
            <h3 className="h4">{b.subject} · {b.component} (out of {b.max_total})</h3>
            <ul className="item-list">{b.my_scripts.map((s) => (
              <li key={s.id}><div><button type="button" className="link-button" onClick={() => setOpen({ s, b })}>Script {s.code}</button>
                {s.student && <span className="meta"> · {s.student}</span>}<div className="meta">{s.total != null ? `Total ${s.total}` : "Not marked yet"}</div></div>
                <StatusBadge status={s.status} /></li>))}
            </ul>
          </div>
        ))}
      </section>
      {open && <Marker key={open.s.id + open.s.version} script={open.s} batch={open.b} onSaved={(s) => { setOpen({ s, b: open.b }); list.reload(); }} />}
    </div>
  );
}

function Marker({ script, batch, onSaved }: { script: Script; batch: Batch; onSaved: (s: Script) => void }) {
  const [m, setM] = useState<Record<string, string>>(Object.fromEntries(batch.questions.map((q) => [q.no, script.marks[q.no] == null ? "" : String(script.marks[q.no])])));
  const [remarks, setRemarks] = useState(script.remarks ?? "");
  const [err, setErr] = useState<unknown>(null);
  const total = batch.questions.reduce((t, q) => t + (Number(m[q.no]) || 0), 0);
  async function save(final: boolean) {
    setErr(null);
    try {
      const marks = Object.fromEntries(batch.questions.map((q) => [q.no, m[q.no] === "" ? null : Number(m[q.no])]));
      onSaved(await api<Script>(`/exams/my-scripts/${script.id}`, { method: "PUT", body: { marks, remarks: remarks || null, version: script.version, final } }));
    } catch (x) { setErr(x); }
  }
  return (
    <form className="card stack" aria-labelledby="mk-h" onSubmit={(e: FormEvent) => { e.preventDefault(); save(true); }}>
      <h2 id="mk-h" className="h3">Script {script.code}</h2>
      <FileViewer label="Open scanned script" fetchLink={async () => (await api<{ url: string }>(`/exams/my-scripts/${script.id}/file`)).url} />
      <p className="meta">Leave a box empty if the question was not attempted.</p>
      <div className="form-grid">
        {batch.questions.map((q) => (
          <Field key={q.no} id={`q-${q.no}`} label={`Question ${q.no} (out of ${q.max})`}>{(a) => (
            <input {...a} className="input" type="number" min={0} max={q.max} value={m[q.no]} onChange={(e) => setM({ ...m, [q.no]: e.target.value })} />)}</Field>
        ))}
        <Field id="mk-r" label="Remarks">{(a) => <input {...a} className="input" value={remarks} onChange={(e) => setRemarks(e.target.value)} />}</Field>
      </div>
      <p><strong>Total: {total} / {batch.max_total}</strong></p>
      {err ? <ApiErrorView error={err} /> : null}
      {script.status === "evaluated" && <p role="status" className="next-step">Marked. You can still change it until the batch is released.</p>}
      <div className="btn-row">
        <button type="submit" className="btn btn-primary">Finish marking</button>
        <button type="button" className="btn btn-ghost" onClick={() => save(false)}>Save for later</button>
      </div>
    </form>
  );
}

function Batches() {
  const sessions = useApi<Session[] | { items: Session[] }>("/exams/sessions");
  const all = Array.isArray(sessions.data) ? sessions.data : sessions.data?.items ?? [];
  const live = all.filter((s) => ["registration", "marks_entry"].includes(s.status));
  const [sid, setSid] = useState("");
  const cur = sid || live[0]?.id || "";
  if (sessions.loading) return <LoadingState />;
  if (sessions.error) return <ApiErrorView error={sessions.error} onRetry={sessions.reload} />;
  if (!live.length) return <EmptyState title="No exam is taking scripts">Open an exam session for registration or marks entry first.</EmptyState>;
  return (
    <div className="stack">
      <div className="filter-bar"><label htmlFor="ev-s">Exam</label>
        <select id="ev-s" className="select" value={cur} onChange={(e) => setSid(e.target.value)}>{live.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}</select></div>
      <SessionBatches key={cur} sessionId={cur} />
    </div>
  );
}

function SessionBatches({ sessionId }: { sessionId: string }) {
  const list = useApi<{ items: Batch[]; session_status: string }>(`/exams/sessions/${sessionId}/evaluation-batches`);
  const overview = useApi<{ papers: { subject_id: string; subject?: string; name?: string }[]; components: { key: string; max: number }[] }>(`/exams/sessions/${sessionId}/overview`);
  const [sel, setSel] = useState<string | null>(null);
  const [f, setF] = useState({ subject_id: "", component: "", questions: "1:20, 2:20", blind: true });
  const [err, setErr] = useState<unknown>(null);
  async function open(e: FormEvent) {
    e.preventDefault(); setErr(null);
    try {
      const questions = f.questions.split(",").map((x) => x.trim()).filter(Boolean).map((x) => { const [no, max] = x.split(":"); return { no: no.trim(), max: Number(max) }; });
      const b = await api<Batch>(`/exams/sessions/${sessionId}/evaluation-batches`, { body: { subject_id: f.subject_id, component: f.component, questions, blind: f.blind } });
      setSel(b.id); list.reload();
    } catch (x) { setErr(x); }
  }
  const papers = overview.data?.papers ?? [];
  const comps = overview.data?.components ?? [];
  return (
    <div className="grid-2">
      <section className="card stack" aria-labelledby="bt-h">
        <h2 id="bt-h" className="h3">Batches</h2>
        {list.loading ? <LoadingState /> : list.error ? <ApiErrorView error={list.error} onRetry={list.reload} /> : !list.data?.items.length ? <EmptyState title="No batches yet" /> : (
          <ul className="item-list">{list.data.items.map((b) => (
            <li key={b.id}><div><button type="button" className="link-button" onClick={() => setSel(b.id)}>{b.subject} · {b.component}</button>
              <div className="meta">{b.scripts} scripts · {b.evaluated + b.released} marked{b.blind ? " · blind" : ""}</div></div><StatusBadge status={b.status} /></li>))}
          </ul>
        )}
        <form className="stack setup-form" onSubmit={open} aria-labelledby="nb-h">
          <h3 id="nb-h" className="h4">Open a batch</h3>
          <div className="form-grid">
            <Field id="nb-s" label="Paper" required>{(a) => <select {...a} className="select" value={f.subject_id} onChange={(e) => setF({ ...f, subject_id: e.target.value })}><option value="">Choose</option>{papers.map((p) => <option key={p.subject_id} value={p.subject_id}>{p.subject ?? p.name ?? p.subject_id}</option>)}</select>}</Field>
            <Field id="nb-c" label="Component" required>{(a) => <select {...a} className="select" value={f.component} onChange={(e) => setF({ ...f, component: e.target.value })}><option value="">Choose</option>{comps.map((c) => <option key={c.key} value={c.key}>{c.key} (out of {c.max})</option>)}</select>}</Field>
            <Field id="nb-q" label="Questions" hint="Number:max, separated by commas. They must add up to the component maximum.">{(a) => <input {...a} className="input" value={f.questions} onChange={(e) => setF({ ...f, questions: e.target.value })} />}</Field>
          </div>
          <label className="check"><input type="checkbox" checked={f.blind} onChange={(e) => setF({ ...f, blind: e.target.checked })} /> Blind marking (hide student names from evaluators)</label>
          {err ? <ApiErrorView error={err} /> : null}
          <div className="btn-row"><button type="submit" className="btn btn-ghost btn-sm" disabled={!f.subject_id || !f.component}>Open batch</button></div>
        </form>
      </section>
      {sel && <BatchDetail key={sel} id={sel} onChanged={list.reload} />}
    </div>
  );
}

function BatchDetail({ id, onChanged }: { id: string; onChanged: () => void }) {
  const d = useApi<{ batch: Batch; scripts: Script[]; missing: { student_id: string; admission_no: string }[]; evaluators: { id: string; name: string }[] }>(`/exams/evaluation-batches/${id}`);
  const [stu, setStu] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const [ev, setEv] = useState("");
  const [err, setErr] = useState<unknown>(null);
  const [msg, setMsg] = useState("");
  async function run(fn: () => Promise<string>) {
    setErr(null); setMsg("");
    try { setMsg(await fn()); d.reload(); onChanged(); } catch (x) { setErr(x); }
  }
  if (d.loading) return <LoadingState />;
  if (d.error) return <ApiErrorView error={d.error} onRetry={d.reload} />;
  const x = d.data!;
  const open = x.batch.status === "open";
  return (
    <section className="card stack" aria-labelledby="bd-h">
      <h2 id="bd-h" className="h3">{x.batch.subject} · {x.batch.component}</h2>
      <p className="meta">Questions: {x.batch.questions.map((q) => `${q.no} (${q.max})`).join(", ")} · total {x.batch.max_total}</p>
      {err ? <ApiErrorView error={err} /> : null}
      {msg && <p role="status" className="next-step">{msg}</p>}
      {open && (
        <>
          <form className="stack setup-form" aria-labelledby="up-h" onSubmit={(e) => { e.preventDefault(); if (!file || !stu) return;
            const fd = new FormData(); fd.append("student_id", stu); fd.append("file", file);
            run(async () => { const s = await apiUpload<Script>(`/exams/evaluation-batches/${id}/scripts`, fd); setFile(null); setStu(""); return `Uploaded as script ${s.code}.`; }); }}>
            <h3 id="up-h" className="h4">Upload a scanned script</h3>
            <div className="form-grid">
              <Field id="up-s" label="Student" hint={`${x.missing.length} registered students have no script yet`}>{(a) => <select {...a} className="select" value={stu} onChange={(e) => setStu(e.target.value)}><option value="">Choose</option>{x.missing.map((m) => <option key={m.student_id} value={m.student_id}>{m.admission_no}</option>)}</select>}</Field>
              <Field id="up-f" label="Scan (PDF or image)">{(a) => <input {...a} type="file" accept="application/pdf,image/png,image/jpeg" onChange={(e) => setFile(e.target.files?.[0] ?? null)} />}</Field>
            </div>
            <div className="btn-row"><button type="submit" className="btn btn-ghost btn-sm" disabled={!file || !stu}>Upload</button></div>
          </form>
          <div className="stack setup-form">
            <h3 className="h4">Give unassigned scripts to an evaluator</h3>
            <label htmlFor="as-e">Evaluator</label>
            <select id="as-e" className="select" value={ev} onChange={(e) => setEv(e.target.value)}><option value="">Choose</option>{x.evaluators.map((e) => <option key={e.id} value={e.id}>{e.name}</option>)}</select>
            <div className="btn-row"><button type="button" className="btn btn-ghost btn-sm" disabled={!ev || !x.batch.uploaded} onClick={() => run(async () => `${(await api<{ assigned: number }>(`/exams/evaluation-batches/${id}/assign`, { body: { evaluator_id: ev } })).assigned} scripts assigned.`)}>Assign {x.batch.uploaded} scripts</button></div>
          </div>
          <div className="btn-row"><button type="button" className="btn btn-primary btn-sm" disabled={!x.scripts.length || x.batch.evaluated !== x.scripts.length}
            onClick={() => run(async () => `${(await api<{ marks_written: number }>(`/exams/evaluation-batches/${id}/release`, { body: {} })).marks_written} marks written to marks entry.`)}>Release marks</button>
            <span className="meta">Needs every script marked, marks entry open, and someone who did not mark.</span></div>
        </>
      )}
      <div className="table-wrap" tabIndex={0}><table className="data"><caption className="sr-only">Scripts</caption>
        <thead><tr><th scope="col">Code</th><th scope="col">Student</th><th scope="col">Evaluator</th><th scope="col">Total</th><th scope="col">Status</th></tr></thead>
        <tbody>{x.scripts.map((s) => (<tr key={s.id}><td>{s.code}</td><td>{s.student}<div className="meta">{s.admission_no}</div></td><td>{s.evaluator ?? "—"}</td><td>{s.total ?? "—"}</td><td><StatusBadge status={s.status} /></td></tr>))}</tbody>
      </table></div>
    </section>
  );
}

export default function Page() {
  return <ModuleGate slug="evaluation"><Evaluation /></ModuleGate>;
}
