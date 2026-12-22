"use client";

import { useState } from "react";
import { ModuleGate } from "@/components/app/ModuleGate";
import { Field, MoneyText, PageHead, StatusBadge, Tabs } from "@/design/components";
import { ApiErrorView, EmptyState, LoadingState } from "@/design/states";
import { api } from "@/lib/api";
import { formatDate, formatDateTime } from "@/lib/format";
import { useSession } from "@/lib/session";
import { useApi } from "@/lib/useApi";

type Project = { id: string; title: string; status: string; restricted: boolean; ethics_status: string; funding_agency: string | null; pi: string | null; is_pi: boolean; members: number; milestones: number; publications: number };
type Item = { title: string; on: string | null; detail: string | null; at?: string };
type ProjectDetail = { id: string; title: string; status: string; ethics_status: string; grant_minor: number | null; funding_agency: string | null; pi: string | null; is_pi: boolean; members: string[]; milestones: Item[]; publications: Item[]; can_update: boolean; can_decide_ethics: boolean };
type Person = { id: string; name: string };
type Mapping = { id: string; component: string | null; po: string | null; weight: number };
type Outcome = { id: string; kind: string; code: string; version_no: number; statement: string; target_pct: number; program: string | null; subject_id: string | null; subject: string | null; mappings: Mapping[] };
type Opts = { programs: Person[]; subjects: (Person & { program_id: string | null })[]; sessions: (Person & { status: string })[] };
type Comp = { key: string; max: number; label: string };
type CoDetail = { students: number; achieved: number; pct: string; level: number; indirect: number | null; final: number | string; components: string[] };
type Run = { id: string; subject: string | null; session: string | null; status: string; threshold_pct: number; prepared_by_me: boolean; created_at: string | null; result: { formula_text: string; co: Record<string, CoDetail>; po: Record<string, number | string> } };
type Evidence = { id: string; framework: string; criterion: string; title: string; period: string; status: string; source_lineage: string | null };

function Research() {
  const { caps } = useSession();
  const on = (f: string) => caps?.features[f]?.state === "enabled";
  const can = (p: string) => !!caps?.permissions.includes(p);
  const tabs = [
    ...(on("career.research") && can("career.research.read") ? [{ id: "projects", label: "Research projects" }] : []),
    ...(on("academics.obe") && can("academics.obe.read") ? [{ id: "outcomes", label: "Outcomes (CO/PO)" }, { id: "attainment", label: "Attainment" }] : []),
    ...(on("career.accreditation") && can("career.accreditation.read") ? [{ id: "evidence", label: "Accreditation evidence" }] : []),
  ];
  const [tab, setTab] = useState<string | null>(null);
  const active = tab && tabs.some((t) => t.id === tab) ? tab : tabs[0]?.id;
  return (
    <>
      <PageHead title="Research & OBE" crumbs={[{ href: "/app", label: "Home" }, { label: "Research & OBE" }]}>
        <p className="muted">Research projects with ethics review, outcome-based education (course and programme outcomes and their attainment) and the evidence your institution keeps for accreditation. Attainment and ethics decisions need a second person.</p>
      </PageHead>
      {!tabs.length ? <EmptyState title="Nothing here is switched on for your role" /> : (
        <>
          <Tabs tabs={tabs} active={active!} onChange={setTab} label="Research and OBE" />
          <div role="tabpanel" id={`panel-${active}`} aria-labelledby={`tab-${active}`} className="stack">
            {active === "projects" && <Projects />}
            {active === "outcomes" && <Outcomes />}
            {active === "attainment" && <Attainment />}
            {active === "evidence" && <EvidenceTab />}
          </div>
        </>
      )}
    </>
  );
}

// ------------------------------------------------------------ projects
function Projects() {
  const { caps } = useSession();
  const admin = !!caps?.permissions.includes("career.research.administer");
  const list = useApi<Project[]>("/career/research");
  const [sel, setSel] = useState<string | null>(null);
  const [adding, setAdding] = useState(false);
  return (
    <>
      {admin && !adding && <div><button type="button" className="btn btn-primary btn-sm" onClick={() => setAdding(true)}>New project</button></div>}
      {adding && <NewProject onDone={(id) => { setAdding(false); setSel(id); list.reload(); }} onCancel={() => setAdding(false)} />}
      <div className="card">
        {list.loading ? <LoadingState /> : list.error ? <ApiErrorView error={list.error} onRetry={list.reload} /> : !list.data?.length ? <EmptyState title="No research projects you can see">Restricted projects are visible only to their team and research coordinators.</EmptyState> : (
          <div className="table-wrap" tabIndex={0}><table className="data"><caption className="sr-only">Research projects</caption>
            <thead><tr><th scope="col">Project</th><th scope="col">Lead</th><th scope="col">Funding</th><th scope="col">Ethics</th><th scope="col" className="num">Milestones</th><th scope="col" className="num">Publications</th></tr></thead>
            <tbody>{list.data.map((p) => (
              <tr key={p.id}><td><button type="button" className="linklike" aria-expanded={sel === p.id} onClick={() => setSel(sel === p.id ? null : p.id)}>{p.title}</button>{p.restricted ? <span className="meta"> · restricted</span> : null}</td>
                <td>{p.pi ?? "—"}{p.is_pi ? <span className="meta"> (you)</span> : null}</td><td>{p.funding_agency ?? "—"}</td>
                <td><StatusBadge status={p.ethics_status} /></td><td className="num">{p.milestones}</td><td className="num">{p.publications}</td></tr>))}
            </tbody></table></div>
        )}
      </div>
      {sel && <ProjectView key={sel} id={sel} onChange={list.reload} />}
    </>
  );
}

function NewProject({ onDone, onCancel }: { onDone: (id: string) => void; onCancel: () => void }) {
  const people = useApi<Person[]>("/career/research/people");
  const [f, setF] = useState({ title: "", funding_agency: "", grant: "", ethics_required: false, members: [] as string[] });
  const [err, setErr] = useState<unknown>(null);
  async function submit(e: React.FormEvent) {
    e.preventDefault(); setErr(null);
    try {
      const r = await api<{ id: string }>("/career/research", { body: { title: f.title, funding_agency: f.funding_agency || null, grant_minor: f.grant ? Math.round(Number(f.grant) * 100) : null, ethics_required: f.ethics_required, member_user_ids: f.members } });
      onDone(r.id);
    } catch (x) { setErr(x); }
  }
  return (
    <form className="card stack" onSubmit={submit} aria-labelledby="np-h">
      <h2 id="np-h" style={{ fontSize: 16, margin: 0 }}>New research project</h2>
      <p className="meta">You become the project lead. Projects are restricted to the team and research coordinators.</p>
      <div className="grid-2">
        <Field id="np-title" label="Title" required>{(a) => <input {...a} className="input" minLength={3} maxLength={300} value={f.title} onChange={(e) => setF({ ...f, title: e.target.value })} />}</Field>
        <Field id="np-agency" label="Funding agency">{(a) => <input {...a} className="input" maxLength={200} value={f.funding_agency} onChange={(e) => setF({ ...f, funding_agency: e.target.value })} />}</Field>
        <Field id="np-grant" label="Grant amount (₹)">{(a) => <input {...a} className="input" type="number" min={0} step="0.01" value={f.grant} onChange={(e) => setF({ ...f, grant: e.target.value })} />}</Field>
        <Field id="np-team" label="Team members" hint="Hold Ctrl or Cmd to pick several.">{(a) => <select {...a} className="input" multiple size={5} value={f.members} onChange={(e) => setF({ ...f, members: Array.from(e.target.selectedOptions).map((o) => o.value) })}>{(people.data ?? []).map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}</select>}</Field>
      </div>
      <label><input type="checkbox" checked={f.ethics_required} onChange={(e) => setF({ ...f, ethics_required: e.target.checked })} /> Needs ethics review (someone other than the lead decides)</label>
      {err ? <ApiErrorView error={err} /> : null}
      <div className="btn-row"><button type="submit" className="btn btn-primary btn-sm">Create project</button><button type="button" className="btn btn-ghost btn-sm" onClick={onCancel}>Cancel</button></div>
    </form>
  );
}

function ProjectView({ id, onChange }: { id: string; onChange: () => void }) {
  const d = useApi<ProjectDetail>(`/career/research/${id}`);
  const [u, setU] = useState({ kind: "milestone", title: "", on: "", detail: "" });
  const [reason, setReason] = useState("");
  const [msg, setMsg] = useState<string | null>(null);
  const [err, setErr] = useState<unknown>(null);
  const run = async (fn: () => Promise<unknown>, done: string) => { setErr(null); setMsg(null); try { await fn(); setMsg(done); d.reload(); onChange(); } catch (x) { setErr(x); } };
  if (d.loading || !d.data) return d.error ? <ApiErrorView error={d.error} /> : <LoadingState />;
  const p = d.data;
  const list = (items: Item[]) => !items.length ? <p className="meta">None yet.</p> : <ul className="item-list">{items.map((x, i) => <li key={i}><span style={{ flex: 1 }}><strong>{x.title}</strong>{x.detail ? <span className="meta"> · {x.detail}</span> : null}</span><span className="meta">{x.on ? formatDate(x.on) : x.at ? formatDateTime(x.at) : ""}</span></li>)}</ul>;
  return (
    <section className="card stack" aria-labelledby="pv-h">
      <h2 id="pv-h" style={{ fontSize: 17, margin: 0 }}>{p.title}</h2>
      <p className="meta">Lead: {p.pi ?? "—"} · Team: {p.members.length ? p.members.join(", ") : "none"}{p.funding_agency ? ` · ${p.funding_agency}` : ""}{p.grant_minor != null ? <> · grant <MoneyText minor={p.grant_minor} /></> : null} · ethics <StatusBadge status={p.ethics_status} /></p>
      {msg && <p role="status" className="card next-step">{msg}</p>}
      {err ? <ApiErrorView error={err} /> : null}
      {p.can_decide_ethics && (
        <form className="filter-bar" onSubmit={(e) => e.preventDefault()} aria-label="Ethics decision">
          <label htmlFor="eth-r">Ethics decision reason</label>
          <input id="eth-r" className="input" style={{ maxWidth: 300 }} minLength={3} value={reason} onChange={(e) => setReason(e.target.value)} />
          <button type="button" className="btn btn-primary btn-sm" disabled={reason.length < 3} onClick={() => run(() => api(`/career/research/${id}/ethics`, { body: { approve: true, reason } }), "Ethics approved.")}>Approve</button>
          <button type="button" className="btn btn-ghost btn-sm" disabled={reason.length < 3} onClick={() => run(() => api(`/career/research/${id}/ethics`, { body: { approve: false, reason } }), "Ethics rejected.")}>Reject</button>
        </form>
      )}
      {p.ethics_status === "pending" && p.is_pi && <p className="meta">Waiting for a research coordinator to decide the ethics review.</p>}
      <div className="grid-2">
        <div><h3 style={{ fontSize: 15 }}>Milestones</h3>{list(p.milestones)}</div>
        <div><h3 style={{ fontSize: 15 }}>Publications</h3>{list(p.publications)}</div>
      </div>
      {p.can_update && (
        <form className="card stack" aria-labelledby="pu-h" onSubmit={(e) => { e.preventDefault(); run(() => api(`/career/research/${id}/updates`, { body: { kind: u.kind, title: u.title, on: u.on || null, detail: u.detail || null } }), "Added.").then(() => setU({ ...u, title: "", on: "", detail: "" })); }}>
          <h3 id="pu-h" style={{ fontSize: 15, margin: 0 }}>Add to the record</h3>
          <div className="grid-2">
            <Field id="pu-kind" label="Type">{(a) => <select {...a} className="input" value={u.kind} onChange={(e) => setU({ ...u, kind: e.target.value })}><option value="milestone">Milestone</option><option value="publication">Publication</option></select>}</Field>
            <Field id="pu-title" label={u.kind === "publication" ? "Citation or title" : "Milestone"} required>{(a) => <input {...a} className="input" minLength={3} maxLength={300} value={u.title} onChange={(e) => setU({ ...u, title: e.target.value })} />}</Field>
            <Field id="pu-on" label="Date">{(a) => <input {...a} className="input" type="date" value={u.on} onChange={(e) => setU({ ...u, on: e.target.value })} />}</Field>
            <Field id="pu-detail" label="Note">{(a) => <input {...a} className="input" maxLength={500} value={u.detail} onChange={(e) => setU({ ...u, detail: e.target.value })} />}</Field>
          </div>
          <div><button type="submit" className="btn btn-ghost btn-sm">Add</button></div>
        </form>
      )}
    </section>
  );
}

// ------------------------------------------------------------ outcomes
function Outcomes() {
  const { caps } = useSession();
  const admin = !!caps?.permissions.includes("academics.obe.administer");
  const list = useApi<Outcome[]>("/obe/outcomes");
  const opts = useApi<Opts>("/obe/options");
  const [subject, setSubject] = useState("");
  const [nf, setNf] = useState({ kind: "CO", code: "", statement: "", program_id: "", target_pct: "60" });
  const [mp, setMp] = useState({ co_id: "", session: "", component: "", po_id: "", weight: "2" });
  const comps = useApi<Comp[]>(mp.session ? `/obe/components?session_id=${mp.session}` : null);
  const [msg, setMsg] = useState<string | null>(null);
  const [err, setErr] = useState<unknown>(null);
  const run = async (fn: () => Promise<unknown>, done: string) => { setErr(null); setMsg(null); try { await fn(); setMsg(done); list.reload(); } catch (x) { setErr(x); } };
  if (list.loading || !list.data) return list.error ? <ApiErrorView error={list.error} onRetry={list.reload} /> : <LoadingState />;
  const all = list.data;
  const pos = all.filter((o) => o.kind !== "CO");
  const cos = all.filter((o) => o.kind === "CO" && (!subject || o.subject_id === subject));
  const subjectsWithCos = (opts.data?.subjects ?? []).filter((s) => all.some((o) => o.subject_id === s.id));
  return (
    <>
      {msg && <p role="status" className="card next-step">{msg}</p>}
      {err ? <ApiErrorView error={err} /> : null}
      <section className="card stack" aria-labelledby="po-h">
        <h2 id="po-h" style={{ fontSize: 16, margin: 0 }}>Programme outcomes</h2>
        {!pos.length ? <p className="meta">None defined.</p> : (
          <ul className="item-list">{pos.map((o) => <li key={o.id}><span style={{ flex: 1 }}><strong>{o.code}</strong> <span className="meta">{o.kind} · {o.program ?? ""} · v{o.version_no}</span><div>{o.statement}</div></span></li>)}</ul>
        )}
      </section>
      <section className="card stack" aria-labelledby="co-h">
        <div className="filter-bar"><h2 id="co-h" style={{ fontSize: 16, margin: 0, flex: 1 }}>Course outcomes</h2>
          <label htmlFor="co-sub">Subject</label>
          <select id="co-sub" className="input" style={{ maxWidth: 280 }} value={subject} onChange={(e) => setSubject(e.target.value)}><option value="">All subjects</option>{subjectsWithCos.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}</select></div>
        {!cos.length ? <p className="meta">None defined.</p> : (
          <div className="table-wrap" tabIndex={0}><table className="data"><caption className="sr-only">Course outcomes</caption>
            <thead><tr><th scope="col">CO</th><th scope="col">Statement</th><th scope="col">Assessed by</th><th scope="col">Supports</th></tr></thead>
            <tbody>{cos.map((o) => (
              <tr key={o.id}><td><strong>{o.code}</strong><div className="meta">{o.subject} · target {o.target_pct}%</div></td><td>{o.statement}</td>
                <td>{o.mappings.filter((m) => m.component).map((m) => m.component).join(", ") || <span className="meta">Not mapped</span>}</td>
                <td>{o.mappings.filter((m) => m.po).map((m) => `${m.po} (${m.weight})`).join(", ") || "—"}</td></tr>))}
            </tbody></table></div>
        )}
      </section>
      {admin && opts.data && (
        <div className="grid-2">
          <form className="card stack" aria-labelledby="no-h" onSubmit={(e) => { e.preventDefault(); run(() => api("/obe/outcomes", { body: { kind: nf.kind, code: nf.code, statement: nf.statement, target_pct: Number(nf.target_pct), ...(nf.kind === "CO" ? { subject_id: subject } : { program_id: nf.program_id }) } }), `${nf.code} saved.`).then(() => setNf({ ...nf, code: "", statement: "" })); }}>
            <h2 id="no-h" style={{ fontSize: 15, margin: 0 }}>Add an outcome</h2>
            <Field id="no-kind" label="Kind">{(a) => <select {...a} className="input" value={nf.kind} onChange={(e) => setNf({ ...nf, kind: e.target.value })}><option value="CO">Course outcome (for the subject chosen above)</option><option value="PO">Programme outcome</option><option value="PSO">Programme-specific outcome</option></select>}</Field>
            {nf.kind === "CO" && !subject && <p className="meta">Choose a subject in the Course outcomes box first.</p>}
            {nf.kind !== "CO" && <Field id="no-prog" label="Programme" required>{(a) => <select {...a} className="input" value={nf.program_id} onChange={(e) => setNf({ ...nf, program_id: e.target.value })}><option value="">Choose…</option>{opts.data!.programs.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}</select>}</Field>}
            <Field id="no-code" label="Code" required hint="e.g. CO1, PO3">{(a) => <input {...a} className="input" minLength={2} maxLength={20} value={nf.code} onChange={(e) => setNf({ ...nf, code: e.target.value })} />}</Field>
            <Field id="no-st" label="Statement" required>{(a) => <textarea {...a} className="input" rows={2} minLength={5} value={nf.statement} onChange={(e) => setNf({ ...nf, statement: e.target.value })} />}</Field>
            <Field id="no-t" label="Target (% of students)">{(a) => <input {...a} className="input" type="number" min={1} max={100} value={nf.target_pct} onChange={(e) => setNf({ ...nf, target_pct: e.target.value })} />}</Field>
            <div><button type="submit" className="btn btn-ghost btn-sm" disabled={nf.kind === "CO" && !subject}>Save outcome</button></div>
          </form>
          <form className="card stack" aria-labelledby="mp-h" onSubmit={(e) => { e.preventDefault(); run(() => api("/obe/mappings", { body: mp.component ? { co_id: mp.co_id, component: mp.component } : { co_id: mp.co_id, po_id: mp.po_id, weight: Number(mp.weight) } }), "Mapping saved.").then(() => setMp({ ...mp, component: "", po_id: "" })); }}>
            <h2 id="mp-h" style={{ fontSize: 15, margin: 0 }}>Map a course outcome</h2>
            <Field id="mp-co" label="Course outcome" required>{(a) => <select {...a} className="input" value={mp.co_id} onChange={(e) => setMp({ ...mp, co_id: e.target.value })}><option value="">Choose…</option>{all.filter((o) => o.kind === "CO").map((o) => <option key={o.id} value={o.id}>{o.code} · {o.subject}</option>)}</select>}</Field>
            <Field id="mp-sess" label="Assessed in exam (to pick a component)">{(a) => <select {...a} className="input" value={mp.session} onChange={(e) => setMp({ ...mp, session: e.target.value, component: "" })}><option value="">Not a component mapping</option>{opts.data!.sessions.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}</select>}</Field>
            {mp.session ? (
              <Field id="mp-comp" label="Component" required>{(a) => <select {...a} className="input" value={mp.component} onChange={(e) => setMp({ ...mp, component: e.target.value })}><option value="">Choose…</option>{(comps.data ?? []).map((c) => <option key={c.key} value={c.key}>{c.label} (out of {c.max})</option>)}</select>}</Field>
            ) : (
              <div className="grid-2">
                <Field id="mp-po" label="Supports outcome" required>{(a) => <select {...a} className="input" value={mp.po_id} onChange={(e) => setMp({ ...mp, po_id: e.target.value })}><option value="">Choose…</option>{pos.map((o) => <option key={o.id} value={o.id}>{o.code}</option>)}</select>}</Field>
                <Field id="mp-w" label="Strength">{(a) => <select {...a} className="input" value={mp.weight} onChange={(e) => setMp({ ...mp, weight: e.target.value })}><option value="1">1 · low</option><option value="2">2 · medium</option><option value="3">3 · high</option></select>}</Field>
              </div>
            )}
            <div><button type="submit" className="btn btn-ghost btn-sm" disabled={!mp.co_id || (mp.session ? !mp.component : !mp.po_id)}>Save mapping</button></div>
          </form>
        </div>
      )}
    </>
  );
}

// ------------------------------------------------------------ attainment
function Attainment() {
  const { caps } = useSession();
  const can = (p: string) => !!caps?.permissions.includes(p);
  const runs = useApi<Run[]>("/obe/attainment");
  const opts = useApi<Opts>("/obe/options");
  const [f, setF] = useState({ subject_id: "", session_id: "", threshold: "60" });
  const [sel, setSel] = useState<string | null>(null);
  const [msg, setMsg] = useState<string | null>(null);
  const [err, setErr] = useState<unknown>(null);
  async function compute(e: React.FormEvent) {
    e.preventDefault(); setErr(null); setMsg(null);
    try { const r = await api<{ id: string }>("/obe/attainment", { body: { subject_id: f.subject_id, session_id: f.session_id, threshold_pct: Number(f.threshold) } }); setSel(r.id); setMsg("Calculated. Another person approves it before it is final."); runs.reload(); } catch (x) { setErr(x); }
  }
  async function approve(id: string) {
    setErr(null); setMsg(null);
    try { await api(`/obe/attainment/${id}/approve`, { body: {} }); setMsg("Attainment approved."); runs.reload(); } catch (x) { setErr(x); }
  }
  const r = runs.data?.find((x) => x.id === sel) ?? null;
  return (
    <>
      {can("academics.obe.administer") && opts.data && (
        <form className="card stack" onSubmit={compute} aria-labelledby="at-h">
          <h2 id="at-h" style={{ fontSize: 16, margin: 0 }}>Calculate attainment</h2>
          <div className="grid-2">
            <Field id="at-sub" label="Subject" required>{(a) => <select {...a} className="input" value={f.subject_id} onChange={(e) => setF({ ...f, subject_id: e.target.value })}><option value="">Choose…</option>{opts.data!.subjects.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}</select>}</Field>
            <Field id="at-sess" label="Exam" required>{(a) => <select {...a} className="input" value={f.session_id} onChange={(e) => setF({ ...f, session_id: e.target.value })}><option value="">Choose…</option>{opts.data!.sessions.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}</select>}</Field>
            <Field id="at-th" label="A student achieves a CO at (%)">{(a) => <input {...a} className="input" type="number" min={1} max={100} value={f.threshold} onChange={(e) => setF({ ...f, threshold: e.target.value })} />}</Field>
          </div>
          <div><button type="submit" className="btn btn-primary btn-sm">Calculate</button></div>
        </form>
      )}
      {msg && <p role="status" className="card next-step">{msg}</p>}
      {err ? <ApiErrorView error={err} /> : null}
      <div className="card">
        {runs.loading || !runs.data ? (runs.error ? <ApiErrorView error={runs.error} /> : <LoadingState />) : !runs.data.length ? <EmptyState title="No attainment calculated yet" /> : (
          <ul className="item-list">{runs.data.map((x) => (
            <li key={x.id}><span style={{ flex: 1 }}><button type="button" className="linklike" aria-expanded={sel === x.id} onClick={() => setSel(sel === x.id ? null : x.id)}>{x.subject} · {x.session}</button> <StatusBadge status={x.status} />
              <div className="meta">{x.created_at ? formatDateTime(x.created_at) : ""} · threshold {x.threshold_pct}%</div></span>
              {x.status === "computed" && can("academics.obe.approve") && (x.prepared_by_me ? <span className="meta">Needs another person to approve</span> : <button type="button" className="btn btn-primary btn-sm" onClick={() => approve(x.id)}>Approve</button>)}</li>))}
          </ul>
        )}
      </div>
      {r && (
        <section className="card stack" aria-labelledby="ar-h">
          <h2 id="ar-h" style={{ fontSize: 16, margin: 0 }}>{r.subject} · {r.session}</h2>
          <p className="meta">How it is worked out: {r.result.formula_text}</p>
          <div className="table-wrap" tabIndex={0}><table className="data"><caption className="sr-only">Course outcome attainment</caption>
            <thead><tr><th scope="col">CO</th><th scope="col">Assessed by</th><th scope="col" className="num">Students at threshold</th><th scope="col" className="num">Direct level</th><th scope="col" className="num">Survey</th><th scope="col" className="num">Final (0 to 3)</th></tr></thead>
            <tbody>{Object.entries(r.result.co).map(([code, c]) => (
              <tr key={code}><td>{code}</td><td>{c.components.join(", ") || "—"}</td><td className="num">{c.students ? `${c.achieved} of ${c.students} (${c.pct}%)` : "—"}</td><td className="num">{c.level}</td><td className="num">{c.indirect ?? "—"}</td><td className="num"><strong>{String(c.final)}</strong></td></tr>))}
            </tbody></table></div>
          {Object.keys(r.result.po).length > 0 && <p><strong>Programme outcomes:</strong> {Object.entries(r.result.po).map(([k, v]) => `${k} ${v}`).join(" · ")}</p>}
        </section>
      )}
    </>
  );
}

// ------------------------------------------------------------ accreditation evidence
function EvidenceTab() {
  const { caps } = useSession();
  const admin = !!caps?.permissions.includes("career.accreditation.administer");
  const [fw, setFw] = useState("");
  const list = useApi<{ items: Evidence[]; notice: string }>(`/career/accreditation/evidence${fw ? `?framework=${fw}` : ""}`);
  const [f, setF] = useState({ framework: "NAAC", criterion: "", title: "", period: "", source_lineage: "" });
  const [msg, setMsg] = useState<string | null>(null);
  const [err, setErr] = useState<unknown>(null);
  const run = async (fn: () => Promise<unknown>, done: string) => { setErr(null); setMsg(null); try { await fn(); setMsg(done); list.reload(); } catch (x) { setErr(x); } };
  return (
    <>
      <div className="filter-bar"><label htmlFor="ev-fw">Framework</label>
        <select id="ev-fw" className="input" style={{ maxWidth: 180 }} value={fw} onChange={(e) => setFw(e.target.value)}><option value="">All</option>{["IQAC", "NAAC", "NBA", "NIRF", "AISHE"].map((x) => <option key={x} value={x}>{x}</option>)}</select></div>
      {msg && <p role="status" className="card next-step">{msg}</p>}
      {err ? <ApiErrorView error={err} /> : null}
      <div className="card stack">
        {list.loading || !list.data ? (list.error ? <ApiErrorView error={list.error} /> : <LoadingState />) : (
          <>
            <p className="meta">{list.data.notice}</p>
            {!list.data.items.length ? <EmptyState title="No evidence recorded" /> : (
              <ul className="item-list">{list.data.items.map((e) => (
                <li key={e.id}><span style={{ flex: 1 }}><strong>{e.framework} {e.criterion}</strong> {e.title} <span className="meta">· {e.period}{e.source_lineage ? ` · source: ${e.source_lineage}` : ""}</span></span>
                  <StatusBadge status={e.status} />
                  {admin && e.status !== "reviewed" && <button type="button" className="btn btn-ghost btn-sm" onClick={() => run(() => api(`/career/accreditation/evidence/${e.id}/review`, { body: {} }), "Marked as reviewed.")}>Mark reviewed<span className="sr-only"> {e.title}</span></button>}</li>))}
              </ul>
            )}
          </>
        )}
      </div>
      {admin && (
        <form className="card stack" aria-labelledby="ev-h" onSubmit={(e) => { e.preventDefault(); run(() => api("/career/accreditation/evidence", { body: { ...f, source_lineage: f.source_lineage || null } }), "Evidence added. Someone else marks it reviewed.").then(() => setF({ ...f, criterion: "", title: "", source_lineage: "" })); }}>
          <h2 id="ev-h" style={{ fontSize: 15, margin: 0 }}>Add evidence</h2>
          <div className="grid-2">
            <Field id="ev-f" label="Framework">{(a) => <select {...a} className="input" value={f.framework} onChange={(e) => setF({ ...f, framework: e.target.value })}>{["IQAC", "NAAC", "NBA", "NIRF", "AISHE"].map((x) => <option key={x} value={x}>{x}</option>)}</select>}</Field>
            <Field id="ev-c" label="Criterion" required hint="e.g. 2.6.1">{(a) => <input {...a} className="input" maxLength={40} value={f.criterion} onChange={(e) => setF({ ...f, criterion: e.target.value })} />}</Field>
            <Field id="ev-t" label="Title" required>{(a) => <input {...a} className="input" minLength={3} maxLength={300} value={f.title} onChange={(e) => setF({ ...f, title: e.target.value })} />}</Field>
            <Field id="ev-p" label="Period" required hint="2026 or 2026-27">{(a) => <input {...a} className="input" pattern="\d{4}(-\d{2})?" value={f.period} onChange={(e) => setF({ ...f, period: e.target.value })} />}</Field>
            <Field id="ev-s" label="Where the data comes from">{(a) => <input {...a} className="input" maxLength={2000} value={f.source_lineage} onChange={(e) => setF({ ...f, source_lineage: e.target.value })} />}</Field>
          </div>
          <div><button type="submit" className="btn btn-ghost btn-sm">Add evidence</button></div>
        </form>
      )}
    </>
  );
}

export default function Page() {
  return <ModuleGate slug="research"><Research /></ModuleGate>;
}
