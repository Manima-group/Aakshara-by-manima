"use client";

import { FormSummary } from "@/components/app/FormFill";
import { useState } from "react";
import { ModuleGate } from "@/components/app/ModuleGate";
import { Field, PageHead, StatusBadge, Tabs } from "@/design/components";
import { ApiErrorView, EmptyState, LoadingState } from "@/design/states";
import { api } from "@/lib/api";
import { formatDateTime, humanize } from "@/lib/format";
import { useSession } from "@/lib/session";
import { useApi } from "@/lib/useApi";

type FField = { key: string; type: string; label: Record<string, string>; required?: boolean; options?: (string | { value: string; label?: string })[]; audience?: string };
type FVersion = { version_no: number; status: string; schema: { fields: FField[] }; created_at: string | null };
type Form = { id: string; key: string; name: string; purpose: string; is_public: boolean; submissions: number; live_version: number | null; versions: FVersion[] };
type Sub = { id: string; form_version: number; status: string; data: Record<string, unknown>; is_public: boolean; at: string };
type WNode = { id: string; type: string; assignee?: { role?: string }; assignees?: { role?: string }[]; sla_hours?: number; action?: string; outcome?: string; expr?: string; template?: string };
type WEdge = { from: string; to: string; on?: string };
type Graph = { nodes: WNode[]; edges: WEdge[] };
type WVersion = { version_no: number; status: string; graph: Graph; created_by_me: boolean; created_at: string | null };
type Workflow = { id: string; key: string; name: string; domain: string; versions: WVersion[] };
type WAction = { key: string; description: string };
type Rule = { id: string; key: string; name: string; trigger_topic: string; condition: string | null; actions: { type: string; to_role?: string; role?: string; title?: string; template?: string }[]; status: string; emergency_stopped: boolean; bulk: boolean };
type Run = { dedupe_key: string; status: string; depth: number; at: string };
type CField = { id: string; entity: string; key: string; label: Record<string, string>; field_type: string; required: boolean; sensitivity: string; status: string; options: unknown[] };
type Page = { id: string; path: string; title: string; seo_description: string | null; nav_order: number; blocks: unknown[] };
type SiteV = { version_no: number; is_live: boolean; note: string | null; at: string };

function Studios() {
  const { caps } = useSession();
  const on = (f: string) => caps?.features[f]?.state === "enabled";
  const can = (p: string) => !!caps?.permissions.includes(p);
  const tabs = [
    ...(on("studio.forms") && can("studio.form.read") ? [{ id: "forms", label: "Forms" }] : []),
    ...(on("studio.workflow") && can("studio.workflow.read") ? [{ id: "workflows", label: "Approval flows" }] : []),
    ...(on("studio.automation") && can("studio.automation.read") ? [{ id: "automations", label: "Automations" }] : []),
    ...(on("studio.fields") && can("studio.field.read") ? [{ id: "fields", label: "Custom fields" }] : []),
    ...(on("studio.website") && can("studio.website.read") ? [{ id: "website", label: "Website" }] : []),
  ];
  const [tab, setTab] = useState<string | null>(null);
  const active = tab && tabs.some((t) => t.id === tab) ? tab : tabs[0]?.id;
  return (
    <>
      <PageHead title="Studios" crumbs={[{ href: "/app", label: "Home" }, { label: "Studios" }]}>
        <p className="muted">Shape the system to how your institution works, without code: forms, approval flows, automatic messages, extra fields and your public website. Every change is a draft first, and a second person signs off before anything sensitive goes live.</p>
      </PageHead>
      {!tabs.length ? <EmptyState title="No studios are switched on for your role" /> : (
        <>
          <Tabs tabs={tabs} active={active!} onChange={setTab} label="Studios" />
          <div role="tabpanel" id={`panel-${active}`} aria-labelledby={`tab-${active}`} className="stack">
            {active === "forms" && <Forms />}
            {active === "workflows" && <Workflows />}
            {active === "automations" && <Automations />}
            {active === "fields" && <CustomFields />}
            {active === "website" && <Website />}
          </div>
        </>
      )}
    </>
  );
}

const slugKey = (s: string, max = 40) => { const k = s.toLowerCase().replace(/[^a-z0-9]+/g, "_").replace(/^_+|_+$/g, "").slice(0, max); return /^[a-z]/.test(k) ? k : `f_${k}`; };
const optLabel = (o: string | { value: string; label?: string }) => typeof o === "string" ? o : o.label ?? o.value;

// ---------------------------------------------------------------- Forms
function Forms() {
  const { caps } = useSession();
  const can = (p: string) => !!caps?.permissions.includes(p);
  const list = useApi<Form[]>("/studio/forms");
  const [sel, setSel] = useState<string | null>(null);
  const [adding, setAdding] = useState(false);
  const f = list.data?.find((x) => x.id === sel) ?? null;
  return (
    <>
      {can("studio.form.author") && !adding && <div><button type="button" className="btn btn-primary btn-sm" onClick={() => setAdding(true)}>New form</button></div>}
      {adding && <NewForm onDone={(id) => { setAdding(false); setSel(id); list.reload(); }} onCancel={() => setAdding(false)} />}
      <div className="card">
        {list.loading ? <LoadingState /> : list.error ? <ApiErrorView error={list.error} onRetry={list.reload} /> : !list.data?.length ? <EmptyState title="No forms yet" /> : (
          <div className="table-wrap" tabIndex={0}><table className="data"><caption className="sr-only">Forms</caption>
            <thead><tr><th scope="col">Form</th><th scope="col">Purpose</th><th scope="col">Who fills it</th><th scope="col">Live</th><th scope="col" className="num">Responses</th></tr></thead>
            <tbody>{list.data.map((x) => (
              <tr key={x.id}><td><button type="button" className="linklike" aria-expanded={sel === x.id} onClick={() => setSel(sel === x.id ? null : x.id)}>{x.name}</button></td>
                <td>{humanize(x.purpose)}</td><td>{x.is_public ? "Anyone (public link)" : "Signed-in users"}</td>
                <td>{x.live_version ? `Version ${x.live_version}` : <span className="meta">Not live</span>}</td><td className="num">{x.submissions}</td></tr>))}
            </tbody></table></div>
        )}
      </div>
      {f && <FormDetail key={f.id} f={f} onChange={list.reload} />}
    </>
  );
}

function NewForm({ onDone, onCancel }: { onDone: (id: string) => void; onCancel: () => void }) {
  const [v, setV] = useState({ name: "", purpose: "general", is_public: false });
  const [err, setErr] = useState<unknown>(null);
  async function submit(e: React.FormEvent) {
    e.preventDefault(); setErr(null);
    try { const r = await api<{ id: string }>("/studio/forms", { body: { ...v, key: `${slugKey(v.name, 40).replace(/_/g, "-")}-${crypto.randomUUID().slice(0, 4)}` } }); onDone(r.id); } catch (x) { setErr(x); }
  }
  return (
    <form className="card stack" onSubmit={submit} aria-labelledby="nf-h">
      <h2 id="nf-h" style={{ fontSize: 16, margin: 0 }}>New form</h2>
      <div className="grid-2">
        <Field id="nf-name" label="Form name" required>{(a) => <input {...a} className="input" minLength={2} maxLength={200} value={v.name} onChange={(e) => setV({ ...v, name: e.target.value })} />}</Field>
        <Field id="nf-purpose" label="Purpose">{(a) => <select {...a} className="input" value={v.purpose} onChange={(e) => setV({ ...v, purpose: e.target.value })}>{["general", "survey", "feedback", "complaint", "event", "leave", "internship", "admission"].map((p) => <option key={p} value={p}>{humanize(p)}</option>)}</select>}</Field>
      </div>
      <label><input type="checkbox" checked={v.is_public} onChange={(e) => setV({ ...v, is_public: e.target.checked })} /> Anyone with the link can fill it in (public form)</label>
      {err ? <ApiErrorView error={err} /> : null}
      <div className="btn-row"><button type="submit" className="btn btn-primary btn-sm">Create form</button><button type="button" className="btn btn-ghost btn-sm" onClick={onCancel}>Cancel</button></div>
    </form>
  );
}

function FormDetail({ f, onChange }: { f: Form; onChange: () => void }) {
  const { caps } = useSession();
  const can = (p: string) => !!caps?.permissions.includes(p);
  const subs = useApi<Sub[]>(`/studio/forms/${f.id}/submissions`);
  const [editing, setEditing] = useState(!f.versions.length);
  const [msg, setMsg] = useState<string | null>(null);
  const [err, setErr] = useState<unknown>(null);
  const latest = f.versions[f.versions.length - 1];
  const act = async (n: number, a: string, done: string) => { setErr(null); setMsg(null); try { await api(`/studio/forms/${f.id}/versions/${n}/${a}`, { body: {} }); setMsg(done); onChange(); } catch (x) { setErr(x); } };
  const live = f.versions.find((v) => v.status === "published") ?? latest;
  const labels = Object.fromEntries((live?.schema.fields ?? []).map((x) => [x.key, x.label.en]));
  const cols = live?.schema.fields.filter((x) => x.type !== "file" && x.type !== "repeatable_group").slice(0, 6) ?? [];
  return (
    <section className="card stack" aria-labelledby="fd-h">
      <div className="filter-bar"><h2 id="fd-h" style={{ fontSize: 17, margin: 0, flex: 1 }}>{f.name}</h2>
        {can("studio.form.author") && !editing && <button type="button" className="btn btn-ghost btn-sm" onClick={() => setEditing(true)}>{f.versions.length ? "Change questions" : "Add questions"}</button>}</div>
      {msg && <p role="status" className="card next-step">{msg}</p>}
      {err ? <ApiErrorView error={err} /> : null}
      {editing && can("studio.form.author") && <FormBuilder f={f} base={latest?.schema.fields ?? []} onDone={(m) => { setEditing(false); setMsg(m); onChange(); }} onCancel={f.versions.length ? () => setEditing(false) : undefined} />}
      {f.versions.length > 0 && (
        <>
          <h3 style={{ fontSize: 15, margin: 0 }}>Versions</h3>
          <ul className="item-list">{[...f.versions].reverse().map((v) => (
            <li key={v.version_no}><span style={{ flex: 1 }}><strong>Version {v.version_no}</strong> <StatusBadge status={v.status} />
              <div className="meta">{v.schema.fields.map((x) => x.label.en).join(" · ")}</div></span>
              {can("studio.form.publish") && v.status === "draft" && <button type="button" className="btn btn-primary btn-sm" onClick={() => act(v.version_no, "publish", `Version ${v.version_no} is live. New responses use it.`)}>Make live</button>}
              {can("studio.form.publish") && v.status === "published" && <button type="button" className="btn btn-ghost btn-sm" onClick={() => act(v.version_no, "pause", "Form paused. It is not accepting responses.")}>Pause</button>}
              {can("studio.form.publish") && v.status === "paused" && <button type="button" className="btn btn-ghost btn-sm" onClick={() => act(v.version_no, "resume", "Form is accepting responses again.")}>Resume</button>}
              {can("studio.form.publish") && v.status !== "retired" && <button type="button" className="btn btn-ghost btn-sm" onClick={() => act(v.version_no, "retire", `Version ${v.version_no} retired.`)}>Retire</button>}
            </li>))}
          </ul>
        </>
      )}
      {["survey", "feedback", "event"].includes(f.purpose) && f.live_version != null && <><h3 style={{ fontSize: 15, margin: 0 }}>Results</h3><FormSummary formId={f.id} /></>}
      <h3 style={{ fontSize: 15, margin: 0 }}>Responses</h3>
      {subs.loading || !subs.data ? (subs.error ? <ApiErrorView error={subs.error} /> : <LoadingState />) : !subs.data.length ? <p className="meta">No responses yet.</p> : (
        <div className="table-wrap" tabIndex={0}><table className="data"><caption className="sr-only">Responses</caption>
          <thead><tr><th scope="col">When</th>{cols.map((c) => <th key={c.key} scope="col">{labels[c.key]}</th>)}<th scope="col">Status</th></tr></thead>
          <tbody>{subs.data.map((s) => (
            <tr key={s.id}><td>{formatDateTime(s.at)}<div className="meta">v{s.form_version}{s.is_public ? " · public" : ""}</div></td>
              {cols.map((c) => { const v = s.data[c.key]; return <td key={c.key}>{v === undefined || v === null || v === "" ? "—" : Array.isArray(v) ? v.join(", ") : typeof v === "boolean" ? (v ? "Yes" : "No") : String(v)}</td>; })}
              <td><StatusBadge status={s.status} /></td></tr>))}
          </tbody></table></div>
      )}
    </section>
  );
}

const QTYPES: Record<string, string> = { text: "Short answer", textarea: "Paragraph", numeric: "Number", date: "Date", dropdown: "Pick one", multiselect: "Pick several", checkbox: "Tick box", email: "Email", phone: "Phone", consent: "Consent (must agree)", file: "File upload (signed-in users only)" };

function FormBuilder({ f, base, onDone, onCancel }: { f: Form; base: FField[]; onDone: (m: string) => void; onCancel?: () => void }) {
  const [fields, setFields] = useState<FField[]>(base);
  const [q, setQ] = useState({ label: "", type: "text", required: false, options: "", staff: false });
  const [err, setErr] = useState<unknown>(null);
  const [closes, setCloses] = useState("");
  function add(e: React.FormEvent) {
    e.preventDefault();
    let key = slugKey(q.label);
    while (fields.some((x) => x.key === key)) key = `${key}_2`.slice(0, 60);
    const nf: FField = { key, type: q.type, label: { en: q.label }, required: q.required };
    if (q.type === "dropdown" || q.type === "multiselect") nf.options = q.options.split(",").map((o) => o.trim()).filter(Boolean);
    if (q.staff) nf.audience = "staff";
    setFields([...fields, nf]); setQ({ label: "", type: q.type, required: false, options: "", staff: false });
  }
  const move = (i: number, d: number) => { const b = [...fields]; const j = i + d; if (j < 0 || j >= b.length) return; [b[i], b[j]] = [b[j], b[i]]; setFields(b); };
  async function save() {
    setErr(null);
    try { const r = await api<{ version_no: number }>(`/studio/forms/${f.id}/versions`, { body: { schema: closes ? { fields, closes_at: `${closes}:00+05:30` } : { fields } } }); onDone(`Saved as draft version ${r.version_no}. Make it live when ready.`); } catch (x) { setErr(x); }
  }
  const needsOptions = q.type === "dropdown" || q.type === "multiselect";
  return (
    <div className="card stack">
      <h3 style={{ fontSize: 15, margin: 0 }}>Questions (saved as a new draft)</h3>
      {!fields.length ? <p className="meta">No questions yet.</p> : (
        <ol className="item-list" aria-label="Questions in order">{fields.map((x, i) => (
          <li key={x.key}><span style={{ flex: 1 }}><strong>{x.label.en}</strong>{x.required ? " *" : ""} <span className="meta">{QTYPES[x.type] ?? humanize(x.type)}{x.options ? `: ${x.options.map(optLabel).join(", ")}` : ""}{x.audience === "staff" ? " · staff only" : ""}</span></span>
            <button type="button" className="btn btn-ghost btn-sm" disabled={i === 0} onClick={() => move(i, -1)} aria-label={`Move ${x.label.en} up`}>↑</button>
            <button type="button" className="btn btn-ghost btn-sm" disabled={i === fields.length - 1} onClick={() => move(i, 1)} aria-label={`Move ${x.label.en} down`}>↓</button>
            <button type="button" className="btn btn-ghost btn-sm" onClick={() => setFields(fields.filter((_, j) => j !== i))}>Remove<span className="sr-only"> {x.label.en}</span></button></li>))}
        </ol>
      )}
      <form className="stack" onSubmit={add} aria-label="Add a question">
        <div className="grid-2">
          <Field id="fq-label" label="Question" required>{(a) => <input {...a} className="input" maxLength={200} value={q.label} onChange={(e) => setQ({ ...q, label: e.target.value })} />}</Field>
          <Field id="fq-type" label="Answer type">{(a) => <select {...a} className="input" value={q.type} onChange={(e) => setQ({ ...q, type: e.target.value })}>{Object.entries(QTYPES).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select>}</Field>
          {needsOptions && <Field id="fq-opts" label="Choices" required hint="Separate with commas.">{(a) => <input {...a} className="input" value={q.options} onChange={(e) => setQ({ ...q, options: e.target.value })} />}</Field>}
        </div>
        <div className="radio-row">
          <label><input type="checkbox" checked={q.required} onChange={(e) => setQ({ ...q, required: e.target.checked })} /> Must be answered</label>
          <label><input type="checkbox" checked={q.staff} onChange={(e) => setQ({ ...q, staff: e.target.checked })} /> Staff only (hidden on public form)</label>
        </div>
        <div><button type="submit" className="btn btn-ghost btn-sm">Add question</button></div>
      </form>
      <Field id="fq-closes" label="Stop taking answers at" hint="Optional. Leave empty to keep the form open until you pause or retire it.">{(a) => <input {...a} className="input" type="datetime-local" value={closes} onChange={(e) => setCloses(e.target.value)} />}</Field>
      {err ? <ApiErrorView error={err} /> : null}
      <div className="btn-row"><button type="button" className="btn btn-primary btn-sm" disabled={!fields.length} onClick={save}>Save as draft</button>{onCancel && <button type="button" className="btn btn-ghost btn-sm" onClick={onCancel}>Cancel</button>}</div>
    </div>
  );
}

// ---------------------------------------------------------------- Approval flows
const ROLE: Record<string, string> = { hod: "Head of department", hr: "HR", institution_owner: "Institution owner", campus_admin: "Campus admin", exam_controller: "Exam controller" };
const roleName = (r: string) => ROLE[r] ?? humanize(r);
function describeStep(n: WNode, actions: WAction[]): string {
  switch (n.type) {
    case "approval": return `Approval by ${roleName(n.assignee?.role ?? "?")}${n.sla_hours ? ` within ${n.sla_hours} h` : ""}`;
    case "task": return `Task for ${roleName(n.assignee?.role ?? "?")}`;
    case "parallel_approval": return `Approval by ${(n.assignees ?? []).map((a) => roleName(a.role ?? "?")).join(" and ")}`;
    case "condition": return `Check: ${n.expr}`;
    case "notification": return `Send message${n.template ? ` (${humanize(n.template)})` : ""}`;
    case "service_action": return actions.find((a) => a.key === n.action)?.description ?? humanize(n.action ?? "");
    case "wait": return "Wait";
    default: return humanize(n.type);
  }
}

function Workflows() {
  const { caps } = useSession();
  const can = (p: string) => !!caps?.permissions.includes(p);
  const list = useApi<Workflow[]>("/workflows");
  const actions = useApi<WAction[]>("/workflows/actions");
  const roles = useApi<string[]>("/workflows/roles");
  const [sel, setSel] = useState<string | null>(null);
  const [editing, setEditing] = useState(false);
  const [msg, setMsg] = useState<string | null>(null);
  const [err, setErr] = useState<unknown>(null);
  if (list.loading || !list.data) return list.error ? <ApiErrorView error={list.error} onRetry={list.reload} /> : <LoadingState />;
  const w = list.data.find((x) => x.key === sel) ?? null;
  const act = async (n: number, a: string, done: string) => { setErr(null); setMsg(null); try { await api(`/workflows/${w!.key}/versions/${n}/${a}`, { body: {} }); setMsg(done); list.reload(); } catch (x) { setErr(x); } };
  return (
    <>
      <div className="card">
        {!list.data.length ? <EmptyState title="No approval flows yet" /> : (
          <ul className="item-list">{list.data.map((x) => {
            const live = x.versions.find((v) => v.status === "published");
            return (
              <li key={x.key}><span style={{ flex: 1 }}><button type="button" className="linklike" aria-expanded={sel === x.key} onClick={() => { setSel(sel === x.key ? null : x.key); setEditing(false); setMsg(null); }}>{x.name}</button> <span className="meta">{humanize(x.domain)}</span></span>
                {live ? <span className="meta">Version {live.version_no} in use</span> : <span className="meta">Not in use</span>}</li>);
          })}</ul>
        )}
      </div>
      {w && (
        <section className="card stack" aria-labelledby="wf-h">
          <div className="filter-bar"><h2 id="wf-h" style={{ fontSize: 17, margin: 0, flex: 1 }}>{w.name}</h2>
            {can("studio.workflow.author") && !editing && <button type="button" className="btn btn-ghost btn-sm" onClick={() => setEditing(true)}>Build a new version</button>}</div>
          {msg && <p role="status" className="card next-step">{msg}</p>}
          {err ? <ApiErrorView error={err} /> : null}
          {editing && roles.data && <ChainBuilder w={w} roles={roles.data} actions={actions.data ?? []} onDone={(m) => { setEditing(false); setMsg(m); list.reload(); }} onCancel={() => setEditing(false)} />}
          <ul className="item-list">{[...w.versions].reverse().map((v) => (
            <li key={v.version_no} style={{ alignItems: "flex-start" }}>
              <div style={{ flex: 1 }}><strong>Version {v.version_no}</strong> <StatusBadge status={v.status} />
                <ol className="meta" style={{ margin: "4px 0 0", paddingLeft: 18 }}>{v.graph.nodes.filter((n) => n.type !== "start" && n.type !== "end").map((n) => <li key={n.id}>{describeStep(n, actions.data ?? [])}</li>)}</ol></div>
              {can("studio.workflow.author") && v.status === "draft" && <button type="button" className="btn btn-ghost btn-sm" onClick={() => act(v.version_no, "submit-review", `Version ${v.version_no} sent for review. Another person publishes it.`)}>Send for review</button>}
              {can("studio.workflow.publish") && v.status === "review" && (v.created_by_me ? <span className="meta">Needs another person to publish</span>
                : <button type="button" className="btn btn-primary btn-sm" onClick={() => act(v.version_no, "publish", `Version ${v.version_no} is now used for new requests. Requests already in progress keep their version.`)}>Publish</button>)}
              {can("studio.workflow.publish") && v.status !== "retired" && <button type="button" className="btn btn-ghost btn-sm" onClick={() => act(v.version_no, "retire", `Version ${v.version_no} retired.`)}>Retire</button>}
            </li>))}
          </ul>
        </section>
      )}
    </>
  );
}

function ChainBuilder({ w, roles, actions, onDone, onCancel }: { w: Workflow; roles: string[]; actions: WAction[]; onDone: (m: string) => void; onCancel: () => void }) {
  const [steps, setSteps] = useState<{ role: string; sla: string }[]>([{ role: roles.includes("hod") ? "hod" : roles[0], sla: "24" }]);
  const [finalAction, setFinalAction] = useState("");
  const [err, setErr] = useState<unknown>(null);
  function graph(): Graph {
    const nodes: WNode[] = [{ id: "start", type: "start" }];
    const edges: WEdge[] = [];
    let prev = "start";
    steps.forEach((s, i) => {
      const id = `step${i + 1}`;
      nodes.push({ id, type: "approval", assignee: { role: s.role }, sla_hours: Number(s.sla) || 24 });
      edges.push(prev === "start" ? { from: prev, to: id } : { from: prev, to: id, on: "approved" });
      edges.push({ from: id, to: "rejected", on: "rejected" });
      prev = id;
    });
    if (finalAction) { nodes.push({ id: "act", type: "service_action", action: finalAction }); edges.push({ from: prev, to: "act", on: "approved" }); edges.push({ from: "act", to: "done" }); }
    else edges.push({ from: prev, to: "done", on: "approved" });
    nodes.push({ id: "done", type: "end", outcome: "approved" }, { id: "rejected", type: "end", outcome: "rejected" });
    return { nodes, edges };
  }
  async function save() {
    setErr(null);
    try { const r = await api<{ version_no: number }>(`/workflows/${w.key}/versions`, { body: { graph: graph() } }); onDone(`Saved as draft version ${r.version_no}. Send it for review when ready.`); } catch (x) { setErr(x); }
  }
  return (
    <div className="card stack">
      <h3 style={{ fontSize: 15, margin: 0 }}>New version: who approves, in order</h3>
      <p className="meta">A rejection at any step ends the request as rejected.</p>
      <ol className="stack" style={{ paddingLeft: 20 }}>{steps.map((s, i) => (
        <li key={i}><div className="filter-bar">
          <label htmlFor={`cs-r-${i}`}>Approver</label>
          <select id={`cs-r-${i}`} className="input" style={{ maxWidth: 220 }} value={s.role} onChange={(e) => setSteps(steps.map((x, j) => j === i ? { ...x, role: e.target.value } : x))}>{roles.map((r) => <option key={r} value={r}>{roleName(r)}</option>)}</select>
          <label htmlFor={`cs-s-${i}`}>Reply within (hours)</label>
          <input id={`cs-s-${i}`} className="input" style={{ maxWidth: 90 }} type="number" min={1} max={720} value={s.sla} onChange={(e) => setSteps(steps.map((x, j) => j === i ? { ...x, sla: e.target.value } : x))} />
          {steps.length > 1 && <button type="button" className="btn btn-ghost btn-sm" onClick={() => setSteps(steps.filter((_, j) => j !== i))}>Remove<span className="sr-only"> step {i + 1}</span></button>}
        </div></li>))}
      </ol>
      <div><button type="button" className="btn btn-ghost btn-sm" onClick={() => setSteps([...steps, { role: roles[0], sla: "24" }])}>Add an approver</button></div>
      <Field id="cs-act" label="When fully approved">{(a) => <select {...a} className="input" value={finalAction} onChange={(e) => setFinalAction(e.target.value)}><option value="">Just record the approval</option>{actions.map((x) => <option key={x.key} value={x.key}>{x.description}</option>)}</select>}</Field>
      {err ? <ApiErrorView error={err} /> : null}
      <div className="btn-row"><button type="button" className="btn btn-primary btn-sm" onClick={save}>Save as draft</button><button type="button" className="btn btn-ghost btn-sm" onClick={onCancel}>Cancel</button></div>
    </div>
  );
}

// ---------------------------------------------------------------- Automations
function Automations() {
  const { caps } = useSession();
  const can = (p: string) => !!caps?.permissions.includes(p);
  const list = useApi<Rule[]>("/automations");
  const [sel, setSel] = useState<string | null>(null);
  const runs = useApi<Run[]>(sel ? `/automations/${sel}/runs` : null);
  const [reason, setReason] = useState("");
  const [msg, setMsg] = useState<string | null>(null);
  const [err, setErr] = useState<unknown>(null);
  const act = async (path: string, body: unknown, done: string) => { setErr(null); setMsg(null); try { await api(path, { body }); setMsg(done); setReason(""); list.reload(); } catch (x) { setErr(x); } };
  if (list.loading || !list.data) return list.error ? <ApiErrorView error={list.error} onRetry={list.reload} /> : <LoadingState />;
  return (
    <div className="card stack">
      {msg && <p role="status" className="card next-step">{msg}</p>}
      {err ? <ApiErrorView error={err} /> : null}
      {!list.data.length ? <EmptyState title="No automations yet" /> : (
        <ul className="item-list">{list.data.map((r) => (
          <li key={r.id} style={{ alignItems: "flex-start", flexWrap: "wrap" }}>
            <div style={{ flex: 1, minWidth: 260 }}><button type="button" className="linklike" aria-expanded={sel === r.id} onClick={() => setSel(sel === r.id ? null : r.id)}>{r.name}</button>{" "}
              <StatusBadge status={r.emergency_stopped ? "stopped" : r.status} />{r.bulk ? <span className="meta"> · bulk</span> : null}
              <div className="meta">When {humanize(r.trigger_topic.replace(".", " "))}{r.condition ? ` and ${r.condition}` : ""}: {r.actions.map((a) => `${humanize(a.type)}${a.to_role || a.role ? ` ${humanize(a.to_role ?? a.role ?? "")}` : ""}`).join(", ")}</div>
              {sel === r.id && (runs.loading || !runs.data ? <LoadingState /> : !runs.data.length ? <p className="meta">Has not run yet.</p> : (
                <ul className="meta" style={{ paddingLeft: 18, margin: "6px 0 0" }}>{runs.data.slice(0, 10).map((x) => <li key={x.dedupe_key + x.at}>{formatDateTime(x.at)}: {humanize(x.status)}</li>)}</ul>))}
            </div>
            {can("studio.automation.publish") && r.status !== "published" && <button type="button" className="btn btn-primary btn-sm" onClick={() => act(`/automations/${r.id}/publish`, {}, `“${r.name}” is switched on.`)}>Switch on</button>}
            {can("studio.automation.publish") && r.status === "published" && sel === r.id && (
              <form className="filter-bar" onSubmit={(e) => { e.preventDefault(); act(`/automations/${r.id}/emergency-stop`, { stopped: !r.emergency_stopped, reason }, r.emergency_stopped ? "Automation restarted." : "Automation stopped. Nothing more will be sent."); }}>
                <label htmlFor={`ar-${r.id}`}>Reason</label><input id={`ar-${r.id}`} className="input" style={{ maxWidth: 220 }} required minLength={3} value={reason} onChange={(e) => setReason(e.target.value)} />
                <button type="submit" className={`btn btn-sm ${r.emergency_stopped ? "btn-ghost" : "btn-danger"}`}>{r.emergency_stopped ? "Restart" : "Emergency stop"}</button>
              </form>
            )}
          </li>))}
        </ul>
      )}
    </div>
  );
}

// ---------------------------------------------------------------- Custom fields
function CustomFields() {
  const list = useApi<CField[]>("/studio/fields");
  if (list.loading) return <LoadingState />;
  if (list.error) return <ApiErrorView error={list.error} onRetry={list.reload} />;
  if (!list.data?.length) return <EmptyState title="No custom fields yet" />;
  return (
    <div className="card"><div className="table-wrap" tabIndex={0}><table className="data"><caption className="sr-only">Custom fields</caption>
      <thead><tr><th scope="col">Field</th><th scope="col">On</th><th scope="col">Type</th><th scope="col">Required</th><th scope="col">Status</th></tr></thead>
      <tbody>{list.data.map((d) => (
        <tr key={d.id}><td>{d.label.en}{d.sensitivity === "restricted" ? <span className="meta"> · restricted</span> : null}</td><td>{humanize(d.entity)}</td><td>{humanize(d.field_type)}</td><td>{d.required ? "Yes" : "No"}</td><td><StatusBadge status={d.status} /></td></tr>))}
      </tbody></table></div></div>
  );
}

// ---------------------------------------------------------------- Website
function Website() {
  const { caps } = useSession();
  const can = (p: string) => !!caps?.permissions.includes(p);
  const pages = useApi<Page[]>("/studio/website/pages");
  const versions = useApi<SiteV[]>("/studio/website/versions");
  const [edit, setEdit] = useState<Page | null>(null);
  const [note, setNote] = useState("");
  const [msg, setMsg] = useState<string | null>(null);
  const [err, setErr] = useState<unknown>(null);
  const run = async (fn: () => Promise<unknown>, done: string) => { setErr(null); setMsg(null); try { await fn(); setMsg(done); pages.reload(); versions.reload(); } catch (x) { setErr(x); } };
  return (
    <>
      {msg && <p role="status" className="card next-step">{msg}</p>}
      {err ? <ApiErrorView error={err} /> : null}
      <section className="card stack" aria-labelledby="ws-h">
        <h2 id="ws-h" style={{ fontSize: 16, margin: 0 }}>Pages (draft)</h2>
        {pages.loading || !pages.data ? <LoadingState /> : !pages.data.length ? <p className="meta">No pages yet.</p> : (
          <ul className="item-list">{pages.data.map((p) => (
            <li key={p.id}><span style={{ flex: 1 }}><strong>{p.title || p.path}</strong> <span className="meta">{p.path} · {p.blocks.length} sections</span></span>
              {can("studio.website.author") && <button type="button" className="btn btn-ghost btn-sm" onClick={() => setEdit(p)}>Edit<span className="sr-only"> {p.title}</span></button>}</li>))}
          </ul>
        )}
        {edit && (
          <form className="card stack" aria-label="Edit page" onSubmit={(e) => { e.preventDefault(); run(() => api("/studio/website/pages", { method: "PUT", body: { path: edit.path, title: edit.title, seo_description: edit.seo_description, blocks: edit.blocks, nav_order: edit.nav_order } }), "Page saved as draft. Publish to put it live.").then(() => setEdit(null)); }}>
            <Field id="wp-title" label="Page title" required>{(a) => <input {...a} className="input" maxLength={200} value={edit.title} onChange={(e) => setEdit({ ...edit, title: e.target.value })} />}</Field>
            <Field id="wp-seo" label="Search engine description">{(a) => <textarea {...a} className="input" rows={2} maxLength={300} value={edit.seo_description ?? ""} onChange={(e) => setEdit({ ...edit, seo_description: e.target.value })} />}</Field>
            <div className="btn-row"><button type="submit" className="btn btn-primary btn-sm">Save draft</button><button type="button" className="btn btn-ghost btn-sm" onClick={() => setEdit(null)}>Cancel</button></div>
          </form>
        )}
        {can("studio.website.publish") && (pages.data?.length ?? 0) > 0 && (
          <form className="filter-bar" onSubmit={(e) => { e.preventDefault(); run(() => api("/studio/website/publish", { body: { note: note || null } }), "Website published.").then(() => setNote("")); }}>
            <label htmlFor="ws-note">Note</label><input id="ws-note" className="input" style={{ maxWidth: 300 }} maxLength={300} value={note} onChange={(e) => setNote(e.target.value)} placeholder="What changed" />
            <button type="submit" className="btn btn-primary btn-sm">Publish website</button>
          </form>
        )}
      </section>
      <section className="card stack" aria-labelledby="wv-h">
        <h2 id="wv-h" style={{ fontSize: 16, margin: 0 }}>Published versions</h2>
        {versions.loading || !versions.data ? <LoadingState /> : !versions.data.length ? <p className="meta">Never published.</p> : (
          <ul className="item-list">{versions.data.map((v) => (
            <li key={v.version_no}><span style={{ flex: 1 }}><strong>Version {v.version_no}</strong>{v.is_live ? <> <StatusBadge status="live" /></> : null} <span className="meta">{formatDateTime(v.at)}{v.note ? ` · ${v.note}` : ""}</span></span>
              {!v.is_live && can("studio.website.publish") && <button type="button" className="btn btn-ghost btn-sm" onClick={() => run(() => api("/studio/website/rollback", { body: { version_no: v.version_no } }), `Version ${v.version_no} is live again.`)}>Put back live</button>}</li>))}
          </ul>
        )}
      </section>
    </>
  );
}

export default function Page() {
  return <ModuleGate slug="studios"><Studios /></ModuleGate>;
}
