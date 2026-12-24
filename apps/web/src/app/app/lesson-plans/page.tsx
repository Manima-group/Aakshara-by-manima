"use client";

import { type FormEvent, useState } from "react";
import { ModuleGate } from "@/components/app/ModuleGate";
import { Field, PageHead, StatusBadge, Tabs } from "@/design/components";
import { ApiErrorView, EmptyState, LoadingState } from "@/design/states";
import { api } from "@/lib/api";
import { formatDate, sectionLabel } from "@/lib/format";
import { useSession } from "@/lib/session";
import { useApi } from "@/lib/useApi";

type Sec = { id: string; name: string; year?: string; year_status?: string; subjects: { id: string; name: string }[] };
type Plan = { id: string; section_id: string; section: string | null; subject_id: string; subject: string | null; plan_date: string; period: number; topic: string;
  objectives: string; activities: string; resources: string | null; homework: string | null; status: string; version: number; teacher: string | null; mine: boolean;
  review_note: string | null; delivered_note: string | null };
type Cov = { subject_id: string; subject: string | null; planned: number; approved: number; delivered: number };

const blank = { section_id: "", subject_id: "", plan_date: "", period: "0", topic: "", objectives: "", activities: "", resources: "", homework: "" };
const day = (iso: string) => formatDate(`${iso}T00:00:00`);

function Planner() {
  const { caps } = useSession();
  const reviewer = !!caps?.permissions.includes("academics.lesson_plan.approve");
  const author = !!caps?.permissions.includes("academics.lesson_plan.create");
  const tabs = [...(author ? [{ id: "mine", label: "My plans" }] : []), ...(reviewer ? [{ id: "review", label: "Waiting for review" }, { id: "all", label: "All plans" }] : [])];
  const [tab, setTab] = useState(tabs[0]?.id ?? "mine");
  return (
    <>
      <PageHead title="Lesson plans" crumbs={[{ href: "/app", label: "Home" }, { label: "Lesson plans" }]}>
        <p className="muted">Plan each lesson, send it for review, then mark it taught. A different person reviews every plan.</p>
      </PageHead>
      {tabs.length > 1 && <Tabs tabs={tabs} active={tab} onChange={setTab} label="Lesson plan views" />}
      <div role="tabpanel" id={`panel-${tab}`} aria-labelledby={`tab-${tab}`} style={{ paddingTop: 12 }}>
        {tab === "mine" && <MyPlans />}
        {tab === "review" && <PlanList query="status=submitted" review />}
        {tab === "all" && <PlanList query="" review={false} />}
      </div>
    </>
  );
}

function MyPlans() {
  const secs = useApi<Sec[]>("/academics/lesson-plans/sections");
  const plans = useApi<Plan[]>("/academics/lesson-plans?mine=true");
  const [f, setF] = useState(blank);
  const [editing, setEditing] = useState<Plan | null>(null);
  const [err, setErr] = useState<unknown>(null);
  const [msg, setMsg] = useState("");
  const sec = secs.data?.find((s) => s.id === f.section_id);
  function load(p: Plan) {
    setEditing(p); setMsg("");
    setF({ section_id: p.section_id, subject_id: p.subject_id, plan_date: p.plan_date, period: String(p.period), topic: p.topic, objectives: p.objectives,
      activities: p.activities, resources: p.resources ?? "", homework: p.homework ?? "" });
  }
  async function save(e: FormEvent) {
    e.preventDefault(); setErr(null); setMsg("");
    const body = { ...f, period: Number(f.period), resources: f.resources || null, homework: f.homework || null };
    try {
      if (editing) await api(`/academics/lesson-plans/${editing.id}`, { method: "PUT", body: { ...body, version: editing.version } });
      else await api("/academics/lesson-plans", { body });
      setMsg(editing ? "Plan updated." : "Plan saved as a draft. Send it for review when it is ready."); setEditing(null); setF({ ...blank, section_id: f.section_id, subject_id: f.subject_id }); plans.reload();
    } catch (x) { setErr(x); }
  }
  async function act(p: Plan, path: string, body?: unknown) {
    setErr(null); setMsg("");
    try { await api(`/academics/lesson-plans/${p.id}/${path}`, { body: body ?? {} }); plans.reload(); } catch (x) { setErr(x); }
  }
  if (secs.loading) return <LoadingState />;
  if (secs.error) return <ApiErrorView error={secs.error} onRetry={secs.reload} />;
  return (
    <div className="grid-2">
      <form className="card stack" aria-labelledby="lp-new" onSubmit={save}>
        <h2 id="lp-new" className="h3">{editing ? `Edit “${editing.topic}”` : "New lesson plan"}</h2>
        {editing?.review_note && <p className="next-step">Reviewer’s note: {editing.review_note}</p>}
        <div className="form-grid">
          <Field id="lp-sec" label="Class" required>{(a) => (
            <select {...a} className="select" value={f.section_id} onChange={(e) => setF({ ...f, section_id: e.target.value, subject_id: "" })}>
              <option value="">Choose a class</option>
              {(secs.data ?? []).map((s) => <option key={s.id} value={s.id}>{sectionLabel(s)}</option>)}
            </select>)}</Field>
          <Field id="lp-sub" label="Subject" required>{(a) => (
            <select {...a} className="select" value={f.subject_id} onChange={(e) => setF({ ...f, subject_id: e.target.value })} disabled={!sec}>
              <option value="">Choose a subject</option>
              {(sec?.subjects ?? []).map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}
            </select>)}</Field>
          <Field id="lp-date" label="Date" required>{(a) => <input {...a} className="input" type="date" value={f.plan_date} onChange={(e) => setF({ ...f, plan_date: e.target.value })} />}</Field>
          <Field id="lp-per" label="Period" hint="0 if not tied to a period">{(a) => <input {...a} className="input" type="number" min={0} max={12} value={f.period} onChange={(e) => setF({ ...f, period: e.target.value })} />}</Field>
        </div>
        <Field id="lp-topic" label="Topic" required>{(a) => <input {...a} className="input" maxLength={200} value={f.topic} onChange={(e) => setF({ ...f, topic: e.target.value })} />}</Field>
        <Field id="lp-obj" label="Learning objectives" required>{(a) => <textarea {...a} className="input" rows={3} value={f.objectives} onChange={(e) => setF({ ...f, objectives: e.target.value })} />}</Field>
        <Field id="lp-act" label="Activities and teaching steps" required>{(a) => <textarea {...a} className="input" rows={4} value={f.activities} onChange={(e) => setF({ ...f, activities: e.target.value })} />}</Field>
        <Field id="lp-res" label="Resources">{(a) => <textarea {...a} className="input" rows={2} value={f.resources} onChange={(e) => setF({ ...f, resources: e.target.value })} />}</Field>
        <Field id="lp-hw" label="Homework">{(a) => <textarea {...a} className="input" rows={2} value={f.homework} onChange={(e) => setF({ ...f, homework: e.target.value })} />}</Field>
        {err ? <ApiErrorView error={err} /> : null}
        {msg && <p role="status" className="next-step">{msg}</p>}
        <div className="btn-row">
          <button type="submit" className="btn btn-primary" disabled={!f.section_id || !f.subject_id || !f.plan_date || f.topic.length < 2 || f.objectives.length < 2 || f.activities.length < 2}>{editing ? "Save changes" : "Save draft"}</button>
          {editing && <button type="button" className="btn btn-ghost" onClick={() => { setEditing(null); setF(blank); }}>Cancel</button>}
        </div>
      </form>
      <section className="card stack" aria-labelledby="lp-list">
        <h2 id="lp-list" className="h3">My plans</h2>
        {f.section_id && <Coverage sectionId={f.section_id} />}
        {plans.loading ? <LoadingState /> : plans.error ? <ApiErrorView error={plans.error} onRetry={plans.reload} /> : !plans.data?.length ? <EmptyState title="No plans yet" /> : (
          <ul className="item-list">{plans.data.map((p) => (
            <li key={p.id}><div style={{ flex: "1 1 100%" }}>
              <strong>{p.topic}</strong> <StatusBadge status={p.status} />
              <div className="meta">{day(p.plan_date)}{p.period ? ` · period ${p.period}` : ""} · {p.section} · {p.subject}</div>
              {p.review_note && p.status === "returned" && <p className="error-text">Returned: {p.review_note}</p>}
              <div className="btn-row">
                {(p.status === "draft" || p.status === "returned") && <>
                  <button type="button" className="btn btn-ghost btn-sm" onClick={() => load(p)}>Edit</button>
                  <button type="button" className="btn btn-primary btn-sm" onClick={() => act(p, "submit")}>Send for review</button>
                </>}
                {p.status === "approved" && <button type="button" className="btn btn-primary btn-sm" onClick={() => act(p, "delivered", { note: null })}>Mark as taught</button>}
              </div>
            </div></li>))}
          </ul>
        )}
      </section>
    </div>
  );
}

function Coverage({ sectionId }: { sectionId: string }) {
  const c = useApi<Cov[]>(`/academics/lesson-plans/coverage?section_id=${sectionId}`);
  if (!c.data?.length) return null;
  return (
    <div className="table-wrap" tabIndex={0}><table className="data"><caption className="sr-only">Plan coverage for this class</caption>
      <thead><tr><th scope="col">Subject</th><th scope="col">Planned</th><th scope="col">Approved</th><th scope="col">Taught</th></tr></thead>
      <tbody>{c.data.map((r) => <tr key={r.subject_id}><td>{r.subject}</td><td>{r.planned}</td><td>{r.approved}</td><td>{r.delivered}</td></tr>)}</tbody>
    </table></div>
  );
}

function PlanList({ query, review }: { query: string; review: boolean }) {
  const list = useApi<Plan[]>(`/academics/lesson-plans${query ? `?${query}` : ""}`);
  const [open, setOpen] = useState<string | null>(null);
  const [note, setNote] = useState("");
  const [err, setErr] = useState<unknown>(null);
  async function decide(p: Plan, decision: "approve" | "return") {
    setErr(null);
    try { await api(`/academics/lesson-plans/${p.id}/review`, { body: { decision, note: note || null } }); setNote(""); setOpen(null); list.reload(); } catch (x) { setErr(x); }
  }
  if (list.loading) return <LoadingState />;
  if (list.error) return <ApiErrorView error={list.error} onRetry={list.reload} />;
  if (!list.data?.length) return <EmptyState title={review ? "Nothing waiting for review" : "No lesson plans yet"} />;
  return (
    <section className="card">
      {err ? <ApiErrorView error={err} /> : null}
      <ul className="item-list">{list.data.map((p) => (
        <li key={p.id}><div style={{ flex: "1 1 100%" }} className="stack">
          <div><strong>{p.topic}</strong> <StatusBadge status={p.status} /> <span className="meta">· {p.teacher} · {p.section} · {p.subject} · {day(p.plan_date)}</span></div>
          <button type="button" className="link-button" aria-expanded={open === p.id} onClick={() => setOpen(open === p.id ? null : p.id)}>{open === p.id ? "Hide plan" : "Read plan"}</button>
          {open === p.id && (
            <div className="stack">
              <dl className="dl">
                <dt>Objectives</dt><dd style={{ whiteSpace: "pre-line" }}>{p.objectives}</dd>
                <dt>Activities</dt><dd style={{ whiteSpace: "pre-line" }}>{p.activities}</dd>
                {p.resources && <><dt>Resources</dt><dd>{p.resources}</dd></>}
                {p.homework && <><dt>Homework</dt><dd>{p.homework}</dd></>}
              </dl>
              {review && p.status === "submitted" && !p.mine && (
                <>
                  <label htmlFor={`rv-${p.id}`}>Note to the teacher (needed when returning)</label>
                  <textarea id={`rv-${p.id}`} className="input" rows={2} maxLength={1000} value={note} onChange={(e) => setNote(e.target.value)} />
                  <div className="btn-row">
                    <button type="button" className="btn btn-primary btn-sm" onClick={() => decide(p, "approve")}>Approve</button>
                    <button type="button" className="btn btn-ghost btn-sm" disabled={!note.trim()} onClick={() => decide(p, "return")}>Return for changes</button>
                  </div>
                </>
              )}
              {review && p.mine && <p className="meta">You wrote this plan, so someone else must review it.</p>}
            </div>
          )}
        </div></li>))}
      </ul>
    </section>
  );
}

export default function Page() {
  return <ModuleGate slug="lesson-plans"><Planner /></ModuleGate>;
}
