"use client";

import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { use, useState } from "react";
import { ModuleGate } from "@/components/app/ModuleGate";
import { PageHead, StatusBadge } from "@/design/components";
import { ApiErrorView, EmptyState, LoadingState } from "@/design/states";
import { api } from "@/lib/api";
import { humanize } from "@/lib/format";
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

export default function Page({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  return <ModuleGate slug="exams"><Marks id={id} /></ModuleGate>;
}
