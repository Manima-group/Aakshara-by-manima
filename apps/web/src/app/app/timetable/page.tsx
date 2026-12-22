"use client";

import { useState } from "react";
import { ModuleGate } from "@/components/app/ModuleGate";
import { ConfirmDialog, PageHead, StatusBadge, Tabs } from "@/design/components";
import { ApiErrorView, EmptyState, LoadingState } from "@/design/states";
import { api } from "@/lib/api";
import { formatDate, formatDateTime, humanize } from "@/lib/format";
import { useSession } from "@/lib/session";
import { useApi } from "@/lib/useApi";

type Slot = { id: string; day: number; period: number; duration: number; section_id: string; section: string | null; subject: string | null; subject_code: string | null; user_id: string; teacher: string | null; room: string | null };
type Grid = { version: number | null; days?: number; periods_per_day?: number; slots: Slot[] };
type Version = { id: string; version_no: number; status: string; generator: string; academic_year: string | null; slots: number; infeasible: boolean; published_at: string | null };
type VersionDetail = { id: string; version_no: number; status: string; days: number; periods_per_day: number; infeasibility: { code: string; detail?: string }[]; slots: Slot[]; conflicts: { kind: string; day: number; period: number }[] };
type Sec = { id: string; name: string; academic_year_id: string; enrolled: number };
type Year = { id: string; code: string; status: string };
type Sub = { id: string; status: string; slot: Slot | null; absent: string | null; substitute: string | null; candidates: { user_id: string; name: string | null }[] };

const DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];

function Timetable() {
  const { caps } = useSession();
  const can = (p: string) => !!caps?.permissions.includes(p);
  const admin = can("academics.timetable.administer");
  const [tab, setTab] = useState("mine");
  const tabs = [
    { id: "mine", label: "My timetable" },
    { id: "class", label: "Class timetable" },
    ...(admin ? [{ id: "versions", label: "Build & publish" }, { id: "subs", label: "Substitutions" }] : []),
  ];
  return (
    <>
      <PageHead title="Timetable" crumbs={[{ href: "/app", label: "Home" }, { label: "Timetable" }]}>
        <p className="muted">The published weekly timetable. Administrators build a draft (automatically or by hand), check clashes, then publish; the previous version is kept for history. Arrange a substitute when a teacher is away.</p>
      </PageHead>
      <Tabs tabs={tabs} active={tab} onChange={setTab} label="Timetable sections" />
      <div role="tabpanel" id={`panel-${tab}`} aria-labelledby={`tab-${tab}`} className="card">
        {tab === "mine" && <Mine />}
        {tab === "class" && <ClassGrid />}
        {tab === "versions" && <Versions canPublish={can("academics.timetable.publish")} />}
        {tab === "subs" && <Substitutions />}
      </div>
    </>
  );
}

function WeekGrid({ slots, days, periods, show }: { slots: Slot[]; days: number; periods: number; show: "section" | "teacher" }) {
  const at = new Map<string, Slot>();
  for (const s of slots) for (let p = s.period; p < s.period + s.duration; p++) at.set(`${s.day}:${p}`, s);
  return (
    <div className="table-wrap" tabIndex={0}><table className="data tt-grid"><caption className="sr-only">Weekly timetable</caption>
      <thead><tr><th scope="col">Day</th>{Array.from({ length: periods }, (_, p) => <th key={p} scope="col">P{p + 1}</th>)}</tr></thead>
      <tbody>{Array.from({ length: days }, (_, d) => (
        <tr key={d}><th scope="row">{DAYS[d]}</th>
          {Array.from({ length: periods }, (_, p) => {
            const s = at.get(`${d}:${p}`);
            return <td key={p}>{s ? <><strong>{s.subject_code ?? s.subject}</strong><br /><span className="meta">{show === "section" ? s.section : s.teacher}{s.room ? ` · ${s.room}` : ""}</span></> : <span className="muted">—</span>}</td>;
          })}
        </tr>))}
      </tbody></table></div>
  );
}

function Mine() {
  const g = useApi<Grid>("/academics/timetable/mine");
  if (g.loading) return <LoadingState />;
  if (g.error) return <ApiErrorView error={g.error} onRetry={g.reload} />;
  if (!g.data?.version) return <EmptyState title="No published timetable yet" />;
  if (!g.data.slots.length) return <EmptyState title="You have no periods in the published timetable">Use Class timetable to view a class.</EmptyState>;
  return <><p className="meta">Version {g.data.version} · {g.data.slots.length} periods a week</p><WeekGrid slots={g.data.slots} days={g.data.days ?? 5} periods={g.data.periods_per_day ?? 6} show="section" /></>;
}

/** Classes with students in the active academic year (the published timetable is for that year). */
function useActiveSections() {
  const years = useApi<Year[]>("/academics/years");
  const active = (years.data ?? []).find((y) => y.status === "active");
  const secs = useApi<Sec[]>(active ? `/academics/sections?academic_year_id=${active.id}` : null);
  return { secs: { ...secs, loading: years.loading || secs.loading, error: years.error || secs.error }, list: (secs.data ?? []).filter((s) => s.enrolled > 0) };
}

function ClassGrid() {
  const { secs, list } = useActiveSections();
  const [sid, setSid] = useState("");
  const id = sid || list[0]?.id || "";
  const g = useApi<Grid>(id ? `/academics/timetable/sections/${id}` : null);
  if (secs.loading) return <LoadingState />;
  if (secs.error) return <ApiErrorView error={secs.error} />;
  return (
    <div className="stack">
      <div className="filter-bar">
        <label htmlFor="tt-sec">Class</label>
        <select id="tt-sec" className="select" style={{ width: "auto" }} value={id} onChange={(e) => setSid(e.target.value)}>
          {list.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}
        </select>
      </div>
      {g.loading ? <LoadingState /> : g.error ? <ApiErrorView error={g.error} /> : !g.data?.version ? <EmptyState title="No published timetable yet" /> :
        <WeekGrid slots={g.data.slots} days={g.data.days ?? 5} periods={g.data.periods_per_day ?? 6} show="teacher" />}
    </div>
  );
}

function Versions({ canPublish }: { canPublish: boolean }) {
  const list = useApi<Version[]>("/academics/timetable/versions");
  const years = useApi<Year[]>("/academics/years");
  const [open, setOpen] = useState<string | null>(null);
  const [err, setErr] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);
  const active = (years.data ?? []).find((y) => y.status === "active");
  async function build() {
    if (!active) return;
    setErr(null); setBusy(true);
    try { const v = await api<{ id: string }>("/academics/timetable/versions", { body: { academic_year_id: active.id, mode: "solver" } }); list.reload(); setOpen(v.id); } catch (x) { setErr(x); } finally { setBusy(false); }
  }
  return (
    <div className="stack">
      <div className="filter-bar">
        <button type="button" className="btn btn-primary btn-sm" disabled={!active || busy} onClick={build}>{busy ? "Building…" : `Build a new draft for ${active?.code ?? "the active year"}`}</button>
        <span className="meta">Uses teaching assignments, rooms and teacher unavailability. Nothing changes for staff until you publish.</span>
      </div>
      {err ? <ApiErrorView error={err} /> : null}
      {list.loading ? <LoadingState /> : list.error ? <ApiErrorView error={list.error} /> : !list.data?.length ? <EmptyState title="No timetable versions yet" /> : (
        <div className="table-wrap" tabIndex={0}><table className="data"><caption className="sr-only">Timetable versions</caption>
          <thead><tr><th scope="col">Version</th><th scope="col">Year</th><th scope="col">Built</th><th scope="col">Periods</th><th scope="col">Status</th><th scope="col"><span className="sr-only">Open</span></th></tr></thead>
          <tbody>{list.data.map((v) => (
            <tr key={v.id}>
              <td>v{v.version_no}</td><td>{v.academic_year}</td><td>{v.generator === "solver" ? "Automatic" : "By hand"}</td><td>{v.slots}</td>
              <td><StatusBadge status={v.infeasible ? "blocked" : v.status} />{v.published_at ? <span className="meta"> · {formatDateTime(v.published_at)}</span> : null}</td>
              <td><button type="button" className="btn btn-ghost btn-sm" aria-expanded={open === v.id} onClick={() => setOpen(open === v.id ? null : v.id)}>{open === v.id ? "Close" : "Open"}</button></td>
            </tr>))}
          </tbody></table></div>
      )}
      {open && <VersionPanel key={open} id={open} canPublish={canPublish} onChange={list.reload} />}
    </div>
  );
}

function VersionPanel({ id, canPublish, onChange }: { id: string; canPublish: boolean; onChange: () => void }) {
  const v = useApi<VersionDetail>(`/academics/timetable/versions/${id}`);
  const [sec, setSec] = useState("");
  const [confirm, setConfirm] = useState(false);
  const [err, setErr] = useState<unknown>(null);
  const [msg, setMsg] = useState("");
  if (v.loading) return <LoadingState />;
  if (v.error) return <ApiErrorView error={v.error} />;
  const d = v.data!;
  const sections = [...new Map(d.slots.map((s) => [s.section_id, s.section ?? ""])).entries()].sort((a, b) => a[1].localeCompare(b[1]));
  const sid = sec || sections[0]?.[0] || "";
  async function publish() {
    setConfirm(false); setErr(null);
    try { await api(`/academics/timetable/versions/${id}/publish`, { body: {} }); setMsg("Published. Teachers and classes now see this version; the previous one is kept as history."); v.reload(); onChange(); } catch (x) { setErr(x); }
  }
  const problems = d.infeasibility.length + d.conflicts.length;
  return (
    <section className="card stack" aria-label={`Version ${d.version_no}`}>
      <h2 className="h4">Version {d.version_no} · <StatusBadge status={d.status} /></h2>
      {msg && <p role="status">{msg}</p>}
      {err ? <ApiErrorView error={err} /> : null}
      {problems > 0 && (
        <div className="card next-step"><strong>Needs attention before publishing:</strong>
          <ul>{d.infeasibility.map((x, i) => <li key={`i${i}`}>{humanize(x.code)}{x.detail ? `: ${x.detail}` : ""}</li>)}
            {d.conflicts.map((c, i) => <li key={`c${i}`}>{humanize(c.kind)} on {DAYS[c.day]} period {c.period + 1}</li>)}</ul>
        </div>
      )}
      {sections.length > 0 && <>
        <div className="filter-bar">
          <label htmlFor="tv-sec">Class</label>
          <select id="tv-sec" className="select" style={{ width: "auto" }} value={sid} onChange={(e) => setSec(e.target.value)}>
            {sections.map(([k, n]) => <option key={k} value={k}>{n}</option>)}
          </select>
        </div>
        <WeekGrid slots={d.slots.filter((s) => s.section_id === sid)} days={d.days} periods={d.periods_per_day} show="teacher" />
      </>}
      {d.status === "draft" && canPublish && <div><button type="button" className="btn btn-primary btn-sm" disabled={problems > 0 || !d.slots.length} onClick={() => setConfirm(true)}>Publish this version</button></div>}
      <ConfirmDialog open={confirm} title={`Publish version ${d.version_no}`} confirmLabel="Publish" onCancel={() => setConfirm(false)} onConfirm={publish}
        body="Every teacher, class and parent sees the new timetable immediately. The current version is kept as history." />
    </section>
  );
}

function Substitutions() {
  const [day, setDay] = useState(() => new Date().toLocaleDateString("en-CA"));
  const { list } = useActiveSections();
  const [sid, setSid] = useState("");
  const id = sid || list[0]?.id || "";
  const grid = useApi<Grid>(id ? `/academics/timetable/sections/${id}` : null);
  const subs = useApi<Sub[]>(`/academics/timetable/substitutions?on_date=${day}`);
  const [err, setErr] = useState<unknown>(null);
  const weekday = (new Date(`${day}T00:00:00`).getDay() + 6) % 7;
  const today = (grid.data?.slots ?? []).filter((s) => s.day === weekday).sort((a, b) => a.period - b.period);
  async function request(s: Slot) {
    setErr(null);
    try { await api("/academics/timetable/substitutions", { body: { slot_id: s.id, on_date: day } }); subs.reload(); } catch (x) { setErr(x); }
  }
  async function assign(r: Sub, user: string) {
    setErr(null);
    try { await api(`/academics/timetable/substitutions/${r.id}/assign`, { body: { substitute_user_id: user } }); subs.reload(); } catch (x) { setErr(x); }
  }
  return (
    <div className="stack">
      <div className="filter-bar">
        <label htmlFor="sb-day">Date</label>
        <input id="sb-day" className="input" type="date" style={{ width: "auto" }} value={day} onChange={(e) => setDay(e.target.value)} />
        <label htmlFor="sb-sec">Class</label>
        <select id="sb-sec" className="select" style={{ width: "auto" }} value={id} onChange={(e) => setSid(e.target.value)}>
          {list.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}
        </select>
      </div>
      {err ? <ApiErrorView error={err} /> : null}
      <h2 className="h4">Periods on {formatDate(day)}</h2>
      {grid.loading ? <LoadingState /> : !today.length ? <p className="meta">No periods for this class on that day.</p> : (
        <ul className="bed-list">{today.map((s) => (
          <li key={s.id}>P{s.period + 1} · {s.subject} · {s.teacher}
            {!(subs.data ?? []).some((r) => r.slot?.id === s.id) && <button type="button" className="btn btn-ghost btn-sm" onClick={() => request(s)}>Teacher away: find substitute</button>}</li>))}
        </ul>
      )}
      <h2 className="h4">Substitutions for this date</h2>
      {subs.loading ? <LoadingState /> : !subs.data?.length ? <p className="meta">None arranged.</p> : (
        <div className="table-wrap" tabIndex={0}><table className="data"><caption className="sr-only">Substitutions</caption>
          <thead><tr><th scope="col">Period</th><th scope="col">Class</th><th scope="col">Away</th><th scope="col">Substitute</th></tr></thead>
          <tbody>{subs.data.map((r) => (
            <tr key={r.id}>
              <td>P{(r.slot?.period ?? 0) + 1} · {r.slot?.subject}</td><td>{r.slot?.section}</td><td>{r.absent}</td>
              <td>{r.substitute ? <><StatusBadge status="assigned" /> {r.substitute}</> : !r.candidates.length ? <span className="meta">No free teacher this period</span> : (
                <div className="btn-row">{r.candidates.map((c) => <button key={c.user_id} type="button" className="btn btn-ghost btn-sm" onClick={() => assign(r, c.user_id)}>Assign {c.name}</button>)}</div>
              )}</td>
            </tr>))}
          </tbody></table></div>
      )}
    </div>
  );
}

export default function Page() {
  return <ModuleGate slug="timetable"><Timetable /></ModuleGate>;
}
