"use client";

import { type ReactNode, useState } from "react";
import { ApiErrorView } from "@/design/states";
import { api } from "@/lib/api";

export type ImportResult = { rows: number; valid: number; errors: { line: number; field: string; message: string }[]; error_count: number; applied: boolean } & Record<string, unknown>;

/**
 * CSV import panel: choose a file (read in the browser) or paste, check it (dry run), then import.
 * The server applies all rows or none, so "Import" is offered only after a clean check of the same text.
 */
export function CsvImport({ id, path, extra = {}, template, summary, applyLabel = "Import", onApplied, children }: {
  id: string; path: string; extra?: Record<string, unknown>; template: string; applyLabel?: string;
  summary: (r: ImportResult) => ReactNode; onApplied?: (r: ImportResult) => void; children?: ReactNode;
}) {
  const [text, setText] = useState("");
  const [checked, setChecked] = useState<{ text: string; r: ImportResult } | null>(null);
  const [done, setDone] = useState<ImportResult | null>(null);
  const [err, setErr] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);
  async function run(dry: boolean) {
    setErr(null); setBusy(true); if (dry) setDone(null);
    try {
      const r = await api<ImportResult>(path, { body: { ...extra, csv: text, dry_run: dry } });
      if (dry) setChecked({ text, r }); else { setDone(r); setChecked(null); if (r.applied) { setText(""); onApplied?.(r); } }
    } catch (x) { setErr(x); } finally { setBusy(false); }
  }
  async function pick(f: File | undefined) {
    if (!f) return;
    if (f.size > 1_000_000) { setErr(new Error("The file is larger than 1 MB. Split it into smaller files.")); return; }
    setText(await f.text()); setChecked(null); setDone(null);
  }
  const ready = checked && checked.text === text && checked.r.error_count === 0;
  const res = done ?? checked?.r;
  return (
    <div className="stack">
      {children}
      <details>
        <summary>Column layout</summary>
        <pre className="code-block">{template}</pre>
      </details>
      <label htmlFor={`${id}-file`}>Choose a CSV file</label>
      <input id={`${id}-file`} type="file" accept=".csv,text/csv" onChange={(e) => pick(e.target.files?.[0])} />
      <label htmlFor={`${id}-text`}>Or paste the rows (first line is the header)</label>
      <textarea id={`${id}-text`} className="input" rows={6} value={text} onChange={(e) => { setText(e.target.value); setDone(null); }} spellCheck={false} style={{ fontFamily: "monospace" }} />
      <div className="btn-row">
        <button type="button" className="btn btn-ghost" disabled={busy || text.trim().length < 3} onClick={() => run(true)}>Check file</button>
        <button type="button" className="btn btn-primary" disabled={busy || !ready} onClick={() => run(false)}>{applyLabel}</button>
      </div>
      {err ? <ApiErrorView error={err} /> : null}
      {res && (
        <div role="status" className={res.error_count ? "error-text" : "next-step"}>
          {done?.applied ? "Imported. " : res.error_count ? `${res.error_count} problem(s) found. Nothing was imported. ` : "No problems found. "}
          {summary(res)}
        </div>
      )}
      {res && res.error_count > 0 && (
        <div className="table-wrap" tabIndex={0}><table className="data"><caption className="sr-only">Problems in the file</caption>
          <thead><tr><th scope="col">Line</th><th scope="col">Column</th><th scope="col">Problem</th></tr></thead>
          <tbody>{res.errors.map((e, i) => <tr key={i}><td>{e.line}</td><td>{e.field}</td><td>{e.message}</td></tr>)}</tbody>
        </table></div>
      )}
    </div>
  );
}
