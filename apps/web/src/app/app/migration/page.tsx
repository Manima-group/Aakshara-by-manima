"use client";

import { useEffect, useState } from "react";
import { ModuleGate } from "@/components/app/ModuleGate";
import { Field, MoneyText, PageHead, StatusBadge } from "@/design/components";
import { ApiErrorView, EmptyState, LoadingState } from "@/design/states";
import { api, apiUpload } from "@/lib/api";
import { formatDateTime, humanize } from "@/lib/format";
import { useSession } from "@/lib/session";
import { useApi } from "@/lib/useApi";

type Project = { id: string; name: string; source_system: string; status: string; quality_score: number | null; requester: string | null; approver: string | null; requested_by_me: boolean; approved_mapping_version: number | null; checkpoint: { last_row_no?: number }; inventory: Record<string, number>; cutover_at: string | null; created_at: string | null };
type Rule = { from: string; transform?: string[]; required?: boolean };
type Job = { id: string; kind: string; status: string; progress: number | null; total: number | null; result: Record<string, unknown> | null; error: string | null; at: string | null };
type Recon = { status: string; source_rows: number; expected_students: number; mapped_students: number; missing: string[]; opening_balance_expected_minor: number; opening_balance_imported_minor: number; rejected_rows: number; balanced: boolean; opening_balance_ledger_minor?: number; opening_balances_not_posted?: number; enrolled_students?: number; fee_history?: { source_payments: number; imported_payments: number; source_payments_minor: number; imported_payments_minor: number; source_refunds: number; imported_refunds: number; source_refunds_minor: number; imported_refunds_minor: number; missing_receipt_refs: string[] } };
type Detail = Project & { mapping: { version_no: number; rules: { entity: string; source_id: string; fields: Record<string, Rule> } } | null; jobs: Job[]; reconciliation: Recon | null; issue_counts: Record<string, number>; files: { id: string; name: string; rows: number; batch_label: string }[]; batches: { batch_no: number; rows: number }[] };
type Issue = { row: number; field: string | null; severity: string; message: string };
type Preset = { key: string; label: string };
type Rollback = { students: { created: number; modified_since_import: number; safe_to_remove: number }; guardians: { created: number }; opening_balances: number; enrollments: number };

const SOURCE: Record<string, string> = { legacy_school_erp_csv: "School ERP export (CSV)", college_sheet: "College spreadsheet" };
const STEPS = [["draft", "Create"], ["staged", "Upload files"], ["dry_run_done", "Check (dry run)"], ["approved", "Approve"], ["executed", "Import"], ["reconciled", "Reconcile"], ["cut_over", "Go live"]] as const;
const ORDER = ["draft", "staged", "dry_run_done", "approved", "executing", "executed", "reconciled", "cut_over"];

function Migration() {
  const { caps } = useSession();
  const admin = !!caps?.permissions.includes("migration.project.administer");
  const list = useApi<Project[]>("/migration/projects");
  const presets = useApi<Preset[]>("/migration/presets");
  const [sel, setSel] = useState<string | null>(null);
  const [nf, setNf] = useState({ name: "", source_system: "legacy_school_erp_csv" });
  const [adding, setAdding] = useState(false);
  const [err, setErr] = useState<unknown>(null);
  async function create(e: React.FormEvent) {
    e.preventDefault(); setErr(null);
    try { const p = await api<Project>("/migration/projects", { body: nf }); setAdding(false); setSel(p.id); list.reload(); } catch (x) { setErr(x); }
  }
  return (
    <>
      <PageHead title="Migration Centre" crumbs={[{ href: "/app", label: "Home" }, { label: "Migration Centre" }]}
        actions={admin && !adding ? <button type="button" className="btn btn-primary btn-sm" onClick={() => setAdding(true)}>New migration</button> : undefined}>
        <p className="muted">Bring records over from your old system safely: upload, check every row without changing anything, get a second person&apos;s approval, import in resumable batches, reconcile the totals, then go live.</p>
      </PageHead>
      {adding && (
        <form className="card stack" onSubmit={create} aria-labelledby="nm-h">
          <h2 id="nm-h" style={{ fontSize: 16, margin: 0 }}>New migration</h2>
          <div className="grid-2">
            <Field id="nm-name" label="Name" required>{(a) => <input {...a} className="input" minLength={2} maxLength={200} value={nf.name} onChange={(e) => setNf({ ...nf, name: e.target.value })} />}</Field>
            <Field id="nm-src" label="Coming from">{(a) => <select {...a} className="input" value={nf.source_system} onChange={(e) => setNf({ ...nf, source_system: e.target.value })}>{(presets.data ?? []).map((p) => <option key={p.key} value={p.key}>{SOURCE[p.key] ?? p.label}</option>)}</select>}</Field>
          </div>
          {err ? <ApiErrorView error={err} /> : null}
          <div className="btn-row"><button type="submit" className="btn btn-primary btn-sm">Create</button><button type="button" className="btn btn-ghost btn-sm" onClick={() => setAdding(false)}>Cancel</button></div>
        </form>
      )}
      <div className="card">
        {list.loading ? <LoadingState /> : list.error ? <ApiErrorView error={list.error} onRetry={list.reload} /> : !list.data?.length ? <EmptyState title="No migrations yet" /> : (
          <div className="table-wrap" tabIndex={0}><table className="data"><caption className="sr-only">Migrations</caption>
            <thead><tr><th scope="col">Migration</th><th scope="col">From</th><th scope="col" className="num">Quality</th><th scope="col">Status</th></tr></thead>
            <tbody>{list.data.map((p) => (
              <tr key={p.id}><td><button type="button" className="linklike" aria-expanded={sel === p.id} onClick={() => setSel(sel === p.id ? null : p.id)}>{p.name}</button><div className="meta">{p.requester ? `Started by ${p.requester}` : ""}{p.created_at ? ` · ${formatDateTime(p.created_at)}` : ""}</div></td>
                <td>{SOURCE[p.source_system] ?? humanize(p.source_system)}</td><td className="num">{p.quality_score != null ? `${p.quality_score}%` : "—"}</td><td><StatusBadge status={p.status} /></td></tr>))}
            </tbody></table></div>
        )}
      </div>
      {sel && <ProjectView key={sel} id={sel} onChange={list.reload} />}
    </>
  );
}

function ProjectView({ id, onChange }: { id: string; onChange: () => void }) {
  const { caps } = useSession();
  const can = (p: string) => !!caps?.permissions.includes(p);
  const d = useApi<Detail>(`/migration/projects/${id}`);
  const [file, setFile] = useState<File | null>(null);
  const [note, setNote] = useState("");
  const [confirm, setConfirm] = useState("");
  const [batch, setBatch] = useState("500");
  const [showIssues, setShowIssues] = useState(false);
  const issues = useApi<Issue[]>(showIssues ? `/migration/projects/${id}/issues` : null);
  const [rb, setRb] = useState<Rollback | null>(null);
  const [msg, setMsg] = useState<string | null>(null);
  const [err, setErr] = useState<unknown>(null);
  const busy = d.data?.jobs.some((j) => j.status === "queued" || j.status === "running") ?? false;
  const { reload } = d;
  useEffect(() => {
    if (!busy) return;
    const t = setInterval(() => { reload(); onChange(); }, 2000);
    return () => clearInterval(t);
  }, [busy, reload, onChange]);
  const run = async (fn: () => Promise<unknown>, done: string) => { setErr(null); setMsg(null); try { await fn(); setMsg(done); d.reload(); onChange(); } catch (x) { setErr(x); } };
  if (d.loading && !d.data) return <LoadingState />;
  if (!d.data) return d.error ? <ApiErrorView error={d.error} /> : null;
  const p = d.data;
  const at = ORDER.indexOf(p.status);
  const stepDone = (s: string) => ORDER.indexOf(s) <= at;
  const errors = p.issue_counts.error ?? 0;
  const warnings = p.issue_counts.warning ?? 0;
  const lastDry = p.jobs.find((j) => j.kind === "dry_run");
  const lastExec = p.jobs.find((j) => j.kind === "execute");
  return (
    <section className="card stack" aria-labelledby="mp-h">
      <h2 id="mp-h" style={{ fontSize: 18, margin: 0 }}>{p.name}</h2>
      <ol className="radio-row" aria-label="Progress" style={{ flexWrap: "wrap", listStyle: "none", padding: 0 }}>{STEPS.map(([s, l], i) => (
        <li key={s} aria-current={p.status === s ? "step" : undefined} className={stepDone(s) ? "" : "meta"}>{stepDone(s) ? "✓" : `${i + 1}.`} {l}</li>))}
      </ol>
      {p.status === "cancelled" && <p className="card row-warn">This migration was cancelled.</p>}
      {msg && <p role="status" className="card next-step">{msg}</p>}
      {err ? <ApiErrorView error={err} /> : null}
      {busy && <p role="status" className="card next-step">Working… {p.jobs[0].progress != null && p.jobs[0].total ? `${p.jobs[0].progress} of ${p.jobs[0].total} rows` : ""}</p>}

      {/* files */}
      <h3 style={{ fontSize: 15, margin: "12px 0 0" }}>Files</h3>
      {!p.files.length ? <p className="meta">No files yet.</p> : <ul className="item-list">{p.files.map((f) => <li key={f.id}><span style={{ flex: 1 }}>{f.name}</span><span className="meta">{f.rows} rows · {f.batch_label}</span></li>)}</ul>}
      {can("migration.project.administer") && ["draft", "staged", "dry_run_done", "approved", "executed", "reconciled"].includes(p.status) && (
        <form className="filter-bar" onSubmit={(e) => { e.preventDefault(); if (!file) return; const fd = new FormData(); fd.append("file", file); fd.append("batch_label", ["executed", "reconciled"].includes(p.status) ? "delta" : "initial"); run(() => apiUpload(`/migration/projects/${id}/files`, fd), "File checked for viruses and staged. Run a dry run next.").then(() => setFile(null)); }}>
          <label htmlFor="mf-file">{["executed", "reconciled"].includes(p.status) ? "Add a later (delta) file" : "Upload CSV or Excel"}</label>
          <input id="mf-file" type="file" accept=".csv,.xlsx,text/csv,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet" onChange={(e) => setFile(e.target.files?.[0] ?? null)} />
          <button type="submit" className="btn btn-ghost btn-sm" disabled={!file}>Upload</button>
        </form>
      )}

      {/* mapping */}
      {p.mapping && (
        <details>
          <summary>How columns are read (mapping version {p.mapping.version_no})</summary>
          <div className="table-wrap" tabIndex={0}><table className="data"><caption className="sr-only">Column mapping</caption>
            <thead><tr><th scope="col">Aakshara field</th><th scope="col">From column</th><th scope="col">Clean-up</th><th scope="col">Required</th></tr></thead>
            <tbody>{Object.entries(p.mapping.rules.fields).map(([k, r]) => <tr key={k}><td>{humanize(k)}</td><td>{r.from}</td><td>{(r.transform ?? []).map((t) => humanize(t.replace(":", " "))).join(", ") || "—"}</td><td>{r.required ? "Yes" : "No"}</td></tr>)}</tbody>
          </table></div>
        </details>
      )}

      {/* dry run */}
      <h3 style={{ fontSize: 15, margin: "12px 0 0" }}>Check</h3>
      {lastDry ? <p className="meta">Last dry run {lastDry.at ? formatDateTime(lastDry.at) : ""}: <StatusBadge status={lastDry.status} /> · quality {p.quality_score ?? "—"}% · {errors} error{errors === 1 ? "" : "s"}, {warnings} warning{warnings === 1 ? "" : "s"}</p> : <p className="meta">Not checked yet. A dry run reads every row and changes nothing.</p>}
      <div className="btn-row">
        {can("migration.project.administer") && ["staged", "dry_run_done", "approved", "executed", "reconciled"].includes(p.status) && <button type="button" className="btn btn-ghost btn-sm" disabled={busy} onClick={() => run(() => api(`/migration/projects/${id}/dry-run`, { body: {} }), "Dry run started.")}>Run dry run</button>}
        {(errors + warnings) > 0 && <button type="button" className="btn btn-ghost btn-sm" aria-expanded={showIssues} onClick={() => setShowIssues(!showIssues)}>{showIssues ? "Hide problems" : "Show problems"}</button>}
        {(errors + warnings) > 0 && <a className="btn btn-ghost btn-sm" href={`/api/v1/migration/projects/${id}/error-report`} download>Download problem list (CSV)</a>}
      </div>
      {showIssues && (issues.loading || !issues.data ? <LoadingState /> : (
        <div className="table-wrap" tabIndex={0}><table className="data"><caption className="sr-only">Problems found</caption>
          <thead><tr><th scope="col" className="num">Line</th><th scope="col">Field</th><th scope="col">Severity</th><th scope="col">Problem</th></tr></thead>
          <tbody>{issues.data.slice(0, 200).map((i, n) => <tr key={n} className={i.severity === "error" ? "row-warn" : undefined}><td className="num">{i.row}</td><td>{i.field ? humanize(i.field) : "—"}</td><td>{humanize(i.severity)}</td><td>{i.message}</td></tr>)}</tbody>
        </table></div>
      ))}

      {/* approve */}
      {p.status === "dry_run_done" && can("migration.project.approve") && (p.requested_by_me ? <p className="meta">Waiting for someone other than {p.requester ?? "the requester"} to approve.</p> : (
        <form className="filter-bar" onSubmit={(e) => { e.preventDefault(); run(() => api(`/migration/projects/${id}/approve`, { body: { note } }), "Approved. The import can run now."); }}>
          <label htmlFor="ma-note">Approval note</label><input id="ma-note" className="input" style={{ maxWidth: 320 }} maxLength={1000} value={note} onChange={(e) => setNote(e.target.value)} />
          <button type="submit" className="btn btn-primary btn-sm">Approve import</button>
        </form>
      ))}
      {p.approver && <p className="meta">Approved by {p.approver} (mapping version {p.approved_mapping_version}).</p>}

      {/* execute */}
      {can("migration.project.execute") && ["approved", "executing"].includes(p.status) && (
        <form className="filter-bar" onSubmit={(e) => { e.preventDefault(); run(() => api(`/migration/projects/${id}/execute`, { body: { batch_size: Number(batch) } }), "Import started. It saves after every batch and can resume."); }}>
          <label htmlFor="mx-b">Rows per batch</label><input id="mx-b" className="input" style={{ maxWidth: 100 }} type="number" min={1} max={5000} value={batch} onChange={(e) => setBatch(e.target.value)} />
          <button type="submit" className="btn btn-primary btn-sm" disabled={busy}>{p.checkpoint?.last_row_no ? `Resume from row ${p.checkpoint.last_row_no}` : "Start import"}</button>
          {p.status === "executing" && <button type="button" className="btn btn-ghost btn-sm" onClick={() => run(() => api(`/migration/projects/${id}/cancel`, { body: {} }), "Stopping after the current batch.")}>Stop after this batch</button>}
        </form>
      )}
      {lastExec && <p className="meta">Last import {lastExec.at ? formatDateTime(lastExec.at) : ""}: <StatusBadge status={lastExec.status} />{lastExec.result ? ` · ${Object.entries(lastExec.result).filter(([, v]) => typeof v === "number").map(([k, v]) => `${humanize(k)} ${v}`).join(", ")}` : ""}</p>}

      {/* reconcile */}
      {can("migration.project.execute") && ["executed", "reconciled"].includes(p.status) && <div><button type="button" className="btn btn-ghost btn-sm" onClick={() => run(() => api(`/migration/projects/${id}/reconcile`, { body: {} }), "Reconciliation done.")}>Reconcile totals</button></div>}
      {p.reconciliation && (
        <div className={`card ${p.reconciliation.balanced ? "" : "row-warn"}`}>
          <strong>{p.reconciliation.balanced ? "Totals match" : "Totals do not match"}</strong>
          <ul className="meta" style={{ paddingLeft: 18 }}>
            <li>Students: {p.reconciliation.mapped_students} imported of {p.reconciliation.expected_students} expected</li>
            <li>Opening balances: <MoneyText minor={p.reconciliation.opening_balance_imported_minor} /> imported of <MoneyText minor={p.reconciliation.opening_balance_expected_minor} /></li>
            {p.reconciliation.opening_balance_ledger_minor != null && <li>In the fee ledger: <MoneyText minor={p.reconciliation.opening_balance_ledger_minor} />{p.reconciliation.opening_balances_not_posted ? ` (${p.reconciliation.opening_balances_not_posted} still being posted: check again in a minute)` : ""}</li>}
            {p.reconciliation.enrolled_students != null && <li>Enrolled in a class: {p.reconciliation.enrolled_students}</li>}
            {p.reconciliation.fee_history && (p.reconciliation.fee_history.source_payments + p.reconciliation.fee_history.source_refunds > 0) && <>
              <li>Past payments: {p.reconciliation.fee_history.imported_payments} of {p.reconciliation.fee_history.source_payments} (<MoneyText minor={p.reconciliation.fee_history.imported_payments_minor} /> of <MoneyText minor={p.reconciliation.fee_history.source_payments_minor} />)</li>
              <li>Past refunds: {p.reconciliation.fee_history.imported_refunds} of {p.reconciliation.fee_history.source_refunds} (<MoneyText minor={p.reconciliation.fee_history.imported_refunds_minor} /> of <MoneyText minor={p.reconciliation.fee_history.source_refunds_minor} />)</li>
              {p.reconciliation.fee_history.missing_receipt_refs.length > 0 && <li>Old receipt numbers missing: {p.reconciliation.fee_history.missing_receipt_refs.slice(0, 10).join(", ")}</li>}
            </>}
            <li>Rows rejected: {p.reconciliation.rejected_rows}</li>
            {p.reconciliation.missing.length > 0 && <li>Missing: {p.reconciliation.missing.slice(0, 10).join(", ")}{p.reconciliation.missing.length > 10 ? "…" : ""}</li>}
          </ul>
        </div>
      )}

      {/* cutover */}
      {p.status === "reconciled" && can("migration.project.approve") && (
        <form className="card stack row-warn" onSubmit={(e) => { e.preventDefault(); run(() => api(`/migration/projects/${id}/cutover`, { body: { confirm, note } }), "Live. Aakshara is now the system of record."); }}>
          <strong>Go live</strong>
          <p className="meta">This ends migration mode for the institution. Type CUTOVER to confirm.</p>
          <div className="filter-bar"><label htmlFor="mc-c">Confirm</label><input id="mc-c" className="input" style={{ maxWidth: 160 }} value={confirm} onChange={(e) => setConfirm(e.target.value)} />
            <button type="submit" className="btn btn-danger btn-sm" disabled={confirm !== "CUTOVER"}>Go live</button></div>
        </form>
      )}
      {p.cutover_at && <p className="meta">Went live {formatDateTime(p.cutover_at)}.</p>}

      {["executed", "reconciled", "cut_over"].includes(p.status) && (
        <div>
          <button type="button" className="btn btn-ghost btn-sm" onClick={async () => { setErr(null); try { setRb(await api<Rollback>(`/migration/projects/${id}/rollback-preview`)); } catch (x) { setErr(x); } }}>What would undoing this remove?</button>
          {rb && <p className="meta">Preview only, nothing is removed: {rb.students.created} students created ({rb.students.safe_to_remove} unchanged since import, {rb.students.modified_since_import} edited since), {rb.guardians.created} guardians, {rb.enrollments} class placements, {rb.opening_balances} opening balances.</p>}
        </div>
      )}
      {can("migration.project.execute") && ["draft", "staged", "dry_run_done", "approved"].includes(p.status) && <div><button type="button" className="btn btn-ghost btn-sm" onClick={() => run(() => api(`/migration/projects/${id}/cancel`, { body: {} }), "Migration cancelled.")}>Cancel migration</button></div>}
    </section>
  );
}

export default function Page() {
  return <ModuleGate slug="migration"><Migration /></ModuleGate>;
}
