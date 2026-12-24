"use client";

import { type FormEvent, useState } from "react";
import { ModuleGate } from "@/components/app/ModuleGate";
import { Field, PageHead } from "@/design/components";
import { ApiErrorView, EmptyState, LoadingState } from "@/design/states";
import { api } from "@/lib/api";
import { sectionLabel } from "@/lib/format";
import { useApi } from "@/lib/useApi";

type Sec = { id: string; name: string; year?: string; year_status?: string; class_teacher: boolean; subjects: { id: string; name: string; code: string }[] };
type Entry = { id: string; section_id: string; section: string | null; kind: string; title: string; body: string; due_date: string | null; requires_ack: boolean; created_at: string };
type Acks = { acknowledged: number; pending: string[] };

const KINDS = [{ v: "homework", l: "Homework" }, { v: "classwork", l: "Classwork" }, { v: "notice", l: "Notice to parents" }];
const day = (s: string) => new Date(`${s}T00:00:00`).toLocaleDateString("en-IN", { day: "numeric", month: "short" });

function Homework() {
  const secs = useApi<Sec[]>("/academics/diary/sections");
  const [section, setSection] = useState("");
  const sel = secs.data?.find((s) => s.id === section) ?? secs.data?.[0];
  if (secs.loading) return <LoadingState />;
  if (secs.error) return <ApiErrorView error={secs.error} onRetry={secs.reload} />;
  return (
    <>
      <PageHead title="Homework & diary" crumbs={[{ href: "/app", label: "Home" }, { label: "Homework & diary" }]}>
        <p className="muted">Post homework, classwork and notices to a class you teach. Parents and students see it in their portal straight away. Ask for an acknowledgement when you need to know each family has read it.</p>
      </PageHead>
      {!secs.data?.length ? (
        <EmptyState title="No classes to post to">You can post to classes where you are the class teacher or teach a subject. Ask the office to assign you if a class is missing.</EmptyState>
      ) : sel && (
        <>
          <div className="filter-bar">
            <label htmlFor="hw-sec">Class</label>
            <select id="hw-sec" className="select" value={sel.id} onChange={(e) => setSection(e.target.value)}>
              {secs.data.map((s) => <option key={s.id} value={s.id}>{sectionLabel(s)}{s.class_teacher ? " (class teacher)" : ""}</option>)}
            </select>
          </div>
          <Post key={sel.id} sec={sel} />
        </>
      )}
    </>
  );
}

function Post({ sec }: { sec: Sec }) {
  const list = useApi<Entry[]>(`/academics/diary?section_id=${sec.id}`);
  const blank = { kind: "homework", subject_id: sec.subjects[0]?.id ?? "", title: "", body: "", due_date: "", requires_ack: false };
  const [f, setF] = useState(blank);
  const [err, setErr] = useState<unknown>(null);
  const [msg, setMsg] = useState("");
  const [open, setOpen] = useState<string | null>(null);
  async function submit(e: FormEvent) {
    e.preventDefault(); setErr(null); setMsg("");
    try {
      await api("/academics/diary", { body: { section_id: sec.id, kind: f.kind, subject_id: f.subject_id || null, title: f.title.trim(), body: f.body.trim(), due_date: f.due_date || null, requires_ack: f.requires_ack } });
      setMsg(`Posted to ${sec.name}. Parents and students can see it now.`); setF(blank); list.reload();
    } catch (x) { setErr(x); }
  }
  return (
    <div className="grid-2">
      <form className="card stack" aria-labelledby="hw-new" onSubmit={submit}>
        <h2 id="hw-new" className="h3">New entry for {sec.name}</h2>
        <div className="form-grid">
          <Field id="hw-kind" label="Type" required>{(a) => <select {...a} className="select" value={f.kind} onChange={(e) => setF({ ...f, kind: e.target.value })}>{KINDS.map((k) => <option key={k.v} value={k.v}>{k.l}</option>)}</select>}</Field>
          {sec.subjects.length > 0 && <Field id="hw-sub" label="Subject">{(a) => <select {...a} className="select" value={f.subject_id} onChange={(e) => setF({ ...f, subject_id: e.target.value })}><option value="">General</option>{sec.subjects.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}</select>}</Field>}
          <Field id="hw-title" label="Title" required>{(a) => <input {...a} className="input" maxLength={200} value={f.title} onChange={(e) => setF({ ...f, title: e.target.value })} />}</Field>
          {f.kind !== "notice" && <Field id="hw-due" label="Due on" hint="Leave blank if there is no due date">{(a) => <input {...a} className="input" type="date" value={f.due_date} onChange={(e) => setF({ ...f, due_date: e.target.value })} />}</Field>}
        </div>
        <Field id="hw-body" label="Details" required>{(a) => <textarea {...a} className="input" rows={5} maxLength={5000} value={f.body} onChange={(e) => setF({ ...f, body: e.target.value })} />}</Field>
        <label className="check"><input type="checkbox" checked={f.requires_ack} onChange={(e) => setF({ ...f, requires_ack: e.target.checked })} /> Ask each family to acknowledge</label>
        {err ? <ApiErrorView error={err} /> : null}
        {msg && <p role="status" className="next-step">{msg}</p>}
        <div className="btn-row"><button type="submit" className="btn btn-primary" disabled={f.title.trim().length < 2 || !f.body.trim()}>Post</button></div>
      </form>
      <section className="card" aria-labelledby="hw-list">
        <h2 id="hw-list" className="h3">Posted to {sec.name}</h2>
        {list.loading ? <LoadingState /> : list.error ? <ApiErrorView error={list.error} onRetry={list.reload} /> : !list.data?.length ? <p className="meta">Nothing posted yet.</p> : (
          <ul className="item-list">{list.data.map((e) => (
            <li key={e.id}>
              <strong>{e.title}</strong> <span className="badge badge-info">{KINDS.find((k) => k.v === e.kind)?.l ?? e.kind}</span>
              <div className="meta">Posted {new Date(e.created_at).toLocaleDateString("en-IN", { day: "numeric", month: "short" })}{e.due_date ? ` · due ${day(e.due_date)}` : ""}</div>
              <p>{e.body}</p>
              {e.requires_ack && (open === e.id ? <AckCount id={e.id} /> : <button type="button" className="btn btn-ghost btn-sm" onClick={() => setOpen(e.id)}>Who has acknowledged?</button>)}
            </li>))}
          </ul>
        )}
      </section>
    </div>
  );
}

function AckCount({ id }: { id: string }) {
  const r = useApi<Acks>(`/academics/diary/${id}/acks`);
  if (r.loading) return <LoadingState />;
  if (r.error) return <ApiErrorView error={r.error} />;
  return <p className="meta" role="status">{r.data!.acknowledged} acknowledged, {r.data!.pending.length} still to read.</p>;
}

export default function Page() {
  return <ModuleGate slug="homework"><Homework /></ModuleGate>;
}
