"use client";

import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { use, useState } from "react";
import { ModuleGate } from "@/components/app/ModuleGate";
import { PageHead, StatusBadge } from "@/design/components";
import { ApiErrorView, EmptyState, LoadingState } from "@/design/states";
import { api } from "@/lib/api";
import { humanize } from "@/lib/format";
import { useSession } from "@/lib/session";
import { useApi } from "@/lib/useApi";
import { CsvImport } from "@/components/app/CsvImport";

type Entry = { marks: number | null; code: string | null; version: number; moderation_delta: number };
type Row = { student_id: string; full_name: string; admission_no: string; section: string; roll_no: string | null; eligible: boolean | null; entries: Record<string, Entry> };
type Sheet = { session: { id: string; name: string; status: string }; subject: { id: string; name: string | null; code: string | null }; components: { key: string; max: number }[]; editable: boolean; students: Row[] };

const CODES = ["AB", "MP", "EX"];
const show = (e?: Entry) => (e ? (e.code ?? (e.marks == null ? "" : String(e.marks))) : "");

function Marks({ id }: { id: string }) {
  const subject = useSearchParams().get("subject") ?? "";
  const sheet = useApi<Sheet>(subject ? `/exams/sessions/${id}/marksheet?subject_id=${subject}` : null);
  const [msg, setMsg] = useState("");
  if (!subject) return <EmptyState title="Choose a subject">Open marks entry from the exam page.</EmptyState>;
  if (sheet.loading && !sheet.data) return <LoadingState />;
  if (sheet.error) return <ApiErrorView error={sheet.error} onRetry={sheet.reload} />;
  return <Grid key={JSON.stringify(sheet.data!.students.map((s) => Object.values(s.entries).map((e) => e.version)))} s={sheet.data!} reload={sheet.reload} msg={msg} setMsg={setMsg} />;
}

function Grid({ s, reload, msg, setMsg }: { s: Sheet; reload: () => void; msg: string; setMsg: (m: string) => void }) {
  const [vals, setVals] = useState<Record<string, string>>(() => Object.fromEntries(s.students.flatMap((r) => s.components.map((c) => [`${r.student_id}|${c.key}`, show(r.entries[c.key])]))));
  const [err, setErr] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);
  const max = Object.fromEntries(s.components.map((c) => [c.key, c.max]));
  const invalid = (k: string) => {
    const v = vals[k].trim().toUpperCase();
    if (!v || CODES.includes(v)) return false;
    const n = Number(v);
    return !Number.isInteger(n) || n < 0 || n > max[k.split("|")[1]];
  };
  const changed = Object.keys(vals).filter((k) => {
    const [sid, comp] = k.split("|");
    return vals[k].trim().toUpperCase() !== show(s.students.find((r) => r.student_id === sid)?.entries[comp]).toUpperCase() && vals[k].trim() !== "";
  });
  const bad = Object.keys(vals).filter(invalid);
  async function save() {
    setErr(null); setMsg(""); setBusy(true);
    try {
      const entries = changed.map((k) => {
        const [sid, comp] = k.split("|");
        const v = vals[k].trim().toUpperCase();
        const cur = s.students.find((r) => r.student_id === sid)?.entries[comp];
        return { student_id: sid, component: comp, ...(CODES.includes(v) ? { code: v } : { marks: Number(v) }), version: cur?.version ?? null };
      });
      const r = await api<{ saved: unknown[] }>(`/exams/sessions/${s.session.id}/marks`, { body: { subject_id: s.subject.id, entries } });
      setMsg(`Saved ${r.saved.length} mark(s).`); reload();
    } catch (x) { setErr(x); } finally { setBusy(false); }
  }
  const total = (r: Row) => s.components.reduce((a, c) => a + (Number(vals[`${r.student_id}|${c.key}`]) || 0), 0);
  const filled = s.students.filter((r) => s.components.every((c) => vals[`${r.student_id}|${c.key}`].trim() !== "")).length;
  return (
    <>
      <PageHead title={`${s.subject.name ?? "Subject"} marks`} crumbs={[{ href: "/app", label: "Home" }, { href: "/app/exams", label: "Examinations" }, { href: `/app/exams/${s.session.id}`, label: s.session.name }, { label: s.subject.code ?? "Marks" }]}>
        <p className="muted">{s.session.name} · <StatusBadge status={s.session.status} /> · {s.components.map((c) => `${humanize(c.key)} out of ${c.max}`).join(", ")}. Type AB for absent, MP for malpractice, EX for exempted.</p>
      </PageHead>
      <section className="card stack">
        <p className="meta">{filled} of {s.students.length} students complete.{!s.editable && " This sheet is read-only (marks entry is closed or the subject is not yours)."}</p>
        {!s.students.length ? <EmptyState title="No students" /> : (
          <div className="table-wrap" tabIndex={0}><table className="data"><caption className="sr-only">Marks for {s.subject.name}</caption>
            <thead><tr><th scope="col">Class</th><th scope="col">Student</th>{s.components.map((c) => <th key={c.key} scope="col">{humanize(c.key)} <span className="meta">/{c.max}</span></th>)}<th scope="col">Total</th></tr></thead>
            <tbody>{s.students.map((r) => (
              <tr key={r.student_id} className={r.eligible === false ? "row-warn" : undefined}>
                <td>{r.section}</td>
                <td>{r.full_name} <span className="meta">{r.admission_no}</span>{r.eligible === false && <> <span className="badge badge-warn">Not eligible</span></>}</td>
                {s.components.map((c) => {
                  const k = `${r.student_id}|${c.key}`;
                  const e = r.entries[c.key];
                  return (
                    <td key={c.key}>
                      <input className={`input input-marks${invalid(k) ? " input-error" : ""}`} aria-label={`${r.full_name} ${c.key}`} aria-invalid={invalid(k)} disabled={!s.editable}
                        value={vals[k]} inputMode="numeric" maxLength={4} onChange={(ev) => setVals((v) => ({ ...v, [k]: ev.target.value }))} />
                      {e?.moderation_delta ? <span className="meta"> {e.moderation_delta > 0 ? "+" : ""}{e.moderation_delta}</span> : null}
                    </td>
                  );
                })}
                <td>{total(r)}</td>
              </tr>))}
            </tbody></table></div>
        )}
        {bad.length > 0 && <p className="error-text" role="alert">{bad.length} value(s) are not valid: use a whole number within the maximum, or AB / MP / EX.</p>}
        {msg && <p role="status">{msg}</p>}
        {err ? <ApiErrorView error={err} /> : null}
        <div className="btn-row">
          {s.editable && <button type="button" className="btn btn-primary" disabled={busy || !changed.length || bad.length > 0} onClick={save}>{busy ? "Saving…" : `Save ${changed.length || ""} change(s)`}</button>}
          <Link className="btn btn-ghost" href={`/app/exams/${s.session.id}`}>Back to exam</Link>
        </div>
      </section>
      {s.editable && <MarksImport s={s} reload={reload} />}
      {s.editable && <LearnGrades s={s} reload={reload} />}
    </>
  );
}

function MarksImport({ s, reload }: { s: Sheet; reload: () => void }) {
  const [overwrite, setOverwrite] = useState(false);
  const header = ["admission_no", ...s.components.map((c) => c.key)].join(",");
  const sample = s.students.slice(0, 2).map((r) => [r.admission_no, ...s.components.map((c) => String(Math.min(c.max, Math.round(c.max * 0.7))))].join(","));
  return (
    <section className="card" aria-labelledby="mi-h">
      <h2 id="mi-h" className="h3">Import marks from a spreadsheet</h2>
      <p className="meta">One row per student. Use a whole number up to the maximum ({s.components.map((c) => `${c.key} ${c.max}`).join(", ")}), or AB, MP or EX. Rows that match what is already saved are left alone.</p>
      <CsvImport id="mi" path={`/exams/sessions/${s.session.id}/marks/import`} extra={{ subject_id: s.subject.id, overwrite }}
        template={[header, ...sample].join("\n")} applyLabel="Import marks" onApplied={reload}
        summary={(r) => <>{String(r.entries)} mark(s) to save{r.unchanged ? `, ${String(r.unchanged)} already saved` : ""}.</>}>
        <label className="check"><input type="checkbox" checked={overwrite} onChange={(e) => setOverwrite(e.target.checked)} /> Replace marks that are already entered</label>
      </CsvImport>
    </section>
  );
}

type LearnCourse = { id: string; code: string; title: string; pending_students: number };
type MapRow = { student_id: string; percentage_x100: number; proposed_marks: number; existing_marks: number | null; action: string };

function LearnGrades({ s, reload }: { s: Sheet; reload: () => void }) {
  const { caps } = useSession();
  const allowed = !!caps?.permissions.includes("lms.gradebook.sync");
  const courses = useApi<{ items: LearnCourse[] }>(allowed ? `/exams/sessions/${s.session.id}/lms-courses?subject_id=${s.subject.id}` : null);
  const [course, setCourse] = useState("");
  const [component, setComponent] = useState(s.components[0]?.key ?? "");
  const [rows, setRows] = useState<MapRow[] | null>(null);
  const [msg, setMsg] = useState("");
  const [err, setErr] = useState<unknown>(null);
  if (!allowed || !courses.data?.items.length) return null;
  const names = new Map(s.students.map((r) => [r.student_id, `${r.full_name} (${r.admission_no})`]));
  const body = { course_id: course, component };
  async function preview() {
    setErr(null); setMsg("");
    try { setRows((await api<{ rows: MapRow[] }>(`/exams/sessions/${s.session.id}/lms-mapping/preview`, { body })).rows); } catch (x) { setErr(x); }
  }
  async function apply() {
    setErr(null);
    try {
      const r = await api<{ entered: number; skipped_existing: number }>(`/exams/sessions/${s.session.id}/lms-mapping/apply`, { body });
      setMsg(`${r.entered} mark(s) entered, ${r.skipped_existing} left as already entered.`); setRows(null); courses.reload(); reload();
    } catch (x) { setErr(x); }
  }
  return (
    <section className="card" aria-labelledby="lg-h">
      <h2 id="lg-h" className="h3">Bring in Aakshara Learn grades</h2>
      <p className="meta">Turns each student&apos;s latest synced course percentage into marks for one component. Marks already entered are never replaced. The marks then go through moderation and publishing as usual.</p>
      <div className="form-grid">
        <label>Course<select className="input" value={course} onChange={(e) => { setCourse(e.target.value); setRows(null); }}>
          <option value="">Choose a course</option>
          {courses.data.items.map((c) => <option key={c.id} value={c.id}>{c.code}: {c.title} ({c.pending_students} waiting)</option>)}
        </select></label>
        <label>Component<select className="input" value={component} onChange={(e) => { setComponent(e.target.value); setRows(null); }}>
          {s.components.map((c) => <option key={c.key} value={c.key}>{humanize(c.key)} (out of {c.max})</option>)}
        </select></label>
      </div>
      <div className="btn-row"><button type="button" className="btn btn-ghost" disabled={!course} onClick={preview}>Preview</button>
        {rows ? <button type="button" className="btn btn-primary" disabled={!rows.some((r) => r.action === "enter")} onClick={apply}>Enter these marks</button> : null}</div>
      {rows ? (rows.length ? (
        <div className="table-wrap" tabIndex={0}><table className="data"><caption className="sr-only">Proposed marks</caption>
          <thead><tr><th scope="col">Student</th><th scope="col">Course %</th><th scope="col">Proposed</th><th scope="col">Already entered</th></tr></thead>
          <tbody>{rows.map((r) => <tr key={r.student_id}><td>{names.get(r.student_id) ?? "Student"}</td><td>{(r.percentage_x100 / 100).toFixed(2)}</td>
            <td>{r.proposed_marks}</td><td>{r.existing_marks ?? "None"}</td></tr>)}</tbody></table></div>
      ) : <p className="meta">No synced grades are waiting for this course.</p>) : null}
      {msg ? <p role="status">{msg}</p> : null}
      {err ? <ApiErrorView error={err} /> : null}
    </section>
  );
}

export default function Page({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  return <ModuleGate slug="exams"><Marks id={id} /></ModuleGate>;
}
