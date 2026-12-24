"use client";

import { type FormEvent, useState } from "react";
import { KbReader, type KbItem } from "@/components/app/KbReader";
import { ModuleGate } from "@/components/app/ModuleGate";
import { Field, PageHead } from "@/design/components";
import { ApiErrorView } from "@/design/states";
import { api } from "@/lib/api";
import { useSession } from "@/lib/session";

const blank = { title: "", body: "", category: "General", audience: "all", tags: "", status: "draft" };

function Help() {
  const { caps } = useSession();
  const editor = !!caps?.permissions.includes("connect.kb.administer");
  const [f, setF] = useState(blank);
  const [editing, setEditing] = useState<KbItem | null>(null);
  const [err, setErr] = useState<unknown>(null);
  const [msg, setMsg] = useState("");
  const [n, setN] = useState(0);
  function edit(a: KbItem) {
    setEditing(a); setMsg("");
    setF({ title: a.title, body: a.body ?? "", category: a.category, audience: a.audience, tags: a.tags.join(", "), status: a.status });
  }
  async function save(e: FormEvent) {
    e.preventDefault(); setErr(null); setMsg("");
    const body = { ...f, tags: f.tags.split(",").map((t) => t.trim()).filter(Boolean) };
    try {
      if (editing) await api(`/connect/kb/${editing.id}`, { method: "PUT", body: { ...body, version: editing.version } });
      else await api("/connect/kb", { body });
      setMsg(f.status === "published" ? "Published." : "Saved as a draft."); setEditing(null); setF(blank); setN(n + 1);
    } catch (x) { setErr(x); }
  }
  const set = (k: keyof typeof f) => (e: { target: { value: string } }) => setF({ ...f, [k]: e.target.value });
  return (
    <>
      <PageHead title="Help and how-to" crumbs={[{ href: "/app", label: "Home" }, { label: "Help" }]}>
        <p className="muted">{editor ? "Write short answers to common questions. Choose who sees each one: staff, parents, students or everyone." : "Answers to common questions about using Aakshara."}</p>
      </PageHead>
      <div className={editor ? "grid-2" : undefined}>
        <section className="card"><KbReader key={n} onEdit={editor ? edit : undefined} /></section>
        {editor && (
          <form className="card stack" aria-labelledby="kb-ed" onSubmit={save}>
            <h2 id="kb-ed" className="h3">{editing ? "Edit article" : "New article"}</h2>
            <Field id="kb-t" label="Question or title" required>{(a) => <input {...a} className="input" value={f.title} onChange={set("title")} />}</Field>
            <Field id="kb-b" label="Answer" required hint="Plain text. Leave a blank line between paragraphs.">{(a) => <textarea {...a} className="input" rows={8} value={f.body} onChange={set("body")} />}</Field>
            <div className="form-grid">
              <Field id="kb-c" label="Topic">{(a) => <input {...a} className="input" value={f.category} onChange={set("category")} />}</Field>
              <Field id="kb-a" label="Who can see it">{(a) => <select {...a} className="select" value={f.audience} onChange={set("audience")}><option value="all">Everyone</option><option value="staff">Staff</option><option value="guardians">Parents</option><option value="students">Students</option></select>}</Field>
              <Field id="kb-s" label="Status">{(a) => <select {...a} className="select" value={f.status} onChange={set("status")}><option value="draft">Draft</option><option value="published">Published</option><option value="archived">Archived</option></select>}</Field>
              <Field id="kb-g" label="Tags" hint="Comma separated">{(a) => <input {...a} className="input" value={f.tags} onChange={set("tags")} />}</Field>
            </div>
            {err ? <ApiErrorView error={err} /> : null}
            {msg && <p role="status" className="next-step">{msg}</p>}
            <div className="btn-row">
              <button type="submit" className="btn btn-primary" disabled={f.title.length < 3 || f.body.length < 10}>{editing ? "Save changes" : "Save"}</button>
              {editing && <button type="button" className="btn btn-ghost" onClick={() => { setEditing(null); setF(blank); }}>Cancel</button>}
            </div>
          </form>
        )}
      </div>
    </>
  );
}

export default function Page() {
  return <ModuleGate slug="help"><Help /></ModuleGate>;
}
