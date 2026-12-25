"use client";

import { useState } from "react";
import { ModuleGate } from "@/components/app/ModuleGate";
import { Field, PageHead, StatusBadge, Tabs } from "@/design/components";
import { ApiErrorView, EmptyState, LoadingState } from "@/design/states";
import { api, apiDownload } from "@/lib/api";
import { formatDateTime } from "@/lib/format";
import { useSession } from "@/lib/session";
import { useApi } from "@/lib/useApi";

type DField = { name: string; type: string; label: string; sensitive: boolean };
type Dataset = { key: string; label: string; description: string; fields: DField[]; starters?: { name: string; spec: Spec }[] };
type Filter = { field: string; op: string; value: string };
type Spec = { dataset: string; fields?: string[]; group_by?: string[]; aggregations?: { fn: string; field?: string }[]; filters?: { field: string; op: string; value: unknown }[]; sort?: { field: string; dir: string }[]; limit?: number };
type Result = { columns: string[]; rows: Record<string, unknown>[]; row_count: number; capped: boolean; suppressed_small_cohorts: number };
type Def = { id: string; key: string; name: string; dataset: string; dataset_label: string | null; current_version: number; can_run: boolean; author: string | null; created_at: string | null; schedules: number };
type DefDetail = { id: string; name: string; current_version: number; spec: Spec | null; versions: { version_no: number; author: string | null; created_at: string | null }[]; schedules: { id: string; frequency: string; active: boolean; recipients: string[]; last_run_at: string | null }[] };
type Export = { id: string; report: string | null; status: string; rows: number; created_at: string | null; expires_at: string; available: boolean };
type Person = { id: string; name: string; can_export: boolean };

const OPS: Record<string, string> = { eq: "is", ne: "is not", contains: "contains", gt: "more than", ge: "at least", lt: "less than", le: "at most" };

function Reports() {
  const [tab, setTab] = useState("ready");
  const [load, setLoad] = useState<{ def: DefDetail } | null>(null);
  return (
    <>
      <PageHead title="Reports" crumbs={[{ href: "/app", label: "Home" }, { label: "Reports" }]}>
        <p className="muted">Build a list or a summary from approved data, then download it or save it to run again. You only ever see records and fields your role allows, and the same check runs again for everyone who receives a scheduled copy.</p>
      </PageHead>
      <Tabs tabs={[{ id: "ready", label: "Ready-made" }, { id: "build", label: "Build a report" }, { id: "saved", label: "Saved reports" }, { id: "mine", label: "Sent to me" }]} active={tab} onChange={setTab} label="Reports" />
      <div role="tabpanel" id={`panel-${tab}`} aria-labelledby={`tab-${tab}`} className="stack">
        {tab === "ready" && <ReadyMade onOpen={(name, spec) => { setLoad({ def: { id: "", name, current_version: 0, spec, versions: [], schedules: [] } }); setTab("build"); }} />}
        {tab === "build" && <Builder key={load ? `${load.def.id}-${load.def.name}` : "new"} loaded={load?.def ?? null} onSaved={() => setTab("saved")} />}
        {tab === "saved" && <Saved onOpen={(def) => { setLoad({ def }); setTab("build"); }} />}
        {tab === "mine" && <Mine />}
      </div>
    </>
  );
}

function Builder({ loaded, onSaved }: { loaded: DefDetail | null; onSaved: () => void }) {
  const { caps } = useSession();
  const can = (p: string) => !!caps?.permissions.includes(p);
  const cat = useApi<Dataset[]>("/reports/catalog");
  const s0 = loaded?.spec;
  const [dataset, setDataset] = useState(s0?.dataset ?? "");
  const [mode, setMode] = useState<"list" | "summary">(s0?.aggregations?.length ? "summary" : "list");
  const [fields, setFields] = useState<string[]>(s0?.fields ?? []);
  const [groupBy, setGroupBy] = useState(s0?.group_by?.[0] ?? "");
  // Totals beside the count: one function per numeric field (sum/avg/min/max), e.g. "Balance (₹)" summed.
  const [measures, setMeasures] = useState<Record<string, string>>(() => Object.fromEntries((s0?.aggregations ?? []).filter((a) => a.fn !== "count" && a.field).map((a) => [a.field!, a.fn])));
  const [filters, setFilters] = useState<Filter[]>((s0?.filters ?? []).map((f) => ({ field: f.field, op: f.op, value: String(f.value) })));
  const [sort, setSort] = useState(s0?.sort?.[0]?.field ?? "");
  const [dir, setDir] = useState(s0?.sort?.[0]?.dir ?? "asc");
  const [result, setResult] = useState<Result | null>(null);
  const [err, setErr] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);
  const [saveName, setSaveName] = useState(loaded?.name ?? "");
  const [msg, setMsg] = useState<string | null>(null);

  if (cat.loading || !cat.data) return cat.error ? <ApiErrorView error={cat.error} onRetry={cat.reload} /> : <LoadingState />;
  if (!cat.data.length) return <EmptyState title="No data you can report on">Your role has no report datasets switched on.</EmptyState>;
  const ds = cat.data.find((d) => d.key === dataset) ?? null;
  const fieldOf = (n: string) => ds?.fields.find((f) => f.name === n);
  const measureCols = Object.entries(measures).filter(([, fn]) => fn).map(([f, fn]) => `${fn}_${f}`);
  const columns = mode === "summary" ? [groupBy, "count", ...measureCols].filter(Boolean) : fields;

  function spec(): Spec {
    const flt = filters.filter((f) => f.field && f.value !== "").map((f) => ({ field: f.field, op: f.op, value: fieldOf(f.field)?.type === "number" ? Number(f.value) : fieldOf(f.field)?.type === "bool" ? f.value === "true" : f.value }));
    const base: Spec = { dataset, filters: flt, limit: 500 };
    if (mode === "summary") Object.assign(base, { fields: [], group_by: groupBy ? [groupBy] : [], aggregations: [{ fn: "count" }, ...Object.entries(measures).filter(([, fn]) => fn).map(([field, fn]) => ({ fn, field }))] });
    else base.fields = fields;
    if (sort && columns.includes(sort)) base.sort = [{ field: sort, dir }];
    return base;
  }
  async function run(e: React.FormEvent) {
    e.preventDefault(); setErr(null); setMsg(null); setBusy(true);
    try { setResult(await api<Result>("/reports/run", { body: { spec: spec() } })); } catch (x) { setErr(x); } finally { setBusy(false); }
  }
  async function download() {
    setErr(null);
    try { await apiDownload("/reports/export", { spec: spec() }, `${(saveName || ds?.label || "report").replace(/[^A-Za-z0-9_-]+/g, "-").toLowerCase()}.csv`); } catch (x) { setErr(x); }
  }
  async function save(e: React.FormEvent) {
    e.preventDefault(); setErr(null); setMsg(null);
    try {
      if (loaded?.id) { const r = await api<{ version: number }>(`/reports/definitions/${loaded.id}/versions`, { body: { spec: spec() } }); setMsg(`Saved as version ${r.version} of “${loaded.name}”.`); }
      else {
        const slug = saveName.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-+|-+$/g, "").slice(0, 45) || "report";
        const key = `${/^[a-z]/.test(slug) ? slug : `r-${slug}`}-${crypto.randomUUID().slice(0, 6)}`;
        await api("/reports/definitions", { body: { key, name: saveName, spec: spec() } });
        onSaved();
      }
    } catch (x) { setErr(x); }
  }
  const AGG: Record<string, string> = { sum: "Total", avg: "Average", min: "Lowest", max: "Highest" };
  const label = (n: string) => {
    if (n === "count") return "Number of records";
    const m = /^(sum|avg|min|max)_(.+)$/.exec(n);
    return m && fieldOf(m[2]) ? `${AGG[m[1]]} ${fieldOf(m[2])!.label}` : fieldOf(n)?.label ?? n;
  };
  const ready = !!ds && (mode === "summary" ? true : fields.length > 0);
  return (
    <>
      <form className="card stack" onSubmit={run} aria-labelledby="rb-h">
        <h2 id="rb-h" style={{ fontSize: 16, margin: 0 }}>{loaded?.id ? `Editing “${loaded.name}” (version ${loaded.current_version})` : loaded ? `Ready-made: ${loaded.name}` : "What do you want to see?"}</h2>
        <div className="grid-2">
          <Field id="rb-ds" label="Data" required hint={ds?.description}>{(a) => <select {...a} className="input" value={dataset} onChange={(e) => { setDataset(e.target.value); setFields([]); setGroupBy(""); setFilters([]); setSort(""); setResult(null); }}><option value="">Choose…</option>{cat.data!.map((d) => <option key={d.key} value={d.key}>{d.label}</option>)}</select>}</Field>
          {ds && (
            <fieldset><legend>Show</legend><div className="radio-row">
              <label><input type="radio" name="rb-mode" checked={mode === "list"} onChange={() => setMode("list")} /> A list of records</label>
              <label><input type="radio" name="rb-mode" checked={mode === "summary"} onChange={() => setMode("summary")} /> Counts</label>
            </div></fieldset>
          )}
        </div>
        {ds && mode === "list" && (
          <fieldset><legend>Columns</legend><div className="radio-row" style={{ flexWrap: "wrap" }}>{ds.fields.map((f) => (
            <label key={f.name}><input type="checkbox" checked={fields.includes(f.name)} onChange={(e) => setFields(e.target.checked ? [...fields, f.name] : fields.filter((x) => x !== f.name))} /> {f.label}{f.sensitive ? " (sensitive)" : ""}</label>))}
          </div></fieldset>
        )}
        {ds && mode === "summary" && (
          <>
            <Field id="rb-group" label="Count by" hint="Leave empty for one total.">{(a) => <select {...a} className="input" value={groupBy} onChange={(e) => setGroupBy(e.target.value)}><option value="">Total only</option>{ds.fields.filter((f) => f.type !== "number").map((f) => <option key={f.name} value={f.name}>{f.label}</option>)}</select>}</Field>
            {ds.fields.some((f) => f.type === "number") && (
              <fieldset><legend>Also show</legend><div className="radio-row" style={{ flexWrap: "wrap" }}>{ds.fields.filter((f) => f.type === "number").map((f) => (
                <span key={f.name}><label htmlFor={`rb-m-${f.name}`}>{f.label}</label>{" "}
                  <select id={`rb-m-${f.name}`} className="input" style={{ width: "auto" }} value={measures[f.name] ?? ""} onChange={(e) => setMeasures({ ...measures, [f.name]: e.target.value })}>
                    <option value="">—</option><option value="sum">Total</option><option value="avg">Average</option><option value="min">Lowest</option><option value="max">Highest</option></select></span>))}
              </div></fieldset>
            )}
          </>
        )}
        {ds && (
          <fieldset className="stack"><legend>Only include records where</legend>
            {filters.map((f, i) => (
              <div key={i} className="filter-bar">
                <label className="sr-only" htmlFor={`rf-f-${i}`}>Field</label>
                <select id={`rf-f-${i}`} className="input" value={f.field} onChange={(e) => setFilters(filters.map((x, j) => j === i ? { ...x, field: e.target.value } : x))}>{ds.fields.map((d) => <option key={d.name} value={d.name}>{d.label}</option>)}</select>
                <label className="sr-only" htmlFor={`rf-o-${i}`}>Condition</label>
                <select id={`rf-o-${i}`} className="input" value={f.op} onChange={(e) => setFilters(filters.map((x, j) => j === i ? { ...x, op: e.target.value } : x))}>{Object.entries(OPS).filter(([k]) => fieldOf(f.field)?.type === "number" || !["gt", "ge", "lt", "le"].includes(k)).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select>
                <label className="sr-only" htmlFor={`rf-v-${i}`}>Value</label>
                <input id={`rf-v-${i}`} className="input" style={{ maxWidth: 220 }} type={fieldOf(f.field)?.type === "number" ? "number" : "text"} value={f.value} onChange={(e) => setFilters(filters.map((x, j) => j === i ? { ...x, value: e.target.value } : x))} />
                <button type="button" className="btn btn-ghost btn-sm" onClick={() => setFilters(filters.filter((_, j) => j !== i))}>Remove<span className="sr-only"> condition {i + 1}</span></button>
              </div>))}
            <div><button type="button" className="btn btn-ghost btn-sm" onClick={() => setFilters([...filters, { field: ds.fields[0].name, op: "eq", value: "" }])}>Add a condition</button></div>
          </fieldset>
        )}
        {ds && columns.length > 0 && (
          <div className="filter-bar">
            <label htmlFor="rb-sort">Sort by</label>
            <select id="rb-sort" className="input" style={{ maxWidth: 220 }} value={sort} onChange={(e) => setSort(e.target.value)}><option value="">No order</option>{columns.map((c) => <option key={c} value={c}>{label(c)}</option>)}</select>
            <label htmlFor="rb-dir" className="sr-only">Direction</label>
            <select id="rb-dir" className="input" style={{ maxWidth: 160 }} value={dir} onChange={(e) => setDir(e.target.value)}><option value="asc">A to Z, low to high</option><option value="desc">Z to A, high to low</option></select>
          </div>
        )}
        {err ? <ApiErrorView error={err} /> : null}
        <div className="btn-row">
          <button type="submit" className="btn btn-primary btn-sm" disabled={!ready || busy}>{busy ? "Running…" : "Run report"}</button>
          {ready && can("studio.report.export") && <button type="button" className="btn btn-ghost btn-sm" onClick={download}>Download CSV</button>}
        </div>
      </form>
      {msg && <p role="status" className="card next-step">{msg}</p>}
      {result && (
        <section className="card stack" aria-labelledby="rr-h">
          <h2 id="rr-h" style={{ fontSize: 16, margin: 0 }}>{result.row_count} row{result.row_count === 1 ? "" : "s"}{result.capped ? " (first 500 shown; refine the conditions to see the rest)" : ""}</h2>
          {result.suppressed_small_cohorts > 0 && <p className="meta">{result.suppressed_small_cohorts} small group{result.suppressed_small_cohorts === 1 ? " is" : "s are"} hidden to protect privacy.</p>}
          {!result.rows.length ? <p className="meta">Nothing matches.</p> : (
            <div className="table-wrap" tabIndex={0}><table className="data"><caption className="sr-only">Report result</caption>
              <thead><tr>{result.columns.map((c) => <th key={c} scope="col">{label(c)}</th>)}</tr></thead>
              <tbody>{result.rows.map((r, i) => <tr key={i}>{result.columns.map((c) => <td key={c}>{r[c] === null || r[c] === undefined ? "—" : String(r[c])}</td>)}</tr>)}</tbody>
            </table></div>
          )}
          {can("studio.report.author") && (
            <form className="filter-bar" onSubmit={save}>
              {!loaded?.id && <><label htmlFor="rs-name">Save as</label><input id="rs-name" className="input" style={{ maxWidth: 280 }} required minLength={2} maxLength={200} value={saveName} onChange={(e) => setSaveName(e.target.value)} /></>}
              <button type="submit" className="btn btn-ghost btn-sm">{loaded?.id ? "Save as a new version" : "Save report"}</button>
            </form>
          )}
        </section>
      )}
    </>
  );
}

/** One-click starting points for the common school and college reports; each opens in the builder to run or adjust. */
function ReadyMade({ onOpen }: { onOpen: (name: string, spec: Spec) => void }) {
  const cat = useApi<Dataset[]>("/reports/catalog");
  if (cat.loading || !cat.data) return cat.error ? <ApiErrorView error={cat.error} onRetry={cat.reload} /> : <LoadingState />;
  const ds = cat.data.filter((d) => d.starters?.length);
  if (!ds.length) return <EmptyState title="No ready-made reports for your role">Build your own under Build a report.</EmptyState>;
  return (
    <div className="grid-2">{ds.map((d) => (
      <section key={d.key} className="card stack" aria-labelledby={`rm-${d.key}`}>
        <h2 id={`rm-${d.key}`} className="h3">{d.label}</h2>
        <p className="meta">{d.description}</p>
        <ul className="item-list">{d.starters!.map((s) => <li key={s.name}>{s.name} <button type="button" className="btn btn-ghost btn-sm" aria-label={`Open ${s.name}`} onClick={() => onOpen(s.name, s.spec)}>Open</button></li>)}</ul>
      </section>))}
    </div>
  );
}

function Saved({ onOpen }: { onOpen: (d: DefDetail) => void }) {
  const list = useApi<Def[]>("/reports/definitions");
  const [sel, setSel] = useState<string | null>(null);
  if (list.loading) return <LoadingState />;
  if (list.error) return <ApiErrorView error={list.error} onRetry={list.reload} />;
  if (!list.data?.length) return <EmptyState title="No saved reports yet">Build one and choose Save report.</EmptyState>;
  return (
    <>
      <div className="card"><div className="table-wrap" tabIndex={0}><table className="data"><caption className="sr-only">Saved reports</caption>
        <thead><tr><th scope="col">Report</th><th scope="col">Data</th><th scope="col">Version</th><th scope="col">Schedules</th></tr></thead>
        <tbody>{list.data.map((d) => (
          <tr key={d.id}><td><button type="button" className="linklike" aria-expanded={sel === d.id} onClick={() => setSel(sel === d.id ? null : d.id)}>{d.name}</button>
            <div className="meta">{d.author ? `By ${d.author}` : ""}{d.created_at ? ` · ${formatDateTime(d.created_at)}` : ""}</div></td>
            <td>{d.dataset_label ?? <span className="meta">Not available to you</span>}</td><td>{d.current_version}</td><td>{d.schedules || "—"}</td></tr>))}
        </tbody></table></div></div>
      {sel && <SavedDetail key={sel} id={sel} canRun={!!list.data.find((d) => d.id === sel)?.can_run} onOpen={onOpen} onChange={list.reload} />}
    </>
  );
}

function SavedDetail({ id, canRun, onOpen, onChange }: { id: string; canRun: boolean; onOpen: (d: DefDetail) => void; onChange: () => void }) {
  const { caps } = useSession();
  const scheduling = caps?.features["export.scheduled"]?.state === "enabled";
  const author = !!caps?.permissions.includes("studio.report.author") && scheduling;
  const d = useApi<DefDetail>(`/reports/definitions/${id}`);
  const people = useApi<Person[]>(author ? "/reports/recipients" : null);
  const [freq, setFreq] = useState("weekly");
  const [to, setTo] = useState<string[]>([]);
  const [msg, setMsg] = useState<string | null>(null);
  const [err, setErr] = useState<unknown>(null);
  if (d.loading || !d.data) return d.error ? <ApiErrorView error={d.error} /> : <LoadingState />;
  const r = d.data;
  async function schedule(e: React.FormEvent) {
    e.preventDefault(); setErr(null); setMsg(null);
    try { await api(`/reports/definitions/${id}/schedules`, { body: { frequency: freq, recipient_user_ids: to } }); setTo([]); setMsg("Schedule added."); d.reload(); onChange(); } catch (x) { setErr(x); }
  }
  async function runNow(sid: string) {
    setErr(null); setMsg(null);
    try {
      const res = await api<{ exports: { status: string }[] }>(`/reports/schedules/${sid}/run`, { body: {} });
      const ok = res.exports.filter((x) => x.status === "ready").length;
      setMsg(`Sent to ${ok} of ${res.exports.length}. ${res.exports.length - ok ? "The others no longer have permission to receive it." : ""}`.trim()); d.reload();
    } catch (x) { setErr(x); }
  }
  return (
    <section className="card stack" aria-labelledby="sd-h">
      <div className="filter-bar"><h2 id="sd-h" style={{ fontSize: 17, margin: 0, flex: 1 }}>{r.name}</h2>
        {canRun && r.spec && <button type="button" className="btn btn-primary btn-sm" onClick={() => onOpen(r)}>Open in builder</button>}</div>
      {msg && <p role="status" className="card next-step">{msg}</p>}
      {err ? <ApiErrorView error={err} /> : null}
      <p className="meta">Versions: {r.versions.map((v) => `${v.version_no}${v.author ? ` by ${v.author}` : ""}`).join(" · ")}</p>
      <h3 style={{ fontSize: 15, margin: 0 }}>Schedules</h3>
      {!scheduling && <p className="meta">Scheduled exports are not part of your institution&apos;s plan.</p>}
      {!r.schedules.length ? <p className="meta">Not scheduled.</p> : (
        <ul className="item-list">{r.schedules.map((s) => (
          <li key={s.id}><span style={{ flex: 1 }}><strong>{s.frequency[0].toUpperCase() + s.frequency.slice(1)}</strong> to {s.recipients.join(", ")}<div className="meta">{s.last_run_at ? `Last sent ${formatDateTime(s.last_run_at)}` : "Not sent yet"}</div></span>
            {author && s.active && <button type="button" className="btn btn-ghost btn-sm" onClick={() => runNow(s.id)}>Send now</button>}</li>))}
        </ul>
      )}
      {author && people.data && (
        <form className="stack" onSubmit={schedule} aria-label="Add a schedule">
          <Field id="sc-freq" label="How often">{(a) => <select {...a} className="input" style={{ maxWidth: 200 }} value={freq} onChange={(e) => setFreq(e.target.value)}><option value="daily">Daily</option><option value="weekly">Weekly</option><option value="monthly">Monthly</option></select>}</Field>
          <fieldset><legend>Send to</legend><div className="radio-row" style={{ flexWrap: "wrap" }}>{people.data.filter((p) => p.can_export).map((p) => (
            <label key={p.id}><input type="checkbox" checked={to.includes(p.id)} onChange={(e) => setTo(e.target.checked ? [...to, p.id] : to.filter((x) => x !== p.id))} /> {p.name}</label>))}
          </div><p className="meta">Only people allowed to export reports are listed.</p></fieldset>
          <div><button type="submit" className="btn btn-ghost btn-sm" disabled={!to.length}>Add schedule</button></div>
        </form>
      )}
    </section>
  );
}

function Mine() {
  const list = useApi<Export[]>("/reports/exports/mine");
  const [err, setErr] = useState<unknown>(null);
  async function open(id: string) {
    setErr(null);
    try { const r = await api<{ url: string }>(`/reports/exports/${id}/link`); window.location.assign(r.url); } catch (x) { setErr(x); }
  }
  if (list.loading) return <LoadingState />;
  if (list.error) return <ApiErrorView error={list.error} onRetry={list.reload} />;
  if (!list.data?.length) return <EmptyState title="Nothing has been sent to you" />;
  return (
    <div className="card stack">
      {err ? <ApiErrorView error={err} /> : null}
      <p className="meta">Download links last two days.</p>
      <ul className="item-list">{list.data.map((e) => (
        <li key={e.id}><span style={{ flex: 1 }}><strong>{e.report ?? "Report"}</strong> <span className="meta">{e.rows} rows{e.created_at ? ` · ${formatDateTime(e.created_at)}` : ""}</span></span>
          {e.status !== "ready" ? <StatusBadge status={e.status} /> : e.available ? <button type="button" className="btn btn-ghost btn-sm" onClick={() => open(e.id)}>Download<span className="sr-only"> {e.report}</span></button> : <span className="meta">Expired</span>}</li>))}
      </ul>
    </div>
  );
}

export default function Page() {
  return <ModuleGate slug="reports"><Reports /></ModuleGate>;
}
