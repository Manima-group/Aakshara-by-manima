"use client";

import Link from "next/link";
import { useState, type FormEvent } from "react";
import { ModuleGate } from "@/components/app/ModuleGate";
import { ConfirmDialog, Field, PageHead, StatusBadge } from "@/design/components";
import { ApiErrorView, EmptyState, LoadingState } from "@/design/states";
import { api } from "@/lib/api";
import { formatDateTime, formatMinor, humanize } from "@/lib/format";
import { useSession } from "@/lib/session";
import { useApi } from "@/lib/useApi";

type Year = { id: string; code: string; status: string; start_date: string };
type RunRow = { student_id: string; admission_no: string; full_name?: string; from_section?: string; target_section?: string | null; outcome: string; exception_reason?: string };
type Run = { id: string; status: string; counts: Record<string, number>; rows: RunRow[]; from_year?: string; to_year?: string; created_by_me?: boolean; executed_count: number; created_now?: number;
  capacity?: { section_id: string; name: string; capacity: number; placed: number; over_capacity: boolean }[]; dues?: { students: number; total_minor: number } | null };
type RunItem = { id: string; status: string; from_year: string; to_year: string; executed_count: number; created_at: string };

const OUTCOME_HELP: Record<string, string> = {
  promoted: "Moves to the next class / semester", retained: "Repeats the same class", backlog: "Moves up carrying failed subjects (college)",
  completed: "Final class finished; leaves the roll", withdrawn: "Not continuing",
};

function Rollover() {
  const { caps } = useSession();
  const can = (p: string) => !!caps?.permissions.includes(p);
  const runs = useApi<RunItem[]>("/academics/rollover");
  const [open, setOpen] = useState<string | null>(null);
  return (
    <>
      <PageHead title="Promotion & year rollover" crumbs={[{ href: "/app", label: "Home" }, { label: "Promotion & year rollover" }]}>
        <p className="muted">Move every student into next year&apos;s classes in one reviewed step: preview the outcomes (promoted, retained, completed, with backlogs for colleges), adjust individual students with a reason, have a second person approve, then run it. Running twice never creates duplicates.</p>
      </PageHead>
      {can("academics.rollover.administer") && <Prepare onRun={(id) => { setOpen(id); runs.reload(); }} />}
      {open && <RunView key={open} id={open} can={can} onChange={runs.reload} />}
      <section className="card" aria-labelledby="runs-h">
        <h2 id="runs-h" className="h3">Rollover runs</h2>
        {runs.loading ? <LoadingState /> : runs.error ? <ApiErrorView error={runs.error} onRetry={runs.reload} /> : !runs.data?.length ? <EmptyState title="No rollovers yet">Prepare one above when the year ends.</EmptyState> : (
          <div className="table-wrap" tabIndex={0}><table className="data"><caption className="sr-only">Rollover runs</caption>
            <thead><tr><th scope="col">From</th><th scope="col">To</th><th scope="col">Prepared</th><th scope="col">Status</th><th scope="col">Moved</th><th scope="col"></th></tr></thead>
            <tbody>{runs.data.map((r) => (
              <tr key={r.id}><td>{r.from_year}</td><td>{r.to_year}</td><td>{formatDateTime(r.created_at)}</td><td><StatusBadge status={r.status} /></td><td>{r.executed_count}</td>
                <td><button type="button" className="btn btn-ghost btn-sm" aria-pressed={open === r.id} onClick={() => setOpen(r.id)}>Open</button></td></tr>))}
            </tbody></table></div>
        )}
      </section>
    </>
  );
}

function Prepare({ onRun }: { onRun: (id: string) => void }) {
  const years = useApi<Year[]>("/academics/years");
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const [err, setErr] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);
  if (years.loading) return <LoadingState />;
  const ys = years.data ?? [];
  const src = ys.filter((y) => y.status !== "draft");
  const drafts = ys.filter((y) => y.status === "draft");
  const f = from || src[src.length - 1]?.id || "";
  const t = to || drafts[0]?.id || "";
  async function go(e: FormEvent) {
    e.preventDefault(); setErr(null); setBusy(true);
    try { onRun((await api<Run>("/academics/rollover/preview", { body: { from_year_id: f, to_year_id: t } })).id); } catch (x) { setErr(x); } finally { setBusy(false); }
  }
  return (
    <form onSubmit={go} className="card next-step stack" aria-labelledby="prep-h">
      <h2 id="prep-h" className="h3">Prepare a rollover</h2>
      {!drafts.length ? <p>Create next academic year first (as a draft) on <Link href="/app/academics">Academic structure</Link>, then come back here.</p> : (
        <div className="form-grid">
          <Field id="ro-from" label="From year">{(a) => <select {...a} className="select" value={f} onChange={(e) => setFrom(e.target.value)}>{src.map((y) => <option key={y.id} value={y.id}>{y.code} ({y.status})</option>)}</select>}</Field>
          <Field id="ro-to" label="Into year (draft)">{(a) => <select {...a} className="select" value={t} onChange={(e) => setTo(e.target.value)}>{drafts.map((y) => <option key={y.id} value={y.id}>{y.code}</option>)}</select>}</Field>
        </div>
      )}
      {err ? <ApiErrorView error={err} /> : null}
      {drafts.length > 0 && <div className="btn-row"><button type="submit" className="btn btn-primary" disabled={busy || !f || !t}>{busy ? "Building preview…" : "Preview outcomes"}</button></div>}
    </form>
  );
}

function RunView({ id, can, onChange }: { id: string; can: (p: string) => boolean; onChange: () => void }) {
  const run = useApi<Run>(`/academics/rollover/${id}`);
  const [edit, setEdit] = useState<RunRow | null>(null);
  const [outcome, setOutcome] = useState("retained");
  const [reason, setReason] = useState("");
  const [confirm, setConfirm] = useState<"approve" | "execute" | null>(null);
  const [err, setErr] = useState<unknown>(null);
  const [msg, setMsg] = useState("");
  const [filter, setFilter] = useState("");
  if (run.loading && !run.data) return <LoadingState />;
  if (run.error) return <ApiErrorView error={run.error} onRetry={run.reload} />;
  const r = run.data!;
  async function call(path: string, body: unknown, done: (x: Run) => string) {
    setErr(null);
    try { const x = await api<Run>(path, { body }); setMsg(done(x)); run.reload(); onChange(); } catch (e) { setErr(e); }
  }
  const rows = r.rows.filter((x) => !filter || x.outcome === filter);
  return (
    <section className="card stack" aria-labelledby="run-h">
      <h2 id="run-h" className="h3">{r.from_year} → {r.to_year} <StatusBadge status={r.status} /></h2>
      <div className="s360-kpis">
        {Object.entries(r.counts).map(([k, v]) => (
          <button key={k} type="button" className={`s360-kpi${filter === k ? " warn" : ""}`} aria-pressed={filter === k} onClick={() => setFilter(filter === k ? "" : k)} title={OUTCOME_HELP[k]}>
            <div className="meta">{humanize(k)}</div><strong>{v}</strong>
          </button>
        ))}
      </div>
      {r.dues && r.dues.students > 0 && <p className="meta">{r.dues.students} student(s) have {formatMinor(r.dues.total_minor)} in unpaid fees. The dues stay on their existing invoices; rollover does not copy or re-raise invoices.</p>}
      {r.capacity?.some((c) => c.over_capacity) && <p className="error-text">Over capacity: {r.capacity.filter((c) => c.over_capacity).map((c) => `${c.name} (${c.placed} of ${c.capacity})`).join(", ")}. Add a section or adjust outcomes before approval.</p>}
      {msg && <p role="status">{msg}</p>}
      {err ? <ApiErrorView error={err} /> : null}
      <div className="btn-row">
        {r.status === "previewed" && can("academics.rollover.approve") && (r.created_by_me
          ? <span className="meta">You prepared this rollover, so another person (owner or principal) must approve it.</span>
          : <button type="button" className="btn btn-primary" onClick={() => setConfirm("approve")}>Approve rollover</button>)}
        {r.status === "approved" && can("academics.rollover.administer") && <button type="button" className="btn btn-primary" onClick={() => setConfirm("execute")}>Run rollover now</button>}
        {r.status === "executed" && <span className="meta">Done: {r.executed_count} enrolment(s) created in {r.to_year}. Students now appear in their new classes.</span>}
      </div>
      <div className="table-wrap" tabIndex={0}><table className="data"><caption className="sr-only">Students in this rollover</caption>
        <thead><tr><th scope="col">Student</th><th scope="col">Now in</th><th scope="col">Outcome</th><th scope="col">Next year in</th><th scope="col">Note</th><th scope="col"></th></tr></thead>
        <tbody>{rows.map((x) => (
          <tr key={x.student_id}>
            <td><Link href={`/app/students/${x.student_id}`}>{x.full_name ?? x.admission_no}</Link> <span className="meta">{x.admission_no}</span></td>
            <td>{x.from_section ?? "—"}</td><td><StatusBadge status={x.outcome} /></td><td>{x.target_section ?? "—"}</td>
            <td>{x.exception_reason ?? ""}</td>
            <td>{r.status === "previewed" && can("academics.rollover.administer") && <button type="button" className="btn btn-ghost btn-sm" onClick={() => { setEdit(x); setOutcome(x.outcome === "promoted" ? "retained" : "promoted"); setReason(""); setErr(null); }}>Change</button>}</td>
          </tr>))}
        </tbody></table></div>
      <ConfirmDialog open={!!edit} title={`Change outcome for ${edit?.full_name ?? ""}`} confirmLabel="Save change" onCancel={() => setEdit(null)}
        onConfirm={() => { const e = edit!; setEdit(null); call(`/academics/rollover/${id}/exceptions`, { student_id: e.student_id, outcome, reason }, () => `${e.full_name}: ${humanize(outcome)}.`); }}>
        <Field id="ro-out" label="Outcome" hint={OUTCOME_HELP[outcome]}>{(a) => <select {...a} className="select" value={outcome} onChange={(e) => setOutcome(e.target.value)}>{Object.keys(OUTCOME_HELP).map((k) => <option key={k} value={k}>{humanize(k)}</option>)}</select>}</Field>
        <Field id="ro-reason" label="Reason" required hint="At least 5 characters; kept in the student's timeline">{(a) => <input {...a} className="input" value={reason} onChange={(e) => setReason(e.target.value)} />}</Field>
      </ConfirmDialog>
      <ConfirmDialog open={!!confirm} title={confirm === "approve" ? "Approve this rollover?" : "Run the rollover now?"} confirmLabel={confirm === "approve" ? "Approve" : "Run rollover"} onCancel={() => setConfirm(null)}
        body={<p>{confirm === "approve" ? "You confirm the outcomes above. The preparer then runs it." : `This creates next-year enrolments for ${(r.counts.promoted ?? 0) + (r.counts.retained ?? 0) + (r.counts.backlog ?? 0)} student(s) and closes this year's enrolments with their outcome.`}</p>}
        onConfirm={() => { const c = confirm; setConfirm(null); if (c === "approve") call(`/academics/rollover/${id}/approve`, {}, () => "Approved. The preparer can now run it."); else call(`/academics/rollover/${id}/execute`, {}, (x) => `Rollover complete: ${x.created_now ?? 0} new enrolment(s).`); }} />
    </section>
  );
}

export default function Page() {
  return <ModuleGate slug="rollover"><Rollover /></ModuleGate>;
}
