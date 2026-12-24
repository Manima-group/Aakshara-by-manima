"use client";

import { type FormEvent, useState } from "react";
import { StudentFinder } from "@/components/app/StudentFinder";
import { Field, StatusBadge } from "@/design/components";
import { ApiErrorView, EmptyState, LoadingState } from "@/design/states";
import { api } from "@/lib/api";
import { formatDate } from "@/lib/format";
import { useApi } from "@/lib/useApi";

type Intern = { id: string; student_id: string; full_name: string | null; admission_no: string | null; organisation: string; mentor_name: string | null; status: string; start_date: string; end_date: string };
type Alum = { name: string; headline: string | null; graduation_year: number | null; mentor_available: boolean };
type Me = { opt_in_directory: boolean; headline: string | null; mentor_available: boolean };

/** Staff: internships with completion (which raises the internship certificate for approval). */
export function Internships({ admin }: { admin: boolean }) {
  const list = useApi<Intern[]>("/career/internships");
  const [sid, setSid] = useState<string | null>(null);
  const [f, setF] = useState({ organisation: "", mentor_name: "", start_date: "", end_date: "" });
  const [err, setErr] = useState<unknown>(null);
  const [msg, setMsg] = useState("");
  async function add(e: FormEvent) {
    e.preventDefault(); setErr(null); setMsg("");
    try { await api("/career/internships", { body: { student_id: sid, ...f, mentor_name: f.mentor_name || null } }); setMsg("Internship recorded."); setF({ organisation: "", mentor_name: "", start_date: "", end_date: "" }); list.reload(); } catch (x) { setErr(x); }
  }
  async function complete(i: Intern) {
    setErr(null); setMsg("");
    try { await api(`/career/internships/${i.id}/complete`, { body: {} }); setMsg(`Marked complete. The internship certificate for ${i.full_name ?? "the student"} is waiting for approval under Certificates.`); list.reload(); } catch (x) { setErr(x); }
  }
  return (
    <div className="stack">
      {admin && (
        <form className="stack" aria-labelledby="in-h" onSubmit={add}>
          <h2 id="in-h" className="h3">Record an internship</h2>
          <StudentFinder selected={sid} onPick={setSid} />
          <div className="form-grid">
            <Field id="in-org" label="Organisation" required>{(a) => <input {...a} className="input" maxLength={200} value={f.organisation} onChange={(e) => setF({ ...f, organisation: e.target.value })} />}</Field>
            <Field id="in-mentor" label="Mentor">{(a) => <input {...a} className="input" maxLength={200} value={f.mentor_name} onChange={(e) => setF({ ...f, mentor_name: e.target.value })} />}</Field>
            <Field id="in-start" label="Starts" required>{(a) => <input {...a} className="input" type="date" value={f.start_date} onChange={(e) => setF({ ...f, start_date: e.target.value })} />}</Field>
            <Field id="in-end" label="Ends" required>{(a) => <input {...a} className="input" type="date" min={f.start_date} value={f.end_date} onChange={(e) => setF({ ...f, end_date: e.target.value })} />}</Field>
          </div>
          <div className="btn-row"><button type="submit" className="btn btn-primary btn-sm" disabled={!sid || f.organisation.trim().length < 2 || !f.start_date || !f.end_date}>Record internship</button></div>
        </form>
      )}
      {msg && <p role="status" className="next-step">{msg}</p>}
      {err ? <ApiErrorView error={err} /> : null}
      {list.loading ? <LoadingState /> : list.error ? <ApiErrorView error={list.error} onRetry={list.reload} /> : !list.data?.length ? <EmptyState title="No internships yet" /> : (
        <div className="table-wrap" tabIndex={0}><table className="data"><caption className="sr-only">Internships</caption>
          <thead><tr><th scope="col">Student</th><th scope="col">Organisation</th><th scope="col">Dates</th><th scope="col">Status</th>{admin && <th scope="col"><span className="sr-only">Action</span></th>}</tr></thead>
          <tbody>{list.data.map((i) => <tr key={i.id}><td>{i.full_name ?? "—"} <span className="meta">{i.admission_no}</span></td><td>{i.organisation}{i.mentor_name ? <div className="meta">Mentor {i.mentor_name}</div> : null}</td>
            <td>{formatDate(i.start_date)} – {formatDate(i.end_date)}</td><td><StatusBadge status={i.status} /></td>
            {admin && <td>{i.status === "ongoing" && <button type="button" className="btn btn-ghost btn-sm" onClick={() => complete(i)}>Mark complete</button>}</td>}</tr>)}</tbody>
        </table></div>
      )}
    </div>
  );
}

/** Opted-in alumni only: name, headline, year and whether they mentor. */
export function AlumniDirectory() {
  const d = useApi<Alum[]>("/career/alumni/directory");
  if (d.loading) return <LoadingState />;
  if (d.error) return <ApiErrorView error={d.error} onRetry={d.reload} />;
  if (!d.data?.length) return <EmptyState title="No alumni in the directory yet">Alumni appear here only after they choose to be listed.</EmptyState>;
  return (
    <ul className="item-list">{d.data.map((a, i) => <li key={`${a.name}-${i}`}><strong>{a.name}</strong>{a.graduation_year ? <span className="meta"> · {a.graduation_year}</span> : null}{a.mentor_available && <span className="badge badge-ok"> Mentors students</span>}{a.headline && <div>{a.headline}</div>}</li>)}</ul>
  );
}

/** Student: choose whether to appear in the alumni directory. */
export function AlumniSelf() {
  const me = useApi<Me>("/career/alumni/me");
  const [f, setF] = useState<Me | null>(null);
  const [msg, setMsg] = useState("");
  const [err, setErr] = useState<unknown>(null);
  const v = f ?? me.data;
  async function save(e: FormEvent) {
    e.preventDefault(); setErr(null); setMsg("");
    try { await api("/career/alumni/me", { method: "PUT", body: { opt_in_directory: v!.opt_in_directory, headline: v!.headline || null, mentor_available: v!.mentor_available } }); setMsg("Saved."); me.reload(); setF(null); } catch (x) { setErr(x); }
  }
  return (
    <section className="card stack" aria-labelledby="al-h">
      <h2 id="al-h" className="h3">Alumni network</h2>
      {me.loading || !v ? (me.error ? <ApiErrorView error={me.error} onRetry={me.reload} /> : <LoadingState />) : (
        <form className="stack" onSubmit={save}>
          <label className="check"><input type="checkbox" checked={v.opt_in_directory} onChange={(e) => setF({ ...v, opt_in_directory: e.target.checked })} /> List me in the alumni directory (name and headline only)</label>
          <Field id="al-head" label="Headline" hint="For example Software engineer at a Bengaluru startup">{(a) => <input {...a} className="input" maxLength={200} value={v.headline ?? ""} onChange={(e) => setF({ ...v, headline: e.target.value })} />}</Field>
          <label className="check"><input type="checkbox" checked={v.mentor_available} onChange={(e) => setF({ ...v, mentor_available: e.target.checked })} /> I am happy to mentor current students</label>
          {err ? <ApiErrorView error={err} /> : null}
          {msg && <p role="status">{msg}</p>}
          <div className="btn-row"><button type="submit" className="btn btn-primary btn-sm">Save</button></div>
        </form>
      )}
      <h3 className="h3">Directory</h3>
      <AlumniDirectory />
    </section>
  );
}
