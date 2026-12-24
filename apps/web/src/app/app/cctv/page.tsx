"use client";

import { type FormEvent, useState } from "react";
import { ModuleGate } from "@/components/app/ModuleGate";
import { Field, PageHead, StatusBadge, Tabs } from "@/design/components";
import { ApiErrorView, EmptyState, LoadingState } from "@/design/states";
import { api } from "@/lib/api";
import { formatDateTime, humanize } from "@/lib/format";
import { useApi } from "@/lib/useApi";

type Cam = { id: string; code: string; location: string; area: string; recorder: string | null; channel: number | null; retention_days: number; status: string; last_checked_at: string | null };
type Req = { id: string; cameras: string[]; from_at: string; to_at: string; purpose: string; reason: string; status: string; requested_by: string | null; mine: boolean;
  decided_by: string | null; decision_note: string | null; outcome: string | null; requested_at: string };
type CamList = { items: Cam[]; summary: { cameras: number; working: number; not_checked: number }; can_administer: boolean; can_check: boolean; can_approve: boolean };

const AREAS = ["gate", "corridor", "classroom", "playground", "parking", "office", "lab", "hostel", "other"];
const PURPOSES = { incident: "Incident", safety: "Safety concern", lost_property: "Lost property", complaint: "Complaint", police: "Police request" };

function Cctv() {
  const cams = useApi<CamList>("/campus/cctv/cameras");
  const [tab, setTab] = useState("cameras");
  return (
    <>
      <PageHead title="CCTV" crumbs={[{ href: "/app", label: "Home" }, { label: "CCTV" }]}>
        <p className="muted">The camera register, daily checks and requests to look at recorded footage. Video stays on the school’s own recorder; this app does not show it. Every footage request needs a reason and a second person’s approval.</p>
      </PageHead>
      {cams.loading ? <LoadingState /> : cams.error ? <ApiErrorView error={cams.error} onRetry={cams.reload} /> : (
        <>
          <div className="s360-kpis">
            <div className="s360-kpi"><div className="meta">Cameras</div><strong>{cams.data!.summary.cameras}</strong></div>
            <div className="s360-kpi"><div className="meta">Working</div><strong>{cams.data!.summary.working}</strong></div>
            <div className="s360-kpi"><div className="meta">Not checked in 36 hours</div><strong>{cams.data!.summary.not_checked}</strong></div>
          </div>
          <Tabs tabs={[{ id: "cameras", label: "Cameras" }, { id: "footage", label: "Footage requests" }]} active={tab} onChange={setTab} label="CCTV" />
          <div role="tabpanel" id={`panel-${tab}`} aria-labelledby={`tab-${tab}`} style={{ paddingTop: 12 }}>
            {tab === "cameras" ? <Cameras data={cams.data!} reload={cams.reload} /> : <Footage cams={cams.data!} />}
          </div>
        </>
      )}
    </>
  );
}

function Cameras({ data, reload }: { data: CamList; reload: () => void }) {
  const [f, setF] = useState({ code: "", location: "", area: "gate", recorder: "", channel: "", retention_days: "30" });
  const [check, setCheck] = useState<Cam | null>(null);
  const [st, setSt] = useState({ status: "working", note: "" });
  const [err, setErr] = useState<unknown>(null);
  async function add(e: FormEvent) {
    e.preventDefault(); setErr(null);
    try { await api("/campus/cctv/cameras", { body: { code: f.code, location: f.location, area: f.area, recorder: f.recorder || null, channel: f.channel ? Number(f.channel) : null, retention_days: Number(f.retention_days) } }); setF({ ...f, code: "", location: "", channel: "" }); reload(); } catch (x) { setErr(x); }
  }
  async function save(e: FormEvent) {
    e.preventDefault(); if (!check) return; setErr(null);
    try { await api(`/campus/cctv/cameras/${check.id}/checks`, { body: { status: st.status, note: st.note || null } }); setCheck(null); setSt({ status: "working", note: "" }); reload(); } catch (x) { setErr(x); }
  }
  return (
    <div className="grid-2">
      <section className="card stack" aria-labelledby="cam-h">
        <h2 id="cam-h" className="h3">Cameras</h2>
        {!data.items.length ? <EmptyState title="No cameras on the register" /> : (
          <div className="table-wrap" tabIndex={0}><table className="data"><caption className="sr-only">Cameras</caption>
            <thead><tr><th scope="col">Camera</th><th scope="col">Where</th><th scope="col">Recorder</th><th scope="col">Last check</th><th scope="col">Status</th>{data.can_check && <th scope="col"><span className="sr-only">Action</span></th>}</tr></thead>
            <tbody>{data.items.map((c) => (
              <tr key={c.id}><td>{c.code}</td><td>{c.location}<div className="meta">{humanize(c.area)} · kept {c.retention_days} days</div></td>
                <td>{c.recorder ?? "—"}{c.channel ? ` · ch ${c.channel}` : ""}</td><td>{c.last_checked_at ? formatDateTime(c.last_checked_at) : "Never"}</td>
                <td><StatusBadge status={c.status} /></td>
                {data.can_check && <td>{c.status !== "removed" && <button type="button" className="btn btn-ghost btn-sm" onClick={() => setCheck(c)}>Check</button>}</td>}
              </tr>))}
            </tbody>
          </table></div>
        )}
      </section>
      <div className="stack">
        {err ? <ApiErrorView error={err} /> : null}
        {check && (
          <form className="card stack" onSubmit={save} aria-labelledby="ck-h">
            <h2 id="ck-h" className="h3">Check {check.code}</h2>
            <Field id="ck-s" label="Is it recording?">{(a) => <select {...a} className="select" value={st.status} onChange={(e) => setSt({ ...st, status: e.target.value })}><option value="working">Yes, working</option><option value="faulty">Faulty picture</option><option value="offline">Not recording</option></select>}</Field>
            <Field id="ck-n" label="Note" hint={st.status !== "working" ? "Say what is wrong" : undefined}>{(a) => <input {...a} className="input" value={st.note} onChange={(e) => setSt({ ...st, note: e.target.value })} />}</Field>
            <div className="btn-row"><button type="submit" className="btn btn-primary btn-sm">Save check</button><button type="button" className="btn btn-ghost btn-sm" onClick={() => setCheck(null)}>Cancel</button></div>
          </form>
        )}
        {data.can_administer && (
          <form className="card stack" onSubmit={add} aria-labelledby="ca-h">
            <h2 id="ca-h" className="h3">Add a camera</h2>
            <div className="form-grid">
              <Field id="ca-c" label="Camera code" required>{(a) => <input {...a} className="input" value={f.code} onChange={(e) => setF({ ...f, code: e.target.value })} placeholder="CAM-01" />}</Field>
              <Field id="ca-l" label="Where it points" required>{(a) => <input {...a} className="input" value={f.location} onChange={(e) => setF({ ...f, location: e.target.value })} />}</Field>
              <Field id="ca-a" label="Area">{(a) => <select {...a} className="select" value={f.area} onChange={(e) => setF({ ...f, area: e.target.value })}>{AREAS.map((x) => <option key={x} value={x}>{humanize(x)}</option>)}</select>}</Field>
              <Field id="ca-r" label="Recorder">{(a) => <input {...a} className="input" value={f.recorder} onChange={(e) => setF({ ...f, recorder: e.target.value })} />}</Field>
              <Field id="ca-ch" label="Channel">{(a) => <input {...a} className="input" type="number" min={1} max={256} value={f.channel} onChange={(e) => setF({ ...f, channel: e.target.value })} />}</Field>
              <Field id="ca-k" label="Footage kept (days)">{(a) => <input {...a} className="input" type="number" min={1} max={365} value={f.retention_days} onChange={(e) => setF({ ...f, retention_days: e.target.value })} />}</Field>
            </div>
            <p className="meta">Do not add cameras in toilets, changing rooms or sick bays. Stream addresses and recorder passwords are never entered here.</p>
            <div className="btn-row"><button type="submit" className="btn btn-ghost btn-sm" disabled={f.code.length < 2 || f.location.trim().length < 2}>Add camera</button></div>
          </form>
        )}
      </div>
    </div>
  );
}

function Footage({ cams }: { cams: CamList }) {
  const list = useApi<{ items: Req[] }>("/campus/cctv/footage-requests");
  const [f, setF] = useState({ camera_ids: [] as string[], from_at: "", to_at: "", purpose: "incident", reason: "" });
  const [notes, setNotes] = useState<Record<string, string>>({});
  const [err, setErr] = useState<unknown>(null);
  async function run(fn: () => Promise<unknown>) { setErr(null); try { await fn(); list.reload(); } catch (x) { setErr(x); } }
  const live = cams.items.filter((c) => c.status !== "removed");
  return (
    <div className="grid-2">
      <section className="card stack" aria-labelledby="fr-h">
        <h2 id="fr-h" className="h3">Requests</h2>
        {err ? <ApiErrorView error={err} /> : null}
        {list.loading ? <LoadingState /> : list.error ? <ApiErrorView error={list.error} onRetry={list.reload} /> : !list.data?.items.length ? <EmptyState title="No footage requests" /> : (
          <ul className="item-list">{list.data.items.map((r) => (
            <li key={r.id}><div className="stack" style={{ gap: 4 }}>
              <div><strong>{r.cameras.join(", ")}</strong> <StatusBadge status={r.status} /></div>
              <div className="meta">{formatDateTime(r.from_at)} to {formatDateTime(r.to_at)} · {PURPOSES[r.purpose as keyof typeof PURPOSES] ?? r.purpose}</div>
              <div>{r.reason}</div>
              <div className="meta">Asked by {r.requested_by}{r.decided_by ? ` · ${r.status === "rejected" ? "rejected" : "approved"} by ${r.decided_by}: ${r.decision_note}` : ""}{r.outcome ? ` · Outcome: ${r.outcome}` : ""}</div>
              {r.status === "pending" && cams.can_approve && !r.mine && (
                <div className="btn-row">
                  <label className="sr-only" htmlFor={`dn-${r.id}`}>Decision note</label>
                  <input id={`dn-${r.id}`} className="input" placeholder="Note (needed)" value={notes[r.id] ?? ""} onChange={(e) => setNotes({ ...notes, [r.id]: e.target.value })} />
                  <button type="button" className="btn btn-primary btn-sm" disabled={(notes[r.id] ?? "").trim().length < 3} onClick={() => run(() => api(`/campus/cctv/footage-requests/${r.id}/decide`, { body: { approve: true, note: notes[r.id] } }))}>Approve</button>
                  <button type="button" className="btn btn-ghost btn-sm" disabled={(notes[r.id] ?? "").trim().length < 3} onClick={() => run(() => api(`/campus/cctv/footage-requests/${r.id}/decide`, { body: { approve: false, note: notes[r.id] } }))}>Reject</button>
                </div>)}
              {r.status === "pending" && r.mine && <div className="meta">Waiting for someone else to approve.</div>}
              {r.status === "approved" && (r.mine || cams.can_approve) && (
                <div className="btn-row">
                  <label className="sr-only" htmlFor={`oc-${r.id}`}>What the footage showed</label>
                  <input id={`oc-${r.id}`} className="input" placeholder="What did the footage show?" value={notes[r.id] ?? ""} onChange={(e) => setNotes({ ...notes, [r.id]: e.target.value })} />
                  <button type="button" className="btn btn-ghost btn-sm" disabled={(notes[r.id] ?? "").trim().length < 3} onClick={() => run(() => api(`/campus/cctv/footage-requests/${r.id}/close`, { body: { outcome: notes[r.id] } }))}>Close request</button>
                </div>)}
            </div></li>))}
          </ul>
        )}
      </section>
      {(cams.can_check || cams.can_administer) && (
        <form className="card stack" aria-labelledby="nf-h" onSubmit={(e) => { e.preventDefault(); run(async () => {
          await api("/campus/cctv/footage-requests", { body: { ...f, from_at: new Date(f.from_at).toISOString(), to_at: new Date(f.to_at).toISOString() } });
          setF({ ...f, camera_ids: [], reason: "" }); }); }}>
          <h2 id="nf-h" className="h3">Ask to see footage</h2>
          <fieldset className="stack"><legend>Cameras</legend>
            {live.map((c) => (<label key={c.id} className="check"><input type="checkbox" checked={f.camera_ids.includes(c.id)} onChange={(e) => setF({ ...f, camera_ids: e.target.checked ? [...f.camera_ids, c.id] : f.camera_ids.filter((x) => x !== c.id) })} /> {c.code} · {c.location}</label>))}
          </fieldset>
          <div className="form-grid">
            <Field id="nf-f" label="From" required>{(a) => <input {...a} className="input" type="datetime-local" value={f.from_at} onChange={(e) => setF({ ...f, from_at: e.target.value })} />}</Field>
            <Field id="nf-t" label="To" required hint="At most 24 hours">{(a) => <input {...a} className="input" type="datetime-local" value={f.to_at} onChange={(e) => setF({ ...f, to_at: e.target.value })} />}</Field>
            <Field id="nf-p" label="Why">{(a) => <select {...a} className="select" value={f.purpose} onChange={(e) => setF({ ...f, purpose: e.target.value })}>{Object.entries(PURPOSES).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select>}</Field>
            <Field id="nf-r" label="What happened" required>{(a) => <input {...a} className="input" value={f.reason} onChange={(e) => setF({ ...f, reason: e.target.value })} />}</Field>
          </div>
          <div className="btn-row"><button type="submit" className="btn btn-primary btn-sm" disabled={!f.camera_ids.length || !f.from_at || !f.to_at || f.reason.trim().length < 10}>Send request</button></div>
        </form>
      )}
    </div>
  );
}

export default function Page() {
  return <ModuleGate slug="cctv"><Cctv /></ModuleGate>;
}
